import json

import httpx
import pytest

from schema import Plan, Shot
from step4_seedance import BudgetExceeded, RevanaError, generate_shots


class Fake:
    """In-memory stand-in for the Revana HTTP API."""

    def __init__(self, quote=1.0, refuse_modes=0, rate_limit_once=False, fail_first=None):
        self.quote, self.refuse_modes = quote, refuse_modes
        self.rate_limit_once, self.fail_first = rate_limit_once, fail_first
        self.quotes, self.creates, self.keys, self.uploads = [], [], [], 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "storage.test":
            return httpx.Response(200, content=b"video" if request.method == "GET" else b"")
        if path == "/v1/uploads":
            self.uploads += 1
            return httpx.Response(200, json={"url": f"https://files.test/{self.uploads}",
                                             "upload_url": "https://storage.test/put", "upload_headers": {}})
        if path == "/v1/generations/quote":
            self.quotes.append(json.loads(request.content)["input"])
            if len(self.quotes) <= self.refuse_modes:
                return httpx.Response(422, json={"error": {"code": "invalid_input", "message": "no"}})
            return httpx.Response(200, json={"quoted_usd": self.quote})
        if path == "/v1/generations":
            self.keys.append(request.headers["Idempotency-Key"])
            if self.rate_limit_once:
                self.rate_limit_once = False
                return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": {"code": "rate_limited"}})
            self.creates.append(json.loads(request.content))
            return httpx.Response(202, json={"id": f"gen_{len(self.creates)}", "status": "queued"})
        if path.endswith("/content"):
            assert request.headers["Authorization"] == "Bearer k"
            return httpx.Response(302, headers={"Location": "https://storage.test/out.mp4"})
        if path.startswith("/v1/generations/gen_"):
            gen = path.rsplit("/", 1)[1]
            if self.fail_first and gen == "gen_1":
                return httpx.Response(200, json={"id": gen, "status": "failed", "error": self.fail_first})
            return httpx.Response(200, json={"id": gen, "status": "succeeded", "cost_usd": self.quote})
        return httpx.Response(404)


@pytest.fixture
def job(tmp_path, settings):
    settings.revana_api_key = "k"
    settings.revana_poll_s = 0
    (tmp_path / "shots").mkdir()
    plan = Plan(job_id="j", source_url="u", shots=[
        Shot(index=1, start_s=0, end_s=2.5, motion_prompt="move"),
        Shot(index=2, start_s=2.5, end_s=9, motion_prompt="move")])
    for shot in plan.shots:
        for attr, name in (("keyframe_path", f"shots/keyframe_{shot.index:02d}.png"),
                           ("ref_path", f"shots/ref_{shot.index:02d}.mp4")):
            (tmp_path / name).write_bytes(b"data")
            setattr(shot, attr, name)
    return plan, tmp_path, settings


def run(job, fake):
    plan, job_dir, settings = job
    saved = []
    generate_shots(plan, job_dir, settings, transport=httpx.MockTransport(fake),
                   save=lambda: saved.append(plan.model_dump()), sleep=lambda s: None,
                   prepare_ref=lambda src, dst, seconds: src)
    return saved


def test_happy_path_downloads_every_shot(job):
    job[2].revana_model = "seedance-2.5"
    fake = Fake()
    run(job, fake)
    plan, job_dir, _ = job
    assert [(job_dir / s.raw_path).read_bytes() for s in plan.shots] == [b"video", b"video"]
    body = fake.creates[0]
    assert body["model"] == "seedance-2.5"
    assert body["input"]["resolution"] == "720p" and body["input"]["aspect_ratio"] == "9:16"
    assert body["input"]["image_url"] and body["input"]["video_urls"]
    assert [c["input"]["duration"] for c in fake.creates] == [4, 7]
    assert plan.shots[0].generation.cost_usd == 1.0


def test_refused_input_combination_falls_back_to_reference_mode(job):
    fake = Fake(refuse_modes=1)
    run(job, fake)
    assert "image_url" not in fake.creates[0]["input"]
    assert fake.creates[0]["input"]["image_urls"] and fake.creates[0]["input"]["video_urls"]
    assert job[0].shots[0].generation.mode == "reference"


def test_over_budget_spends_nothing(job):
    job[2].revana_max_cost_usd = 1.5
    fake = Fake(quote=1.0)
    with pytest.raises(BudgetExceeded):
        run(job, fake)
    assert fake.creates == []


