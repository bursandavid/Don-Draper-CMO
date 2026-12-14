import io
import json

import httpx
import pytest
from PIL import Image

import step2_flow_keyframes
from config import load_settings
from schema import Plan, Shot
from step4_seedance import BudgetExceeded


def png():
    out = io.BytesIO()
    Image.new("RGB", (768, 1376), (5, 12, 23)).save(out, "PNG")
    return out.getvalue()


class Fake:
    def __init__(self, price=0.03, die_after_submit=False):
        self.price, self.die = price, die_after_submit
        self.quotes, self.creates, self.keys = [], [], []

    def __call__(self, request):
        path = request.url.path
        if request.url.host == "storage.test":
            return httpx.Response(200, content=png() if request.method == "GET" else b"")
        if path == "/v1/uploads":
            return httpx.Response(201, json={"url": "https://files.test/1", "upload_url": "https://storage.test/put"})
        if path == "/v1/generations/quote":
            self.quotes.append(json.loads(request.content))
            return httpx.Response(200, json={"quoted_usd": self.price})
        if path == "/v1/generations":
            self.keys.append(request.headers["Idempotency-Key"])
            self.creates.append(json.loads(request.content))
            return httpx.Response(202, json={"id": f"gen_{len(self.creates)}", "status": "queued"})
        if path.endswith("/content"):
            return httpx.Response(302, headers={"Location": "https://storage.test/out.png"})
        if self.die:
            self.die = False
            raise KeyboardInterrupt
        return httpx.Response(200, json={"status": "succeeded", "cost_usd": self.price})


@pytest.fixture
def job(tmp_path, settings):
    settings.revana_api_key, settings.revana_poll_s, settings.flow_mode = "k", 0, "revana"
    (tmp_path / "shots").mkdir()
    plan = Plan(job_id="j", source_url="u", shots=[
        Shot(index=i, start_s=i, end_s=i + 4, keyframe_prompt="a lifter", frame_path=f"shots/ref_{i:02d}.jpg")
        for i in (1, 2)])
    for shot in plan.shots:
        Image.new("RGB", (720, 1280)).save(tmp_path / shot.frame_path)
    return plan, tmp_path, settings


def run(job, fake):
    plan, job_dir, settings = job
    step2_flow_keyframes.generate_keyframes(plan, job_dir, settings, transport=httpx.MockTransport(fake),
                                            sleep=lambda s: None)


def test_revana_is_the_default_image_source():
    assert load_settings(env_file=None, environ={}).flow_mode == "revana"


def test_each_shot_gets_one_quoted_nano_banana_3_image(job):
    fake = Fake()
    run(job, fake)
    plan, job_dir, _ = job
    assert [Image.open(job_dir / s.keyframe_path).size for s in plan.shots] == [(768, 1376)] * 2
    body = fake.creates[0]
    assert body["model"] == "nano-banana-3" and body["max_cost_usd"] == 0.03
    assert body["input"]["image_urls"] == ["https://files.test/1"]
    assert (body["input"]["aspect_ratio"], body["input"]["resolution"]) == ("9:16", "1K")
    assert [c.usd for c in plan.revana_charges] == [0.03, 0.03]
    run(job, fake)
    assert len(fake.creates) == 2, "finished images are never bought again"


def test_a_crash_after_buying_does_not_buy_twice(job):
    fake = Fake(die_after_submit=True)
    with pytest.raises(KeyboardInterrupt):
        run(job, fake)
    run(job, fake)
    assert len(fake.creates) == 2 and len(set(fake.keys)) == 2


def test_the_spending_cap_covers_the_images(job):
    job[2].revana_max_cost_usd = 0.05
    fake = Fake()
    with pytest.raises(BudgetExceeded):
        run(job, fake)
    assert fake.creates == []


def test_price_check_buys_nothing(tmp_path, settings, monkeypatch):
    import run as runner
    from conftest import make_video

    settings.revana_api_key, settings.flow_mode, settings.whisper_model = "k", "revana", ""
    fake, lines = Fake(), []
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(fake)}))
    runner.run_pipeline(settings, source_file=make_video(tmp_path / "a.mp4", seconds=5), quote_only=True,
                        progress=lines.append)
    assert fake.creates == [] and len(fake.quotes) >= 2
    assert any("Nothing was bought" in line for line in lines), lines


def test_the_brand_characters_are_sent_with_every_keyframe(job):
    heroes = job[2].brand_heroes_dir
    heroes.mkdir()
    for name in ("student", "coach"):
        Image.new("RGB", (300, 900)).save(heroes / f"{name}.png")
    job[0].shots[0].keyframe_prompt = "a lifter, with the coach beside them"
    fake = Fake()
    run(job, fake)
    alone = fake.creates[1]["input"]
    assert len(alone["image_urls"]) == 2 and "coach" not in alone["prompt"]  # no second person in that shot
    data = fake.creates[0]["input"]
    assert len(data["image_urls"]) == 3  # the source frame, then student, then coach
    assert "student" in data["prompt"] and "coach" in data["prompt"]
    assert "original fictional athlete" not in data["prompt"]
    assert "reference sheet" in data["prompt"] and "grey studio" in data["prompt"]
    assert "logos or watermarks" not in data["prompt"]  # that line erased the MyBrand marks


def test_the_real_logo_is_sent_so_the_model_does_not_invent_a_v(job):
    plan, job_dir, settings = job
    heroes = settings.brand_heroes_dir
    heroes.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), "grey").save(heroes / "student.png")
    logo = job_dir / "logo.png"
    Image.new("RGB", (64, 64), "navy").save(logo)
    plan.brand_ui_profile.logo_path = str(logo)
    fake = Fake()
    run(job, fake)
    sent = fake.creates[0]["input"]
    assert len(sent["image_urls"]) == 3, "source frame, character, logo"
    assert "Image 3 is the MyBrand logo" in sent["prompt"]
