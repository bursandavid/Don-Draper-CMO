import json

from PIL import Image

from ui_profile import DEFAULTS, inspect_ui_dir


def test_missing_dir_is_created_and_defaults_used(tmp_path):
    profile = inspect_ui_dir(tmp_path / "nope")
    assert (tmp_path / "nope" / "README.md").exists()
    assert profile.colors == DEFAULTS["colors"]
    assert profile.used_defaults is True
    assert profile.logo_path is None


def test_tokens_logo_screens_and_fonts_are_picked_up(tmp_path):
    (tmp_path / "tokens.json").write_text(json.dumps({"colors": {"accent": "#FF0000"}, "button_radius": 8}), "utf-8")
    Image.new("RGBA", (64, 64), (0, 0, 0, 255)).save(tmp_path / "logo.png")
    Image.new("RGB", (100, 200), (10, 200, 10)).save(tmp_path / "screen_home.png")
    (tmp_path / "Inter_700Bold.ttf").write_bytes(b"x")
    profile = inspect_ui_dir(tmp_path)
    assert profile.colors["accent"] == "#FF0000"
    assert profile.colors["bg"] == DEFAULTS["colors"]["bg"]
    assert profile.button_radius == 8
    assert profile.logo_path.endswith("logo.png")
    assert [p.endswith("screen_home.png") for p in profile.screenshots] == [True]
    assert profile.fonts["bold"].endswith("Inter_700Bold.ttf")
    assert "#0AC80A" in profile.screenshot_palette


def test_broken_tokens_file_does_not_fail(tmp_path):
    (tmp_path / "tokens.json").write_text("{nope", "utf-8")
    profile = inspect_ui_dir(tmp_path)
    assert profile.colors == DEFAULTS["colors"]
    assert any("tokens.json" in w for w in profile.warnings)


def test_bad_colour_value_is_ignored(tmp_path):
    (tmp_path / "tokens.json").write_text(json.dumps({"colors": {"accent": "blue-ish"}}), "utf-8")
    assert inspect_ui_dir(tmp_path).colors["accent"] == DEFAULTS["colors"]["accent"]
