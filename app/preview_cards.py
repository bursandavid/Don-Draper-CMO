"""Renders each card preset to jobs/previews/<style>.mp4 (plus all three side by side).

  python preview_cards.py
"""
from __future__ import annotations

from config import load_settings
from overlay import frame_times, render_frames
from schema import CARD_STYLES
from step1_ingest import card_from
from ui_profile import inspect_ui_dir
from util import ffmpeg
from brand_card import build_card


def main() -> None:
    settings = load_settings()
    profile = inspect_ui_dir(settings.brand_ui_dir)
    out = settings.jobs_dir / "previews"
    clips = []
    for style in CARD_STYLES:
        card = card_from(settings)
        card.style = style
        overlay = build_card(card, profile)
        frames = out / "frames" / style
        render_frames(overlay, frame_times(card.duration_s, settings.fps), frames)
        clip = out / f"{style}.mp4"
        ffmpeg("-f", "lavfi", "-i", f"color=c=0x1c2230:s=1080x1920:r={settings.fps}", "-framerate", settings.fps,
               "-i", frames / "frame_%04d.png", "-filter_complex",
               "[0][1]overlay=shortest=1,scale=540:960,tpad=stop_mode=clone:stop_duration=0.8",
               "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", clip)
        clips.append(clip)
        print(clip)
    both = out / "all_three.mp4"
    inputs = [part for clip in clips for part in ("-i", clip)]
    ffmpeg(*inputs, "-filter_complex", "hstack=inputs=3", "-c:v", "libx264", "-crf", "20",
           "-pix_fmt", "yuv420p", both)
    print(both)


if __name__ == "__main__":
    main()
