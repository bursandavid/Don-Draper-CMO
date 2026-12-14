"""Don: single-shot redo, per-shot models, model advice and plain-words chat. Nothing here costs money."""
import json

import httpx
import pytest
from PIL import Image

import advisor
import chat
import edits
from schema import Generation, Plan, Shot, load_plan, save_plan
from step4_seedance import generate_shots
from test_seedance import Fake

KLING, WAN = "kling-2.6-motion-control", "wan-3.0"


@pytest.fixture
def job(settings):
    """A job whose stills and clips are all bought."""
    settings.revana_api_key, settings.revana_poll_s, settings.flow_mode = "k", 0, "revana"
    job_dir = settings.jobs_dir / "j"
    (job_dir / "shots").mkdir(parents=True)
    plan = Plan(job_id="j", source_url="https://vm.tiktok.com/a", shots=[
        Shot(index=i, start_s=i * 5, end_s=i * 5 + 5, keyframe_prompt="a lifter", motion_prompt="pull the bar")
        for i in (1, 2)])
    for shot in plan.shots:
        for attr, name in (("frame_path", f"shots/ref_{shot.index:02d}.jpg"),
                           ("ref_path", f"shots/ref_{shot.index:02d}.mp4"),
                           ("keyframe_path", f"shots/keyframe_{shot.index:02d}.png"),
                           ("raw_path", f"shots/raw_{shot.index:02d}.mp4")):
            Image.new("RGB", (72, 128), (shot.index, 0, 0)).save(job_dir / name, "PNG")
            setattr(shot, attr, name)
        shot.keyframe_generation = Generation(generation_id=f"img{shot.index}", status="succeeded", input_hash="k")
    from step4_seedance import _input_hash
    for shot in plan.shots:
        shot.generation = Generation(generation_id=f"vid{shot.index}", status="succeeded",
                                     input_hash=_input_hash(shot, job_dir))
    for state in plan.step_status.values():
        state.status = "done"
    save_plan(plan, job_dir / "plan.json")
    return settings, job_dir


def buy(job_dir, plan, settings, fake):
    generate_shots(plan, job_dir, settings, transport=httpx.MockTransport(fake), sleep=lambda s: None,
                   prepare_ref=lambda src, dst, seconds: src)


# --- one shot at a time ---

def test_redoing_a_still_touches_only_that_shot_and_keeps_the_old_one(job):
    settings, job_dir = job
    old = (job_dir / "shots/keyframe_02.png").read_bytes()
    edits.redo_still(settings, "j", 2, "sharper back")
    plan = load_plan(job_dir / "plan.json")
    assert (job_dir / "shots/keyframe_01.png").exists() and not (job_dir / "shots/keyframe_02.png").exists()
    assert old in [p.read_bytes() for p in (job_dir / "shots/previous").glob("*keyframe_02.png")]
    assert "sharper back" in plan.shots[1].keyframe_prompt and "sharper back" not in plan.shots[0].keyframe_prompt
    assert plan.shots[1].keyframe_generation.generation_id is None
    assert plan.shots[0].keyframe_generation.generation_id == "img1"
    # "pending", not a stale "done": otherwise the run would set every still aside and buy them all again
    assert plan.step_status["keyframes"].status == "pending"


def test_a_new_still_means_a_new_clip_and_the_old_one_is_kept(job):
    settings, job_dir = job
    paid = (job_dir / "shots/raw_02.mp4").read_bytes()
    edits.redo_still(settings, "j", 2, "")
    assert paid in [p.read_bytes() for p in (job_dir / "shots/previous").glob("*raw_02.mp4")]
    Image.new("RGB", (72, 128), (200, 0, 0)).save(job_dir / "shots/keyframe_02.png")  # the new still
    plan = load_plan(job_dir / "plan.json")
    plan.shots[1].keyframe_path = "shots/keyframe_02.png"
    assert [s.index for s in advisor.pending_shots(plan, job_dir)] == [2]


def test_redoing_a_clip_buys_that_clip_alone(job):
    settings, job_dir = job
    edits.redo_clip(settings, "j", 2, "slower return", model=KLING)
    plan = load_plan(job_dir / "plan.json")
    fake = Fake(quote=0.4)
    buy(job_dir, plan, settings, fake)
    assert len(fake.creates) == 1 and fake.creates[0]["model"] == KLING
    assert "slower return" in fake.creates[0]["input"]["prompt"]


def test_each_shot_can_use_its_own_model(job):
    settings, job_dir = job
    plan = load_plan(job_dir / "plan.json")
    for shot in plan.shots:
        shot.generation = Generation()
        (job_dir / shot.raw_path).unlink()
    plan.shots[0].model, plan.shots[0].scene_prompt = KLING, "keep the grey studio"
    fake = Fake(quote=0.4)
    buy(job_dir, plan, settings, fake)
    first, second = fake.creates
    assert (first["model"], second["model"]) == (KLING, WAN)
    assert first["input"]["prompt"] == "keep the grey studio"  # motion control: no choreography
    assert "video_url" in first["input"] and "pull the bar" in second["input"]["prompt"]


@pytest.mark.parametrize("index", [0, 3])
def test_a_shot_that_does_not_exist_is_refused(job, index):
    with pytest.raises(ValueError):
        edits.redo_clip(job[0], "j", index, "")


def test_a_clip_cannot_be_redone_before_its_still_exists(job):
    settings, job_dir = job
    edits.redo_still(settings, "j", 2, "")
    with pytest.raises(ValueError, match="still"):
        edits.video_offer(settings, "j", shot=2)


def test_a_video_already_paid_for_is_offered_as_free():
    import voice

    assert "free" in voice.video_price([], WAN)


