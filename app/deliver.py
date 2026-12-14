"""Telegram delivery of a finished video, shared by the bot and by runs started on the PC."""
from __future__ import annotations

import asyncio
from pathlib import Path

from config import Settings
from util import ffmpeg

MAX_UPLOAD = 49 * 1024 * 1024


def fit_for_telegram(video: Path) -> Path:
    """Bots may upload 50 MB at most."""
    if video.stat().st_size <= MAX_UPLOAD:
        return video
    from step5_upscale_qa import probe

    kbps = int(MAX_UPLOAD * 8 * 0.9 / probe(video)["duration_s"] / 1000) - 192
    smaller = video.with_name("final_1080p_telegram.mp4")
    ffmpeg("-i", video, "-c:v", "libx264", "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k",
           "-bufsize", f"{kbps * 2}k", "-pix_fmt", "yuv420p", "-c:a", "copy", smaller)
    return smaller


def video_options(final: Path, caption: str | None = None) -> dict:
    return dict(filename="final_1080p.mp4", width=1080, height=1920, supports_streaming=True,
                caption=caption or f"Job {final.parent.name} passed QA.", read_timeout=600, write_timeout=600)


def send_to_owner(settings: Settings, final: Path, progress=print) -> None:
    """Sends to ALLOWED_TELEGRAM_USER_ID. A failure never fails the run: the video is already saved."""
    token, owner = settings.telegram_bot_token, settings.allowed_telegram_user_id
    if not token or owner is None:
        return

    async def send():
        from telegram import Bot

        async with Bot(token) as bot:
            with open(fit_for_telegram(final), "rb") as handle:
                await bot.send_video(owner, handle, **video_options(final))

    try:
        asyncio.run(send())
    except Exception as exc:
        reason = str(exc).replace(token, "<token>")
        progress(f"warning: the video is saved but was not sent to Telegram: {reason}")
    else:
        progress("sent to your Telegram chat")
