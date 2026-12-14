"""The swappable "Download MyBrand" card.

faces.py draws the pieces, presets/<style>.py moves them. To add a style: add a
preset file with animate(layer_name, t, duration), list it in PRESETS and add the
name to schema.CARD_STYLES. Nothing else in the pipeline changes.
"""
from __future__ import annotations

from overlay import Overlay
from schema import UIProfile, BrandCard

from .faces import card_layers
from .presets import card_a_slide_reveal, card_b_3d_device_tilt, card_c_kinetic_pop

PRESETS = {
    "card_a_slide_reveal": card_a_slide_reveal.animate,
    "card_b_3d_device_tilt": card_b_3d_device_tilt.animate,
    "card_c_kinetic_pop": card_c_kinetic_pop.animate,
}


def build_card(card: BrandCard, profile: UIProfile) -> Overlay:
    preset = PRESETS[card.style]
    stretch = max(1.0, 2.0 / card.duration_s)  # short cards play the same moves faster

    def animate(name: str, t: float, duration: float):
        return preset(name, t * stretch, duration * stretch)

    return Overlay("brand_card", card.duration_s, card_layers(card, profile), animate)
