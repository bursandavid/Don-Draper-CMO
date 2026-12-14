"""Needs Blender's Python module (pip install bpy); skipped without it."""
import runpy
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

bpy = pytest.importorskip("bpy")

from overlay import Layer, Overlay, Pose, write_manifest  # noqa: E402

SCRIPT = str(Path(__file__).resolve().parents[1] / "blender_render.py")
RED, GREEN, BLUE, WHITE = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)


@pytest.fixture(autouse=True)
def empty_base_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def test_artwork_keeps_its_orientation_and_colours(tmp_path, monkeypatch):
    art = Image.new("RGBA", (400, 400))
    pen = ImageDraw.Draw(art)
    for box, colour in (((0, 0, 199, 199), RED), ((200, 0, 399, 199), GREEN),
                        ((0, 200, 199, 399), BLUE), ((200, 200, 399, 399), WHITE)):
        pen.rectangle(box, fill=colour)
    overlay = Overlay("x", 0.1, [Layer("art", art, 540, 960)], lambda *a: Pose())
    write_manifest(overlay, 10, tmp_path / "job1" / "overlays" / "x")
    monkeypatch.setattr(sys, "argv", ["blender", "--", "job1", str(tmp_path)])
    runpy.run_path(SCRIPT, run_name="__main__")

    frame = Image.open(tmp_path / "job1" / "overlays" / "x" / "frame_0000.png").convert("RGBA")
    for point, colour in (((440, 860), RED), ((640, 860), GREEN), ((440, 1060), BLUE), ((640, 1060), WHITE)):
        pixel = frame.getpixel(point)
        assert pixel[3] > 250
        assert all(abs(a - b) < 8 for a, b in zip(pixel, colour)), (point, pixel)
    assert frame.getpixel((50, 50))[3] == 0


def test_soft_glows_blend_like_the_fallback_renderer(tmp_path, monkeypatch):
    """A half-strength glow over the dark backdrop must not look brighter than in Pillow."""
    overlay = Overlay("x", 0.1, [
        Layer("base", Image.new("RGBA", (400, 400), (5, 12, 23, 255)), 540, 960),
        Layer("glow", Image.new("RGBA", (400, 400), (191, 230, 255, 72)), 540, 960),
    ], lambda *a: Pose())
    write_manifest(overlay, 10, tmp_path / "job1" / "overlays" / "x")
    monkeypatch.setattr(sys, "argv", ["blender", "--", "job1", str(tmp_path)])
    runpy.run_path(SCRIPT, run_name="__main__")

    pixel = Image.open(tmp_path / "job1" / "overlays" / "x" / "frame_0000.png").convert("RGBA").getpixel((540, 960))
    expected = [round(5 + (191 - 5) * 72 / 255), round(12 + (230 - 12) * 72 / 255), round(23 + (255 - 23) * 72 / 255)]
    assert all(abs(a - b) < 6 for a, b in zip(pixel[:3], expected)), (pixel, expected)


def test_the_hud_stage_renders_through_blender_without_the_app(tmp_path, settings):
    """step3 -> subprocess -> bpy module -> PNG frames: the whole wiring."""
    from config import ROOT
    from schema import Plan, Shot
    from step3_blender_hud import render_overlays

    settings.blender_scene_path = tmp_path / "base.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(settings.blender_scene_path), copy=True)
    plan = Plan(job_id="j", source_url="u", shots=[
        Shot(index=1, start_s=0, end_s=0.2, hud_overlay_type="hook_banner", hud_text="Hi")])
    plan.brand_card.enabled = False
    job_dir = settings.jobs_dir / "j"
    assert render_overlays(plan, job_dir, settings) == "blender"
    assert len(list((job_dir / "overlays" / "shot_01").glob("frame_*.png"))) == 6
