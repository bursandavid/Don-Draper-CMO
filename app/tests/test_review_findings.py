"""One test per failure the code review found."""
import json

import httpx
import pytest

from conftest import make_video
from llm import apply_analysis
from notes import job_id_for, parse_notes
from run import run_pipeline
from schema import Plan, Shot, load_plan, save_plan
from step3_blender_hud import overlays_for
from step4_seedance import BudgetExceeded, RevanaError
from util import JobBusy, job_lock
from test_seedance import Broken, Fake, job, run  # noqa: F401  (job is a fixture)


# --- money ------------------------------------------------------------------

def buys(fake):
    return len(fake.creates)


def test_cap_covers_the_whole_job_across_changed_inputs(job):  # noqa: F811
    plan, _, settings = job
    settings.revana_max_cost_usd = 2.5
    run(job, Fake(quote=1.0))
    for shot in plan.shots:
        shot.motion_prompt = "different"
    again = Fake(quote=1.0)
    with pytest.raises(BudgetExceeded):
        run(job, again)
    assert buys(again) == 0


def test_unknown_purchase_counts_towards_the_cap(job):  # noqa: F811
    job[2].revana_max_cost_usd = 6
    with pytest.raises(RevanaError):
        run(job, Broken(503, quote=3.0))  # shot 1: nobody knows whether it was bought
    again = Fake(quote=4.0)
    with pytest.raises(BudgetExceeded):
        run(job, again)
    assert buys(again) == 0


def test_settings_alone_never_rebuy_finished_shots(job):  # noqa: F811
    run(job, Fake())
    job[2].revana_input_mode, job[2].revana_extra_input = "reference", {"seed": 1}
    again = Fake()
    run(job, again)
    assert buys(again) == 0


@pytest.fixture
def mock_job(tmp_path, settings):
    settings.whisper_model = ""
    src = make_video(tmp_path / "src.mp4", seconds=2)
    final = run_pipeline(settings, source_file=src, mock=True, progress=lambda m: None)
    return final.parent, settings, src


def test_card_swap_never_runs_a_paid_stage(mock_job):
    job_dir, settings, _ = mock_job
    settings.flow_model_label = "Something else"
    settings.revana_input_mode = "reference"
    ran = []
    run_pipeline(settings, job_id=job_dir.name, card_style="card_c_kinetic_pop", card_only=True,
                 mock=True, progress=ran.append)
    assert [m for m in ran if m.startswith("run ")] == ["run hud", "run upscale_qa"]


def test_card_swap_refuses_an_unfinished_job(mock_job):
    job_dir, settings, _ = mock_job
    (job_dir / load_plan(job_dir / "plan.json").shots[0].raw_path).unlink()
    with pytest.raises(ValueError, match="finish"):
        run_pipeline(settings, job_id=job_dir.name, card_style="card_b_3d_device_tilt", card_only=True,
                     mock=True, progress=lambda m: None)


def test_the_same_video_shared_twice_is_one_job():
    a = job_id_for("https://www.tiktok.com/@u/video/123?_t=abc&_r=1", "")
    assert a == job_id_for("https://tiktok.com/@u/video/123/", "")
    assert job_id_for("https://www.instagram.com/reel/Cx/?igsh=1", "") == job_id_for(
        "https://instagram.com/reels/Cx", "")
    assert a != job_id_for("https://www.tiktok.com/@u/video/124", "")


def test_editing_the_hook_keeps_the_job_and_its_paid_clips(mock_job):
    job_dir, settings, _ = mock_job
    url = "https://www.tiktok.com/@u/video/1"
    assert job_id_for(url, "hook: Stop guessing") == job_id_for(url, "Hook: STOP guessing your sets") == job_id_for(url, "")
    ran = []
    run_pipeline(settings, job_id=job_dir.name, notes="hook: New line", mock=True, progress=ran.append)
    assert [m for m in ran if m.startswith("run ")] == ["run hud", "run upscale_qa"]


def test_hook_is_drawn_on_the_first_shot_only_while_it_is_in_the_notes():
    plan = Plan(job_id="j", source_url="u", plain_text_notes="hook: Hi",
                shots=[Shot(index=1, start_s=0, end_s=2)])
    plan.brand_card.enabled = False
    assert [o.name for o in overlays_for(plan, 30)] == ["shot_01"]
    plan.plain_text_notes = ""
    assert overlays_for(plan, 30) == []


def test_two_runs_cannot_work_on_one_job(tmp_path):
    with job_lock(tmp_path):
        with pytest.raises(JobBusy):
            with job_lock(tmp_path):
                pass
    with job_lock(tmp_path):
        pass


# --- notes ------------------------------------------------------------------

@pytest.mark.parametrize("note", ["hero: a boxer doing card tricks", "action: camera does a device tilt",
                                  "hero: hands holding a playing card"])
def test_creative_notes_mentioning_cards_stay_creative(note):
    parsed = parse_notes(note)
    assert parsed.creative == note and parsed.card == {}


def test_removed_card_settings_do_not_stick(mock_job):
    job_dir, settings, _ = mock_job
    args = dict(job_id=job_dir.name, mock=True, progress=lambda m: None)
    run_pipeline(settings, notes="no card; card headline: Old", **args)
    assert load_plan(job_dir / "plan.json").brand_card.enabled is False
    run_pipeline(settings, notes="", **args)
    card = load_plan(job_dir / "plan.json").brand_card
    assert card.enabled and card.headline == settings.brand_card_headline


# --- LLM --------------------------------------------------------------------

def test_oddly_shaped_model_output_does_not_crash():
    plan = Plan(job_id="j", source_url="u", shots=[Shot(index=1, start_s=0, end_s=2)])
    apply_analysis(plan, {"shots": [{"index": None}, {"index": "one"}, "x"], "brand_card": "big"})
    assert plan.shots[0].keyframe_prompt


def test_busy_model_is_retried(settings):
    from llm import analyze

    settings.gemini_api_key, settings.llm_provider, calls = "k", "gemini", []

    def handler(request):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(503)
        text = json.dumps({"shots": [], "brand_card": {}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})

    plan = Plan(job_id="j", source_url="u")
    analyze(plan, [], settings, transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert len(calls) == 3