def test_help_names_the_card_styles():
    import voice

    assert "card_c_kinetic_pop" in voice.HELP


# --- model advice ---

GOOD = {"people": 1, "camera": "static", "full_body": True, "close_up": False}


@pytest.mark.parametrize("change", [{"people": 2}, {"camera": "moving"}, {"full_body": False},
                                    {"close_up": True}])
def test_motion_control_is_only_offered_for_a_shot_it_can_follow(change):
    assert KLING in advisor.allowed_models(GOOD, [])
    assert KLING not in advisor.allowed_models({**GOOD, **change}, [])


def test_a_cut_inside_a_shot_rules_out_motion_control():
    assert KLING not in advisor.allowed_models(GOOD, [2.0])
    assert KLING not in advisor.allowed_models({}, [])  # nothing seen: do not assume


def prices():
    return {i: {KLING: 0.40, WAN: 0.75} for i in (1, 2)}


def answer(*shots):
    return lambda prompt, frames, model, settings: json.dumps({"shots": list(shots)})


def pick_for(index, model, **facts):
    return {"index": index, "model": model, "reason": "one clean rep", "scene_prompt": "grey studio",
            **GOOD, **facts}


def test_advice_takes_a_sound_pick_and_overrules_a_bad_one(job):
    settings, job_dir = job
    plan = load_plan(job_dir / "plan.json")
    picks = advisor.recommend(plan, job_dir, settings, prices(),
                              ask=answer(pick_for(1, KLING), pick_for(2, KLING, people=2)))
    assert [(p.shot, p.model, p.usd, p.default_usd) for p in picks] == [(1, KLING, 0.40, 0.75),
                                                                         (2, WAN, 0.75, 0.75)]
    assert picks[0].reason == "one clean rep"


def test_advice_sees_the_prices_the_brief_and_what_you_said_before(job):
    settings, job_dir = job
    advisor.remember(settings, "I hated the soft hands on Wan")
    seen = {}

    def ask(prompt, frames, model, settings_):
        seen.update(prompt=prompt, model=model, frames=frames)
        return json.dumps({"shots": []})

    advisor.recommend(load_plan(job_dir / "plan.json"), job_dir, settings, prices(), ask=ask)
    assert "0.4" in seen["prompt"] and "hook" in seen["prompt"].lower()
    assert "soft hands" in seen["prompt"] and seen["model"] == "opus" and seen["frames"]


def test_advice_falls_back_to_the_default_when_no_ai_answers(job):
    settings, job_dir = job

    def broken(*a):
        raise RuntimeError("not signed in")

    picks = advisor.recommend(load_plan(job_dir / "plan.json"), job_dir, settings, prices(), ask=broken)
    assert {p.model for p in picks} == {WAN} and "default" in picks[0].reason


def test_only_shots_still_to_be_bought_are_priced(job):
    settings, job_dir = job
    assert advisor.pending_shots(load_plan(job_dir / "plan.json"), job_dir) == []
    edits.redo_clip(settings, "j", 2, "")
    assert [s.index for s in advisor.pending_shots(load_plan(job_dir / "plan.json"), job_dir)] == [2]


def test_pricing_asks_every_candidate_and_buys_nothing(job):
    settings, job_dir = job
    edits.redo_clip(settings, "j", 2, "")
    plan = load_plan(job_dir / "plan.json")
    fake = Fake(quote=0.4)
    table = advisor.price(plan, job_dir, settings, advisor.pending_shots(plan, job_dir),
                          transport=httpx.MockTransport(fake))
    assert set(table) == {2} and set(table[2]) == set(advisor.CANDIDATES)
    assert fake.creates == [] and plan.revana_charges == []


# --- plain words ---

def says(**data):
    return lambda prompt, frames, model, settings: json.dumps(data)


def test_words_become_an_action(settings):
    intent = chat.interpret("redo the second still, the back looks mushy", {"shots": 3}, settings,
                            ask=says(action="redo_still", shot=2, change="crisp back muscles", reply="On it."))
    assert (intent.action, intent.shot, intent.change) == ("redo_still", 2, "crisp back muscles")


@pytest.mark.parametrize("action", ["buy", "approve", "delete", "", None])
def test_words_can_never_spend_money(settings, action):
    assert chat.interpret("yes go buy it", {}, settings, ask=says(action=action, reply="ok")).action == "chat"


def test_a_link_the_model_made_up_is_not_used(settings):
    intent = chat.interpret("make me something", {}, settings,
                            ask=says(action="make", url="https://vm.tiktok.com/invented", reply="ok"))
    assert intent.action == "chat"


def test_a_shot_outside_the_job_is_not_acted_on(settings):
    intent = chat.interpret("redo shot 9", {"shots": 3}, settings, ask=says(action="redo_video", shot=9))
    assert intent.action == "chat" and "9" in intent.reply


def test_a_link_still_works_when_no_ai_answers(settings):
    def broken(*a):
        raise RuntimeError("down")

    intent = chat.interpret("try https://vm.tiktok.com/abc please", {}, settings, ask=broken)
    assert (intent.action, intent.url) == ("make", "https://vm.tiktok.com/abc")
    assert chat.interpret("hello", {}, settings, ask=broken).action == "chat"


def test_don_understands_a_request_to_post(settings):
    from chat import interpret

    intent = interpret("put it up on both", {}, settings,
                       ask=lambda *a: '{"action": "post", "reply": "Tap the button."}')
    assert intent.action == "post"


def test_don_cannot_claim_a_post_before_the_tap(settings):
    from chat import interpret

    intent = interpret("post it", {}, settings,
                       ask=lambda *a: '{"action": "post", "reply": "Posting now, boss."}')
    assert intent.action == "post" and intent.reply == ""
