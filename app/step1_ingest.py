"""Stage 1: download, split into shots, transcribe, read the UI profile, write prompts."""
from __future__ import annotations

import math
import shutil
from pathlib import Path
from urllib.parse import urlparse

from config import Settings
from llm import analyze, apply_analysis
from notes import parse_notes
from schema import CardPlaceholders, Plan, Shot, TranscriptSegment, BrandCard
from ui_profile import inspect_ui_dir
from util import CommandError, ffmpeg, run_cmd

ALLOWED_HOSTS = ("tiktok.com", "instagram.com")


def check_url(url: str) -> str:
    """Only TikTok/Instagram over http(s): the URL can come from a chat message."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not any(
            host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
        raise ValueError(f"Not a TikTok or Instagram Reel link: {url!r}")
    return url.strip()


def download(url: str, target: Path, settings: Settings) -> None:
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    options = {
        "outtmpl": str(target.with_suffix(".%(ext)s")),
        "format": "bv*+ba/b",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "allowed_extractors": ["^TikTok$", "^vm\\.tiktok$", "^Instagram$"],
        "quiet": True,
        "no_warnings": True,
        "max_filesize": 300 * 1024 * 1024,
    }
    if settings.ytdlp_cookies_file:
        options["cookiefile"] = settings.ytdlp_cookies_file
    try:
        with YoutubeDL(options) as ydl:
            ydl.download([check_url(url)])
    except DownloadError as exc:
        raise RuntimeError(f"Download failed: {exc}. Instagram often needs YTDLP_COOKIES_FILE.") from exc
    if not target.exists():
        found = [p for p in target.parent.glob("source.*") if p.suffix != ".part"]
        if not found:
            raise RuntimeError("yt-dlp finished without producing a video file")
        ffmpeg("-i", found[0], "-c:v", "libx264", "-c:a", "aac", target)


def video_info(path: Path) -> tuple[float, bool]:
    out = run_cmd(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path])
    audio = run_cmd(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                     "-of", "csv=p=0", path])
    try:
        return float(out.strip()), bool(audio.strip())
    except ValueError as exc:
        raise CommandError(f"cannot read the length of {path.name}") from exc


def detect_shots(path: Path, duration: float) -> list[tuple[float, float]]:
    from scenedetect import ContentDetector, detect

    scenes = detect(str(path), ContentDetector(), show_progress=False)
    cuts = [start.seconds for start, _ in scenes][1:]
    edges = [0.0, *[c for c in cuts if 0 < c < duration], duration]
    return list(zip(edges, edges[1:]))


def normalize_shots(shots: list[tuple[float, float]], min_s: float, max_s: float) -> list[tuple[float, float]]:
    """Merges cuts shorter than min_s (Seedance bills at least 4s) and splits ones longer than max_s."""
    merged: list[list[float]] = []
    for start, end in shots:
        if merged and (end - start < min_s or merged[-1][1] - merged[-1][0] < min_s):
            merged[-1][1] = end  # a short cut joins the shot before it; a short opener takes the next
        else:
            merged.append([start, end])
    out: list[tuple[float, float]] = []
    for start, end in merged:
        pieces = max(1, math.ceil((end - start) / max_s - 1e-9))
        step = (end - start) / pieces
        out += [(start + i * step, end if i == pieces - 1 else start + (i + 1) * step) for i in range(pieces)]
    return out


def cuts_within(start: float, end: float, spans: list[tuple[float, float]]) -> list[float]:
    """Detected cuts that ended up inside one shot, in seconds from its start."""
    return [round(cut - start, 2) for cut, _ in spans if start + 0.05 < cut < end - 0.05]


def source_warnings(plan: Plan, settings: Settings) -> list[str]:
    if plan.source_has_audio and plan.transcript and settings.audio_mode == "source":
        return ["The source seems to have speech, and the final keeps its sound: the creator's voice and "
                "any brand they say. Check it, or set AUDIO_MODE=none."]
    return []


def cut_shot(source: Path, start: float, end: float, clip: Path, frame: Path, fps: int) -> None:
    ffmpeg("-ss", f"{start:.3f}", "-i", source, "-t", f"{end - start:.3f}", "-an",
           "-vf", f"scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,fps={fps},setsar=1",
           "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", clip)
    ffmpeg("-ss", f"{(end - start) / 2:.3f}", "-i", clip, "-frames:v", "1", "-q:v", "3", frame)


def transcribe(path: Path, model_name: str) -> list[TranscriptSegment]:
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(path), vad_filter=True)
    return [TranscriptSegment(start_s=s.start, end_s=s.end, text=s.text.strip()) for s in segments]


def card_from(settings: Settings) -> BrandCard:
    return BrandCard(style=settings.brand_card_style, mode=settings.brand_card_mode,
                      duration_s=settings.brand_card_duration_s, headline=settings.brand_card_headline,
                      subline=settings.brand_card_subline, cta=settings.brand_card_cta,
                      note=settings.brand_card_note)


def card_placeholders(settings: Settings, logo: str | None, screenshot: str | None) -> CardPlaceholders:
    badges = [b.strip() for b in settings.brand_store_badges.split(",") if b.strip()]
    return CardPlaceholders(logo_path=logo, screenshot_path=screenshot, store_badges=badges)


def apply_card_overrides(plan: Plan, card_style: str | None) -> None:
    """Precedence: --card-style, then the notes, then what ingest wrote."""
    overrides = dict(parse_notes(plan.plain_text_notes).card)
    if card_style:
        overrides["style"] = card_style
        overrides["enabled"] = True
    for key, value in overrides.items():
        setattr(plan.brand_card, key, value)


def ingest(plan: Plan, job_dir: Path, settings: Settings, source_file: Path | None = None) -> None:
    source = job_dir / "source.mp4"
    if source_file:
        if Path(source_file).resolve() != source.resolve():
            shutil.copyfile(source_file, source)
    elif not source.exists():
        download(plan.source_url, source, settings)

    duration, has_audio = video_info(source)
    if duration > settings.max_source_s:
        raise RuntimeError(f"Video is {duration:.0f}s; the limit is MAX_SOURCE_S={settings.max_source_s:.0f}")
    plan.source_has_audio = has_audio

    detected = detect_shots(source, duration)
    spans = normalize_shots(detected, settings.min_shot_s, settings.max_shot_s)
    if len(spans) > settings.max_shots:
        spans = normalize_shots(spans, duration / settings.max_shots, settings.max_shot_s)
    shots_dir = job_dir / "shots"
    if shots_dir.exists():
        shutil.rmtree(shots_dir)  # new cut list: old keyframes and clips no longer match
    shots_dir.mkdir(parents=True)

    plan.transcript = []
    if has_audio and settings.whisper_model:
        try:
            plan.transcript = transcribe(source, settings.whisper_model)
        except Exception as exc:  # speech is optional context, never a reason to stop
            plan.warnings.append(f"Transcription skipped: {exc}")

    shots = []
    for index, (start, end) in enumerate(spans, 1):
        clip, frame = f"shots/ref_{index:02d}.mp4", f"shots/ref_{index:02d}.jpg"
        cut_shot(source, start, end, job_dir / clip, job_dir / frame, settings.fps)
        speech = " ".join(t.text for t in plan.transcript if start <= (t.start_s + t.end_s) / 2 < end)
        shots.append(Shot(index=index, start_s=round(start, 3), end_s=round(end, 3),
                          ref_path=clip, frame_path=frame, transcript_text=speech, cuts_s=cuts_within(start, end, detected)))
    plan.shots = shots

    plan.brand_ui_profile = inspect_ui_dir(settings.brand_ui_dir)
    plan.warnings += plan.brand_ui_profile.warnings
    plan.warnings += source_warnings(plan, settings)
    plan.brand_card = card_from(settings)
    plan.brand_card.placeholders = card_placeholders(
        settings, plan.brand_ui_profile.logo_path, next(iter(plan.brand_ui_profile.screenshots), None))

    frames = [job_dir / s.frame_path for s in plan.shots]
    data = {} if plan.mock else analyze(plan, frames, settings)
    if not settings.brand_card_ai_text:
        data = {**data, "brand_card": {}}  # keep the approved wording
    apply_analysis(plan, data or {"shots": [], "brand_card": {}})
