"""The plan.json contract. Every stage reads it, changes its own fields and saves it."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CARD_STYLES = ("card_a_slide_reveal", "card_b_3d_device_tilt", "card_c_kinetic_pop")
CardStyle = Literal["card_a_slide_reveal", "card_b_3d_device_tilt", "card_c_kinetic_pop"]
HUD_TYPES = ("none", "hook_banner", "stat_chip", "rep_counter", "progress_bar", "cta_lower_third")
STEPS = ("ingest", "keyframes", "hud", "seedance", "upscale_qa")
PLAN_VERSION = 1


class Model(BaseModel):
    model_config = ConfigDict(validate_assignment=True, extra="ignore")


class CardPlaceholders(Model):
    logo_path: str | None = None
    screenshot_path: str | None = None
    store_badges: list[str] = Field(default_factory=lambda: ["App Store"])


class BrandCard(Model):
    enabled: bool = True
    style: CardStyle = "card_b_3d_device_tilt"
    mode: Literal["append", "overlay"] = "append"
    duration_s: float = Field(3.0, ge=1.0, le=10.0)
    headline: str = "Train smarter"
    subline: str = "Your AI coach for every set and meal"
    cta: str = "Download MyBrand"
    note: str = ""
    placeholders: CardPlaceholders = Field(default_factory=CardPlaceholders)


class UIProfile(Model):
    source_dir: str = ""
    used_defaults: bool = True
    colors: dict[str, str] = Field(default_factory=dict)
    fonts: dict[str, str] = Field(default_factory=dict)
    button_radius: int = 28
    card_radius: int = 44
    glow_alpha: float = 0.28
    style_notes: str = ""
    logo_path: str | None = None
    screenshots: list[str] = Field(default_factory=list)
    badges: dict[str, str] = Field(default_factory=dict)
    screenshot_palette: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TranscriptSegment(Model):
    start_s: float
    end_s: float
    text: str


class Generation(Model):
    """Paid Seedance job state, saved so a retry polls instead of buying again."""

    generation_id: str | None = None
    idempotency_key: str | None = None
    input_hash: str | None = None
    mode: str | None = None
    attempt: int = 0
    status: str | None = None
    request: dict | None = None  # exact body bought, for safe resends
    quoted_usd: float | None = None
    cost_usd: float | None = None


class Charge(Model):
    """One purchase. Never removed: the spending cap is checked against all of them."""

    shot: int
    input_hash: str
    idempotency_key: str
    usd: float


class Shot(Model):
    index: int = Field(ge=1)
    start_s: float = Field(ge=0)
    end_s: float
    duration_s: float = 0
    ref_path: str | None = None
    frame_path: str | None = None
    keyframe_path: str | None = None
    keyframe_hash: str | None = None
    raw_path: str | None = None
    transcript_text: str = ""
    keyframe_prompt: str = ""
    motion_prompt: str = ""
    model: str = ""  # video model for this shot; "" means REVANA_SEEDANCE_MODEL
    scene_prompt: str = ""  # what motion control gets instead of choreography
    cuts_s: list[float] = Field(default_factory=list)  # source cuts merged into this shot, from its start
    hud_overlay_type: str = "none"
    hud_text: str = ""
    # areas copied unchanged from the source clip over the new footage: (x, y, width, height), 0 to 1
    keep_boxes: list[tuple[float, float, float, float]] = Field(default_factory=list)
    # zoomed pictures of the character inside those areas, redrawn from the new footage (inset.py)
    inset_boxes: list[tuple[float, float, float, float]] = Field(default_factory=list)
    # areas where a mark the video model copied onto dark clothing is painted out
    erase_boxes: list[tuple[float, float, float, float]] = Field(default_factory=list)
    # output frame numbers the model smeared (usually across a cut): the frame before is shown instead
    hold_frames: list[int] = Field(default_factory=list)
    marks_checked: str | None = None  # hash of the clip already searched for copied logos
    generation: Generation = Field(default_factory=Generation)
    keyframe_generation: Generation = Field(default_factory=Generation)  # paid image, IMAGE via Revana

    @model_validator(mode="after")
    def _length(self):
        if self.end_s <= self.start_s:
            raise ValueError(f"shot {self.index}: end_s must be after start_s")
        object.__setattr__(self, "duration_s", round(self.end_s - self.start_s, 3))
        if self.hud_overlay_type not in HUD_TYPES:
            object.__setattr__(self, "hud_overlay_type", "none")
        return self


class QAReport(Model):
    passed: bool
    checked_at: str
    expected_duration_s: float
    measured: dict = Field(default_factory=dict)
    failures: list[str] = Field(default_factory=list)


class StepState(Model):
    status: Literal["pending", "running", "done", "failed"] = "pending"
    fingerprint: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None


class Plan(Model):
    version: int = PLAN_VERSION
    job_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    source_url: str
    plain_text_notes: str = ""
    mock: bool = False
    source_has_audio: bool = False
    brand_ui_profile: UIProfile = Field(default_factory=UIProfile)
    brand_card: BrandCard = Field(default_factory=BrandCard)
    transcript: list[TranscriptSegment] = Field(default_factory=list)
    shots: list[Shot] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    card_base: BrandCard | None = None  # as ingest wrote it, before notes and flags
    revana_charges: list[Charge] = Field(default_factory=list)
    qa_report: QAReport | None = None
    step_status: dict[str, StepState] = Field(default_factory=lambda: {s: StepState() for s in STEPS})


def save_plan(plan: Plan, path: Path) -> None:
    """Atomic write: a crash never leaves a half-written plan.json."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(plan.model_dump_json(indent=2), "utf-8")
    os.replace(tmp, path)


def load_plan(path: Path) -> Plan:
    return Plan.model_validate_json(Path(path).read_text("utf-8"))
