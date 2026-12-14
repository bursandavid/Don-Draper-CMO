import pytest

from schema import Plan, Shot
from step2_flow_keyframes import ManualStepRequired, generate_keyframes, load_selectors


def plan_one(tmp_path):
    (tmp_path / "shots").mkdir()
    return Plan(job_id="j", source_url="u", shots=[Shot(index=1, start_s=0, end_s=2, keyframe_prompt="a runner")])


def test_manual_mode_writes_prompts_then_accepts_dropped_files(tmp_path, settings):
    settings.flow_mode = "manual"
    plan = plan_one(tmp_path)
    with pytest.raises(ManualStepRequired):
        generate_keyframes(plan, tmp_path, settings)
    assert "a runner" in (tmp_path / "shots" / "flow_prompts.md").read_text("utf-8")
    (tmp_path / "shots" / "keyframe_01.png").write_bytes(b"png")
    generate_keyframes(plan, tmp_path, settings)
    assert plan.shots[0].keyframe_path == "shots/keyframe_01.png"


def test_selector_file_covers_every_control():
    selectors = load_selectors()
    for key in ("prompt_box", "generate_button", "result_image"):
        assert selectors[key], key
