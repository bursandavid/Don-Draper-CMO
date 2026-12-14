"""Drives the real Playwright code against a local stand-in for Google Flow.

This proves the browser logic works; it cannot prove the selectors match Google's page.
"""
import pytest
from PIL import Image

from schema import Plan, Shot
from step2_flow_keyframes import FlowBrowser, FlowError, generate_keyframes

FAKE_FLOW = """<!doctype html><meta charset="utf-8">
<button onclick="document.body.dataset.opened=1">New project</button>
<textarea></textarea>
<button aria-label="Generate" onclick="make()">Create</button>
<script>
function make() {
  const c = document.createElement('canvas'); c.width = 720; c.height = 1280;
  const g = c.getContext('2d'); g.fillStyle = '#123456'; g.fillRect(0, 0, 720, 1280);
  const img = new Image(); img.alt = 'Generated image'; img.src = c.toDataURL(); document.body.appendChild(img);
}
</script>"""


@pytest.fixture
def fake_flow(tmp_path, settings):
    page = tmp_path / "flow.html"
    page.write_text(FAKE_FLOW, "utf-8")
    settings.flow_mode = "playwright"
    settings.flow_url = page.as_uri()
    settings.flow_profile_dir = tmp_path / "profile"
    settings.flow_headless = True
    settings.flow_timeout_s = 20
    settings.flow_retries = 0
    try:
        with FlowBrowser(settings):
            pass
    except FlowError as exc:
        pytest.skip(f"no browser available: {exc}")
    return settings


def plan_with_one_shot(tmp_path):
    (tmp_path / "job" / "shots").mkdir(parents=True)
    return Plan(job_id="j", source_url="u", shots=[Shot(index=1, start_s=0, end_s=2, keyframe_prompt="a runner")])


def test_prompt_is_submitted_and_the_new_image_saved(tmp_path, fake_flow):
    plan = plan_with_one_shot(tmp_path)
    generate_keyframes(plan, tmp_path / "job", fake_flow)
    with Image.open(tmp_path / "job" / plan.shots[0].keyframe_path) as image:
        assert image.size == (720, 1280)
        assert image.convert("RGB").getpixel((10, 10)) == (0x12, 0x34, 0x56)


def test_a_changed_page_names_the_selector_and_saves_evidence(tmp_path, fake_flow):
    (tmp_path / "flow.html").write_text("<p>redesigned</p>", "utf-8")
    with pytest.raises(FlowError, match="prompt_box"):
        generate_keyframes(plan_with_one_shot(tmp_path), tmp_path / "job", fake_flow)
    assert list((tmp_path / "job" / "debug").glob("*.png"))


def test_signed_out_page_says_how_to_sign_in(tmp_path, fake_flow):
    (tmp_path / "flow.html").write_text("<a href='#'>Sign in</a>", "utf-8")
    with pytest.raises(FlowError, match="--login"):
        generate_keyframes(plan_with_one_shot(tmp_path), tmp_path / "job", fake_flow)
