import json

import numpy as np
import pytest
from PIL import Image

from hud import HUD_TYPES, build_hud
from overlay import CANVAS, render_frames, write_manifest
from schema import CARD_STYLES, UIProfile, BrandCard
from ui_profile import inspect_ui_dir
from brand_card import build_card


@pytest.fixture(scope="module")
def profile(tmp_path_factory) -> UIProfile:
    return inspect_ui_dir(tmp_path_factory.mktemp("ui"))


def alpha(path):
    return np.asarray(Image.open(path).convert("RGBA"))[..., 3]


@pytest.mark.parametrize("style", CARD_STYLES)
def test_every_preset_animates_in_and_settles(tmp_path, profile, style):
    overlay = build_card(BrandCard(style=style, duration_s=2.0), profile)
    frames = render_frames(overlay, [0.0, 1.9], tmp_path)
    first, last = alpha(frames[0]), alpha(frames[1])
    assert Image.open(frames[1]).size == CANVAS
    assert last.mean() > first.mean()
    assert last.max() == 255


def test_presets_move_differently(profile):
    signatures = set()
    for style in CARD_STYLES:
        overlay = build_card(BrandCard(style=style, duration_s=2.0), profile)
        signatures.add(json.dumps(overlay.frame_quads(0.3)))
    assert len(signatures) == 3


def test_device_tilt_uses_depth(profile):
    overlay = build_card(BrandCard(style="card_b_3d_device_tilt", duration_s=2.0), profile)
    phone = next(q for q in overlay.frame_quads(0.4) if q["name"] == "phone")
    assert len({round(c[2], 2) for c in phone["corners"]}) > 1


@pytest.mark.parametrize("hud_type", [t for t in HUD_TYPES if t != "none"])
def test_hud_types_stay_mostly_transparent(tmp_path, profile, hud_type):
    overlay = build_hud(hud_type, "Stop guessing", 2.0, profile)
    frame = render_frames(overlay, [1.5], tmp_path)[0]
    a = alpha(frame)
    assert a.max() > 0 and (a == 0).mean() > 0.7


def test_hud_none_builds_nothing(profile):
    assert build_hud("none", "", 2.0, profile) is None


def test_long_text_stays_inside_the_canvas(tmp_path, profile):
    overlay = build_hud("hook_banner", "a very long hook " * 12, 2.0, profile)
    a = alpha(render_frames(overlay, [1.5], tmp_path)[0])
    assert a[:, 0].max() == 0 and a[:, -1].max() == 0


def test_manifest_lists_every_frame_and_layer(tmp_path, profile):
    overlay = build_card(BrandCard(duration_s=1.0), profile)
    manifest = json.loads(write_manifest(overlay, fps=10, out_dir=tmp_path).read_text("utf-8"))
    assert len(manifest["frames"]) == 10
    assert {l["name"] for l in manifest["layers"]} == {q["name"] for q in manifest["frames"][-1]}
    assert all((tmp_path / l["png"]).exists() for l in manifest["layers"])
