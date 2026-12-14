"""Reads BRAND_UI_DIR into a UIProfile. Never fails: anything missing uses defaults."""
from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image

from schema import UIProfile

# Taken from the app's tailwind.config.js and the v2 design rules.
DEFAULTS = {
    "colors": {"bg": "#050C17", "surface": "#0A1424", "surface_elevated": "#0F1D31",
               "accent": "#BFE6FF", "text": "#FFFFFF", "muted": "#6B7280", "danger": "#FF4D6D"},
    "button_radius": 28,
    "card_radius": 44,
    "glow_alpha": 0.28,
    "style_notes": ("Dark deep-navy glass UI, ice-blue accent, Inter type, rounded glass cards, "
                    "soft subtle glow on primary buttons."),
}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
README = """Drop MyBrand design assets here (or point BRAND_UI_DIR somewhere else).

- tokens.json   optional: {"colors": {"bg": "#050C17", "accent": "#BFE6FF"}, "button_radius": 28,
                "card_radius": 44, "glow_alpha": 0.28, "style_notes": "..."}
- logo.png      any file with "logo" in its name
- *.png/*.jpg   app screenshots (the first one goes inside the card's phone)
- badges/       app-store.png and google-play.png (store button art)
- *.ttf/*.otf   fonts; names containing Bold / SemiBold / Regular are matched
"""


def _palette(paths: list[Path], count: int = 5) -> list[str]:
    colours: dict[tuple, int] = {}
    for path in paths[:4]:
        with Image.open(path) as image:
            small = image.convert("RGB").resize((64, 64)).quantize(colors=6).convert("RGB")
        for n, rgb in small.getcolors(4096):
            colours[rgb] = colours.get(rgb, 0) + n
    top = sorted(colours, key=colours.get, reverse=True)[:count]
    return ["#%02X%02X%02X" % rgb for rgb in top]


def inspect_ui_dir(ui_dir: Path) -> UIProfile:
    ui_dir = Path(ui_dir)
    if not ui_dir.exists():
        ui_dir.mkdir(parents=True, exist_ok=True)
        (ui_dir / "README.md").write_text(README, "utf-8")
    colors = dict(DEFAULTS["colors"])
    data = {k: v for k, v in DEFAULTS.items() if k != "colors"}
    warnings: list[str] = []
    used_defaults = True

    tokens = ui_dir / "tokens.json"
    if tokens.exists():
        try:
            loaded = json.loads(tokens.read_text("utf-8-sig"))
            for key, value in (loaded.get("colors") or {}).items():
                if isinstance(value, str) and HEX.match(value):
                    colors[key] = value
                else:
                    warnings.append(f"tokens.json: colour '{key}' is not #RRGGBB, ignored")
            for key in ("button_radius", "card_radius", "glow_alpha", "style_notes"):
                if key in loaded:
                    data[key] = type(DEFAULTS[key])(loaded[key])
            used_defaults = False
        except (ValueError, TypeError, AttributeError) as exc:
            warnings.append(f"tokens.json could not be read ({exc}); using defaults")

    files = sorted(p for p in ui_dir.rglob("*") if p.is_file())
    images = [p for p in files if p.suffix.lower() in IMAGE_EXT]
    badges = {p.stem.lower(): str(p) for p in images if p.parent.name.lower() == "badges"}
    images = [p for p in images if p.parent.name.lower() != "badges"]
    logo = next((p for p in images if "logo" in p.stem.lower()), None)
    screens = [p for p in images if "logo" not in p.stem.lower()]
    screens.sort(key=lambda p: ("home" not in p.stem.lower(), p.name))

    fonts: dict[str, str] = {}
    for font in (p for p in files if p.suffix.lower() in (".ttf", ".otf")):
        name = font.stem.lower()
        weight = "semibold" if "semibold" in name else "bold" if "bold" in name else "regular"
        fonts.setdefault(weight, str(font))

    palette: list[str] = []
    try:
        palette = _palette(screens)
    except OSError as exc:
        warnings.append(f"could not read a screenshot: {exc}")

    return UIProfile(source_dir=str(ui_dir), used_defaults=used_defaults and not (logo or screens),
                     colors=colors, fonts=fonts, logo_path=str(logo) if logo else None, badges=badges,
                     screenshots=[str(p) for p in screens[:8]], screenshot_palette=palette,
                     warnings=warnings, **data)
