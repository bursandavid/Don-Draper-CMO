"""Turns the plain-text notes into card overrides, a hook line and the creative remainder.

Card wording is handled here (not by the LLM) so an override always works and
never changes the job id, which keeps paid generations reusable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from util import fingerprint

STYLE_WORDS = {
    "card_a_slide_reveal": r"card_a_slide_reveal|slide[ _-]?reveal",
    "card_b_3d_device_tilt": r"card_b_3d_device_tilt|3d[ _-]?(device[ _-]?)?tilt|device[ _-]?tilt",
    "card_c_kinetic_pop": r"card_c_kinetic_pop|kinetic[ _-]?pop",
}
TEXT_FIELDS = {"note": r"card[ _-]note", "cta": r"cta", "headline": r"card[ _-]headline", "subline": r"card[ _-]subline"}
STARTS_CARD = re.compile(r"^(card\b|card_[abc]_|cta\s*:|(use |make )?(the )?(overlay card|card overlay))", re.I)
NO_CARD = re.compile(r"^(please )?(no|without|skip|remove)\b( the| a)?( end| promo| download)?( brand)? card( please)?\W*$", re.I)
FILLER = r"\b(use|the|a|an|please|card|style|animation|preset|option|with|for|end)\b"


def _is_card_setting(segment: str) -> bool:
    """Only clear card wording counts: "a boxer doing card tricks" is a creative note."""
    if STARTS_CARD.match(segment) or NO_CARD.match(segment) or re.search(r"card_[abc]_", segment, re.I):
        return True
    for pattern in STYLE_WORDS.values():
        if re.search(pattern, segment, re.I):
            rest = re.sub(FILLER, "", re.sub(pattern, "", segment, flags=re.I), flags=re.I)
            return not rest.strip(" .,:!-")
    return False


@dataclass
class ParsedNotes:
    creative: str
    card: dict
    hook: str


def parse_notes(notes: str) -> ParsedNotes:
    card: dict = {}
    creative: list[str] = []
    hook = ""
    for segment in (s.strip() for s in re.split(r"[;\n|]+", notes or "")):
        if not segment:
            continue
        match = re.match(r"hook\s*:\s*(.+)", segment, re.I)
        if match:
            hook = match.group(1).strip()  # on-screen text only: never re-runs paid stages
            continue
        if not _is_card_setting(segment):
            creative.append(segment)
            continue
        for key, label in TEXT_FIELDS.items():
            match = re.match(rf"{label}\s*:\s*(.+)", segment, re.I)
            if match:
                card[key] = match.group(1).strip()
                break
        else:
            for style, pattern in STYLE_WORDS.items():
                if re.search(pattern, segment, re.I):
                    card["style"] = style
            if re.search(r"\b(no|without|skip|remove)\b[\w ]*\bcard\b", segment, re.I):
                card["enabled"] = False
            match = re.search(r"card[^,]*?(\d+(?:\.\d+)?)\s*(?:s|sec|seconds)\b", segment, re.I)
            if match:
                card["duration_s"] = min(10.0, max(1.0, float(match.group(1))))
            if re.search(r"card[^,]*\boverlay\b|\boverlay\b[^,]*card", segment, re.I):
                card["mode"] = "overlay"
    return ParsedNotes("; ".join(creative), card, hook)


def canonical_url(url: str) -> str:
    """The same video shared twice must be the same job: share links add tracking parameters."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        return url.strip()
    host = re.sub(r"^(www|m)\.", "", (parsed.hostname or "").lower())
    path = parsed.path.rstrip("/")
    if host == "instagram.com":
        path = re.sub(r"^/reels/", "/reel/", path)
    return f"https://{host}{path}"


def job_id_for(url: str, notes: str, mock: bool = False) -> str:
    digest = fingerprint(canonical_url(url), parse_notes(notes).creative.lower())
    return f"mock-{digest}" if mock else digest
