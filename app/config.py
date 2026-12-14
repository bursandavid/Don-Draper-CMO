"""All environment configuration. Stages take a Settings object; none reads os.environ."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent


@dataclass
class Settings:
    jobs_dir: Path = ROOT / "jobs"
    brand_ui_dir: Path = ROOT / "assets" / "brand_ui"
    brand_heroes_dir: Path = ROOT / "assets" / "heroes"  # student.png, coach.png: the recurring cast
    # ingest
    llm_provider: str = ""
    llm_model: str = ""
    claude_bin: str = "claude"  # your signed-in Claude Code; used when no API key is set
    gemini_api_key: str = field(default="", repr=False)
    openai_api_key: str = field(default="", repr=False)
    whisper_model: str = "base"
    ytdlp_cookies_file: str = ""
    min_shot_s: float = 4.0  # Seedance bills at least 4s per shot
    max_shot_s: float = 10.0
    max_shots: int = 12
    max_source_s: float = 90.0
    # Google Flow
    flow_mode: str = "revana"  # revana (unattended) | playwright | manual
    flow_url: str = "https://labs.google/fx/tools/flow"
    flow_model_label: str = "Nano Banana 3"
    flow_profile_dir: Path = ROOT / "chrome_profile"
    flow_browser_channel: str = "chrome"
    flow_headless: bool = False
    flow_timeout_s: int = 180
    flow_retries: int = 2
    flow_upload_reference: bool = True
    # Blender
    blender_bin: str = "blender"
    blender_scene_path: Path = ROOT / "assets" / "base_scene.blend"
    # Revana
    revana_api_key: str = field(default="", repr=False)
    revana_base_url: str = "https://api.revana.si"
    revana_seedance_endpoint: str = "/v1/generations"
    revana_upload_endpoint: str = "/v1/uploads"
    revana_model: str = "wan-3.0"
    revana_image_model: str = "nano-banana-3"
    revana_image_resolution: str = "1K"
    revana_input_mode: str = "auto"
    revana_extra_input: dict = field(default_factory=dict)
    revana_max_cost_usd: float = 10.0
    revana_max_attempts: int = 3
    revana_poll_s: float = 6.0
    revana_timeout_s: int = 1800
    # output
    realesrgan_bin: str = "realesrgan-ncnn-vulkan"
    realesrgan_model: str = "realesr-animevideov3"  # ~3 min per 20s; x4plus takes ~1h
    video_encoder: str = "libx264"
    fps: int = 30
    audio_mode: str = "source"
    # card
    brand_card_style: str = "card_b_3d_device_tilt"
    brand_card_mode: str = "append"
    brand_card_duration_s: float = 3.0
    brand_card_headline: str = "Train smarter"
    brand_card_subline: str = "Your AI coach for every set and meal"
    brand_card_cta: str = "Download MyBrand"
    brand_card_ai_text: bool = False  # true lets the AI rewrite the headline and subline
    brand_store_badges: str = "App Store"  # add ", Google Play" once it is live there
    brand_card_note: str = ""
    # bot
    don_advisor_model: str = "opus"  # Claude model (your plan, not Revana) that picks video models
    don_chat_model: str = "sonnet"  # Claude model that reads your messages
    don_claude_tokens_per_video: int = 80_000  # hard cap per video; 0 = no cap
    # posting (docs/POSTING_DESIGN.md)
    buffer_api_key: str = field(default="", repr=False)
    post_caption_file: Path = ROOT / "post_caption.txt"
    post_ai_label: bool = True  # both platforms ask for AI-made videos to say so
    telegram_bot_token: str = field(default="", repr=False)
    allowed_telegram_user_id: int | None = None


def load_settings(env_file: Path | None = ROOT / ".env", environ: dict | None = None) -> Settings:
    values: dict[str, str] = {}
    if env_file and Path(env_file).exists():
        values.update({k: v for k, v in dotenv_values(env_file, encoding="utf-8-sig").items() if v is not None})
    values.update(os.environ if environ is None else environ)
    settings = Settings()
    for name, current in vars(settings).items():
        raw = values.get(name.upper(), "")
        if name == "revana_model":
            raw = values.get("REVANA_SEEDANCE_MODEL", raw)
        if raw == "":
            continue
        if isinstance(current, bool):
            value = raw.strip().lower() in ("1", "true", "yes", "on")
        elif name == "allowed_telegram_user_id":
            value = int(raw)
        elif isinstance(current, (int, float)):
            value = type(current)(raw)
        elif isinstance(current, dict):
            value = json.loads(raw)
        elif isinstance(current, Path):
            path = Path(raw).expanduser()
            value = path if path.is_absolute() else ROOT / path
        else:
            value = raw
        if name == "whisper_model" and value.lower() in ("off", "none"):
            value = ""
        setattr(settings, name, value)
    return settings