def test_rate_limit_retries_with_the_same_key(job):
    fake = Fake(rate_limit_once=True)
    run(job, fake)
    assert fake.keys[0] == fake.keys[1]


def test_saved_generation_is_polled_not_bought_again(job):
    fake = Fake()
    run(job, fake)
    plan, job_dir, _ = job
    (job_dir / plan.shots[0].raw_path).unlink()
    again = Fake()
    run(job, again)
    assert again.creates == [] and again.uploads == 0
    assert (job_dir / plan.shots[0].raw_path).read_bytes() == b"video"


def test_retryable_failure_gets_a_new_key(job):
    fake = Fake(fail_first={"code": "model_busy", "message": "busy", "retryable": True})
    run(job, fake)
    assert len(fake.creates) == 3 and len(set(fake.keys)) == 3


def test_permanent_failure_stops_with_the_reason(job):
    fake = Fake(fail_first={"code": "content_policy", "message": "nope", "retryable": False})
    with pytest.raises(RevanaError, match="content_policy"):
        run(job, fake)


def test_missing_key_is_a_clear_error(job):
    job[2].revana_api_key = ""
    with pytest.raises(RevanaError, match="REVANA_API_KEY"):
        run(job, Fake())


class Broken(Fake):
    """Every create call answers with the given status."""

    def __init__(self, status, **kw):
        super().__init__(**kw)
        self.status = status

    def __call__(self, request):
        if request.url.path == "/v1/generations":
            self.keys.append(request.headers["Idempotency-Key"])
            self.creates.append(json.loads(request.content))
            return httpx.Response(self.status, json={"error": {"code": "x", "message": "x"}})
        return super().__call__(request)


def test_rejected_purchase_can_simply_be_run_again(job):
    with pytest.raises(RevanaError, match="402"):
        run(job, Broken(402))
    fake = Fake()
    run(job, fake)
    assert len(fake.creates) == 2


def test_unknown_purchase_is_resent_with_the_same_key_and_body(job):
    broken = Broken(503)
    with pytest.raises(RevanaError):
        run(job, broken)
    fake = Fake()
    run(job, fake)
    assert fake.keys[0] == broken.keys[0]
    assert fake.creates[0] == broken.creates[0]


class Priced(Fake):
    """A different price per input shape; `None` means refused."""

    def __init__(self, first_frame_video, reference, first_frame):
        super().__init__()
        self.prices = (first_frame_video, reference, first_frame)

    def __call__(self, request):
        if request.url.path == "/v1/generations/quote":
            data = json.loads(request.content)["input"]
            shape = 1 if "image_urls" in data else 0 if "video_urls" in data else 2
            price = self.prices[shape]
            if price is None:
                return httpx.Response(422, json={"error": {"code": "invalid_input"}})
            return httpx.Response(200, json={"quoted_usd": price})
        return super().__call__(request)


def test_the_cheapest_shape_that_uses_the_input_clip_wins(job):
    run(job, Priced(1.25, 0.75, 0.10))
    assert job[0].shots[0].generation.mode == "reference"
    assert job[0].shots[0].generation.quoted_usd == 0.75


def test_clip_is_dropped_only_when_every_clip_shape_is_refused(job):
    run(job, Priced(None, None, 0.5))
    assert job[0].shots[0].generation.mode == "first_frame"


@pytest.mark.parametrize("model", ["kling-2.6-motion-control", "kling-3.0-motion-control", "wan-2.2-animate"])
def test_motion_transfer_models_get_one_picture_and_one_clip(job, model):
    job[2].revana_model = model
    fake = Fake()
    run(job, fake)
    data = fake.creates[0]["input"]
    assert set(data) == {"prompt", "image_url", "video_url", "resolution"}
    assert data["image_url"] != data["video_url"]
    assert len(fake.quotes) == 2  # one quote per shot: there is only one shape to price
    assert job[0].shots[0].generation.mode == "motion"


def test_quote_only_reports_the_price_and_buys_nothing(job):
    plan, job_dir, settings = job
    fake = Priced(1.25, 0.75, 0.10)
    total = generate_shots(plan, job_dir, settings, transport=httpx.MockTransport(fake), sleep=lambda s: None,
                           prepare_ref=lambda src, dst, seconds: src, quote_only=True)
    assert total == 1.5
    assert fake.creates == [] and plan.revana_charges == []
