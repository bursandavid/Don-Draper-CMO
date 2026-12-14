import pytest

import step1_ingest
from conftest import make_video
from schema import Plan


@pytest.mark.parametrize("allow, headline", [(False, "Train smarter"), (True, "AI words")])
def test_the_approved_card_wording_only_changes_when_allowed(tmp_path, settings, monkeypatch, allow, headline):
    settings.whisper_model, settings.brand_card_ai_text = "", allow
    monkeypatch.setattr(step1_ingest, "analyze",
                        lambda *a, **k: {"shots": [], "brand_card": {"headline": "AI words"}})
    plan = Plan(job_id="j", source_url="u")
    (tmp_path / "job").mkdir()
    step1_ingest.ingest(plan, tmp_path / "job", settings, make_video(tmp_path / "a.mp4", seconds=2))
    assert plan.brand_card.headline == headline
