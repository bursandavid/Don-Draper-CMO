import pytest
from pydantic import ValidationError

from schema import CARD_STYLES, Plan, Shot, BrandCard, load_plan, save_plan


def make_plan(**kw):
    return Plan(job_id="job1", source_url="https://www.tiktok.com/@a/video/1", **kw)


def test_plan_roundtrips_through_disk(tmp_path):
    plan = make_plan(plain_text_notes="hook: go", shots=[Shot(index=1, start_s=0, end_s=2.5)])
    save_plan(plan, tmp_path / "plan.json")
    again = load_plan(tmp_path / "plan.json")
    assert again == plan
    assert again.shots[0].duration_s == 2.5


def test_three_card_presets_are_offered():
    assert CARD_STYLES == ("card_a_slide_reveal", "card_b_3d_device_tilt", "card_c_kinetic_pop")


def test_unknown_card_style_is_rejected():
    with pytest.raises(ValidationError):
        BrandCard(style="card_z")


def test_shot_must_have_positive_length():
    with pytest.raises(ValidationError):
        Shot(index=1, start_s=2, end_s=2)


def test_plan_starts_with_every_step_pending():
    assert {s.status for s in make_plan().step_status.values()} == {"pending"}
    assert list(make_plan().step_status) == ["ingest", "keyframes", "hud", "seedance", "upscale_qa"]


def test_job_id_cannot_escape_the_jobs_folder():
    with pytest.raises(ValidationError):
        Plan(job_id="../evil", source_url="x")
