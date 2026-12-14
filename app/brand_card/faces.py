"""Static artwork of the card. Placeholders are used wherever an asset is missing."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from draw import pill, rgba, rounded, text_image, with_glow
from overlay import CANVAS, Layer
from schema import UIProfile, BrandCard

PHONE = (400, 840)  # inner area has the app screen's own aspect ratio


def _backdrop(profile: UIProfile, opacity: float) -> Image.Image:
    image = Image.new("RGBA", CANVAS, rgba(profile, "bg", opacity))
    glow = Image.new("RGBA", CANVAS, rgba(profile, "accent", 0)[:3] + (0,))
    mask = Image.new("L", CANVAS, 0)
    ImageDraw.Draw(mask).ellipse((90, 520, 990, 1420), fill=38)
    glow.putalpha(mask.filter(ImageFilter.GaussianBlur(160)))
    image.alpha_composite(glow)
    return image


def _asset(explicit: str | None, fallback: str | None) -> Image.Image | None:
    for path in (explicit, fallback):
        if path and Path(path).exists():
            try:
                return Image.open(path).convert("RGBA")
            except OSError:
                continue
    return None


def _phone(card: BrandCard, profile: UIProfile) -> Image.Image:
    shot = _asset(card.placeholders.screenshot_path,
                  profile.screenshots[0] if profile.screenshots else None)
    inner = (PHONE[0] - 24, PHONE[1] - 24)
    if shot is None:
        screen = Image.new("RGBA", inner, rgba(profile, "surface"))
        for i in range(4):
            screen.alpha_composite(rounded((inner[0] - 48, 150), profile.card_radius,
                                           rgba(profile, "surface_elevated")), (24, 90 + i * 180))
        screen.alpha_composite(text_image(profile, "APP SCREEN", 34, color="accent"), (80, 30))
    else:
        scale = max(inner[0] / shot.width, inner[1] / shot.height)
        big = shot.resize((round(shot.width * scale), round(shot.height * scale)), Image.Resampling.LANCZOS)
        left = (big.width - inner[0]) // 2
        screen = big.crop((left, 0, left + inner[0], inner[1]))
    mask = rounded(inner, 52, (255, 255, 255, 255)).getchannel("A")
    phone = rounded(PHONE, 64, rgba(profile, "surface_elevated"), rgba(profile, "accent", 0.45), 3)
    phone.paste(screen, (12, 12), mask)
    return with_glow(phone, rgba(profile, "accent"), 0.16, blur=44, drop=14)


def _logo(card: BrandCard, profile: UIProfile) -> Image.Image:
    logo = _asset(card.placeholders.logo_path, profile.logo_path)
    if logo is None:
        logo = rounded((150, 150), 36, rgba(profile, "surface_elevated"), rgba(profile, "accent", 0.5), 3)
        logo.alpha_composite(text_image(profile, "M", 90, color="accent"),
                             (40, 18))
        return logo
    logo = logo.resize((150, 150), Image.Resampling.LANCZOS)
    mask = rounded((150, 150), 36, (255, 255, 255, 255)).getchannel("A")
    out = Image.new("RGBA", (150, 150), (0, 0, 0, 0))
    out.paste(logo, (0, 0), mask)
    return out


BADGE_HEIGHT = 96


def _badge(name: str, profile: UIProfile) -> Image.Image:
    """The store's own button art from assets/brand_ui/badges, or a text placeholder."""
    art = _asset(profile.badges.get(name.lower().replace(" ", "-")), None)
    if art is not None:
        return art.resize((round(art.width * BADGE_HEIGHT / art.height), BADGE_HEIGHT), Image.Resampling.LANCZOS)
    chip = rounded((300, BADGE_HEIGHT), 20, rgba(profile, "surface", 0.9), rgba(profile, "accent", 0.3))
    label = text_image(profile, name, 32, "semibold", max_width=260, max_lines=1)
    chip.alpha_composite(label, ((300 - label.width) // 2, (BADGE_HEIGHT - label.height) // 2))
    return chip


def _badges(card: BrandCard, profile: UIProfile) -> Image.Image:
    chips = [_badge(name, profile) for name in card.placeholders.store_badges]
    row = Image.new("RGBA", (sum(c.width for c in chips) + 28 * (len(chips) - 1), BADGE_HEIGHT), (0, 0, 0, 0))
    x = 0
    for chip in chips:
        row.alpha_composite(chip, (x, 0))
        x += chip.width + 28
    return row


def card_layers(card: BrandCard, profile: UIProfile) -> list[Layer]:
    """Back to front. Kept inside the area TikTok/Reels do not cover."""
    mid = CANVAS[0] / 2
    layers = [
        Layer("backdrop", _backdrop(profile, 0.97 if card.mode == "append" else 0.86), mid, CANVAS[1] / 2),
        Layer("phone", _phone(card, profile), mid, 890),
        Layer("logo", _logo(card, profile), mid, 160),
        Layer("headline", text_image(profile, card.headline, 76, "bold"), mid, 292),
        Layer("subline", text_image(profile, card.subline, 38, "regular", "accent"), mid, 392),
        Layer("cta", pill(profile, card.cta, 56, primary=True, max_width=700, max_lines=1), mid, 1398),
    ]
    if card.placeholders.store_badges:
        layers.append(Layer("badges", _badges(card, profile), mid, 1528))
    if card.note.strip():
        layers.append(Layer("note", text_image(profile, card.note, 36, "semibold", "accent", 880, 2), mid, 1630))
    return layers
