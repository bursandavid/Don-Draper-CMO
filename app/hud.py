"""Per-shot HUD accents. Same Layer/Pose model as the card."""
from __future__ import annotations

from PIL import Image, ImageDraw

from draw import pill, rgba, rounded, text_image
from overlay import CANVAS, Layer, Overlay, Pose, ease_out, ease_out_back, progress
from schema import HUD_TYPES, UIProfile

__all__ = ["HUD_TYPES", "build_hud"]
MID = CANVAS[0] / 2


def _fade_out(t: float, duration: float) -> float:
    return progress(duration - t, 0, 0.2)


def build_hud(hud_type: str, text: str, duration: float, profile: UIProfile) -> Overlay | None:
    text = (text or "").strip()
    if hud_type == "none" or hud_type not in HUD_TYPES:
        return None
    if not text and hud_type in ("hook_banner", "stat_chip", "cta_lower_third"):
        return None
    name = f"hud_{hud_type}"

    if hud_type == "hook_banner":
        layers = [Layer("banner", pill(profile, text, 60, max_width=800, max_lines=3), MID, 360)]

        def animate(_, t, d):
            p = progress(t, 0.05, 0.35)
            return Pose(scale=0.6 + 0.4 * ease_out_back(p), alpha=p * _fade_out(t, d))

    elif hud_type in ("stat_chip", "cta_lower_third"):
        lower = hud_type == "cta_lower_third"
        chip = pill(profile, text, 54 if lower else 44, primary=lower, max_width=700 if lower else 440)
        layers = [Layer("chip", chip, MID if lower else 60 + chip.width / 2, 1500 if lower else 520)]

        def animate(_, t, d, lower=lower):
            p = ease_out(progress(t, 0.1, 0.4))
            shift = {"dy": 200 * (1 - p)} if lower else {"dx": -500 * (1 - p)}
            return Pose(alpha=p * _fade_out(t, d), **shift)

    elif hud_type == "progress_bar":
        width = 840
        layers = [
            Layer("track", rounded((width, 18), 9, rgba(profile, "surface", 0.85)), MID, 1640),
            Layer("fill", rounded((width, 18), 9, rgba(profile, "accent")), MID, 1640),
        ]

        def animate(layer, t, d):
            if layer == "track":
                return Pose()
            done = max(0.01, progress(t, 0, d))
            return Pose(sx=done, dx=-width / 2 * (1 - done))

    else:  # rep_counter
        count = max(1, int(duration))
        label = text or "REPS"
        layers = []
        for i in range(count):
            disc = Image.new("RGBA", (240, 240), (0, 0, 0, 0))
            ImageDraw.Draw(disc).ellipse((3, 3, 236, 236), fill=rgba(profile, "surface", 0.88),
                                         outline=rgba(profile, "accent"), width=6)
            number = text_image(profile, str(i + 1), 100, "bold", max_width=200, max_lines=1)
            disc.alpha_composite(number, ((240 - number.width) // 2, 38))
            small = text_image(profile, label, 30, "semibold", "accent", 190, 1)
            disc.alpha_composite(small, ((240 - small.width) // 2, 165))
            layers.append(Layer(f"rep{i}", disc, 890, 560))

        def animate(layer, t, d, count=count):
            i = int(layer[3:])
            slot = d / count
            visible = i * slot <= t < (i + 1) * slot or (i == count - 1 and t >= d - slot)
            p = progress(t, i * slot, 0.18)
            return Pose(scale=0.7 + 0.3 * ease_out_back(p), alpha=1.0 if visible else 0.0)

    return Overlay(name, duration, layers, animate)
