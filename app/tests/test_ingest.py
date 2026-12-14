import pytest

from llm import apply_analysis, fallback_analysis, parse_llm_json
from schema import Plan, Shot
from step1_ingest import check_url, normalize_shots
from step3_blender_hud import overlays_for


def test_short_shots_merge_and_long_shots_split():
    assert normalize_shots([(0, 0.5), (0.5, 3), (3, 3.4), (3.4, 6)], 2.0, 10.0) == [(0, 3.4), (3.4, 6)]
    assert normalize_shots([(0, 25)], 2.0, 10.0) == [(0, 25 / 3), (25 / 3, 50 / 3), (50 / 3, 25)]


def test_single_tiny_video_is_one_shot():
    assert normalize_shots([(0, 1.0)], 2.0, 10.0) == [(0, 1.0)]


@pytest.mark.parametrize("url", [
    "https://www.tiktok.com/@u/video/123", "https://vm.tiktok.com/ZM1/", "https://www.instagram.com/reel/Cx/"])
def test_allowed_urls(url):
    assert check_url(url) == url


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "https://evil.com/?tiktok.com", "http://127.0.0.1/a", "https://nottiktok.com/x",
    "-o/tmp/x"])
def test_refused_urls(url):
    with pytest.raises(ValueError):
        check_url(url)


def plan_with_shots():
    return Plan(job_id="j", source_url="u", shots=[Shot(index=1, start_s=0, end_s=2), Shot(index=2, start_s=2, end_s=5)])


def test_llm_json_is_applied_and_bad_values_are_neutralised():
    plan = plan_with_shots()
    data = parse_llm_json('```json\n{"shots":[{"index":1,"keyframe_prompt":"k","motion_prompt":"m",'
                          '"hud_overlay_type":"lasers","hud_text":"x"}],"brand_card":{"headline":"H","style":"bogus"}}\n```')
    apply_analysis(plan, data)
    assert plan.shots[0].keyframe_prompt == "k" and plan.shots[0].hud_overlay_type == "none"
    assert plan.shots[1].keyframe_prompt, "missing shots get fallback prompts"
    assert plan.brand_card.headline == "H" and plan.brand_card.style == "card_b_3d_device_tilt"


def test_fallback_prompts_carry_the_notes_and_hook():
    plan = plan_with_shots()
    plan.plain_text_notes = "swap hero for a boxer; hook: No more guessing"
    apply_analysis(plan, fallback_analysis(plan))
    assert "boxer" in plan.shots[0].keyframe_prompt and "boxer" in plan.shots[0].motion_prompt
    plan.brand_card.enabled = False
    assert [o.name for o in overlays_for(plan, 30)] == ["shot_01"]
