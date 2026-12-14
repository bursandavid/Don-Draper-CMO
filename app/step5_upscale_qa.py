"""Stage 5: upscale to 1080x1920, composite overlays and audio, then the QA gate."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import inset
from config import ROOT, Settings
from schema import Plan, QAReport, Shot
from util import CommandError, ffmpeg, now, run_cmd

WIDTH, HEIGHT = 1080, 1920
FINAL_NAME = "final_1080p.mp4"
FIT = f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase:flags=lanczos,crop={WIDTH}:{HEIGHT},setsar=1"


def frame_count(shot: Shot, fps: int) -> int:
    """Cumulative rounding, so segment lengths never drift from the source timeline."""
    return max(1, round(shot.end_s * fps) - round(shot.start_s * fps))


def card_seconds(plan: Plan) -> float:
    card = plan.brand_card
    return card.duration_s if card.enabled and card.mode == "append" else 0.0


def expected_duration(plan: Plan, fps: int) -> float:
    frames = sum(frame_count(s, fps) for s in plan.shots) + round(card_seconds(plan) * fps)
    return frames / fps


# keeps source peaks under full scale without raising the rest (playbook section 8)
AUDIO_FILTER = "alimiter=limit=0.84:level=false"


def wants_audio(plan: Plan, settings: Settings) -> bool:
    return settings.audio_mode == "source" and plan.source_has_audio


def _encode(settings: Settings) -> list[str]:
    quality = ["-cq", "19"] if "nvenc" in settings.video_encoder else ["-crf", "18"]
    return ["-c:v", settings.video_encoder, *quality, "-pix_fmt", "yuv420p", "-r", str(settings.fps)]


def upscaler(settings: Settings) -> str | None:
    wanted = settings.realesrgan_bin
    found = shutil.which(wanted)
    if found:
        return found
    candidates = [Path(wanted), ROOT / wanted]
    if wanted == "realesrgan-ncnn-vulkan":  # not on PATH: use the copy in tools/
        candidates.append(ROOT / "tools" / "realesrgan" / "realesrgan-ncnn-vulkan.exe")
    return next((str(c) for c in candidates if c.is_file()), None)


def model_scale(model: str) -> str:
    return "2" if "animevideo" in model else "4"


def upscale(raw: Path, target: Path, frames: int, work: Path, settings: Settings, warnings: list[str]) -> None:
    """Exactly `frames` frames of the raw clip at 1080x1920."""
    fps = settings.fps
    hold = f"fps={fps},tpad=stop_mode=clone:stop_duration=30"
    size = probe(raw)
    big_enough = size["width"] >= WIDTH and size["height"] >= HEIGHT
    binary = None if big_enough else upscaler(settings)
    if binary:
        source, output = work / "in", work / "out"
        for folder in (source, output):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
        try:
            ffmpeg("-i", raw, "-vf", hold, "-frames:v", frames, source / "%05d.png")
            models = Path(binary).resolve().parent / "models"
            run_cmd([binary, "-i", source, "-o", output, "-n", settings.realesrgan_model, "-s", model_scale(settings.realesrgan_model), "-f", "png",
                     *(["-m", models] if models.is_dir() else [])], timeout=3600)
            ffmpeg("-framerate", fps, "-i", output / "%05d.png", "-vf", FIT, "-frames:v", frames,
                   *_encode(settings), target)
            return
        except CommandError as exc:
            warnings.append(f"Real-ESRGAN failed, used FFmpeg scaling: {exc}")
        finally:
            shutil.rmtree(source, ignore_errors=True)
            shutil.rmtree(output, ignore_errors=True)
    elif not big_enough:
        note = "realesrgan-ncnn-vulkan not found (REALESRGAN_BIN): used FFmpeg lanczos + sharpen"
        if note not in warnings:
            warnings.append(note)
    sharpen = "" if big_enough else ",unsharp=5:5:0.7:5:5:0.0"
    ffmpeg("-i", raw, "-vf", f"{hold},{FIT}{sharpen}", "-frames:v", frames, "-an",
           *_encode(settings), target)


def keep_from_source(base: Path, source: Path, boxes: list, frames: int, target: Path, work: Path,
                     settings: Settings) -> None:
    """Pastes the boxed areas of the source clip (same framing as the new footage) over it, soft-edged."""
    mask = Image.new("L", (WIDTH, HEIGHT), 0)
    draw = ImageDraw.Draw(mask)
    for x, y, w, h in boxes:
        draw.rounded_rectangle((x * WIDTH, y * HEIGHT, (x + w) * WIDTH, (y + h) * HEIGHT), radius=28, fill=255)
    mask.filter(ImageFilter.GaussianBlur(4)).save(work / "keep.png")
    ffmpeg("-i", base, "-i", source, "-loop", "1", "-framerate", settings.fps, "-i", work / "keep.png",
           "-filter_complex", f"[1:v]fps={settings.fps},{FIT},format=rgba[s];[2:v]format=gray[m];"
           "[s][m]alphamerge[k];[0:v][k]overlay=0:0:format=auto[v]",
           "-map", "[v]", "-frames:v", frames, "-an", *_encode(settings), target)


def erase_marks(frame: np.ndarray, box: tuple) -> np.ndarray:
    """Paints out a mark the video model copied onto dark clothing: whatever inside `box` (pixels) is not
    dark but is completely surrounded by dark. Skin or background next to the cloth is never enclosed."""
    x, y, w, h = box
    part = frame[y:y + h, x:x + w]
    dark = (part.max(axis=2) < 70).astype(np.uint8)
    outside = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    cloth = np.zeros_like(dark)
    cv2.drawContours(cloth, outside, -1, 1, cv2.FILLED)
    mark = cv2.dilate(cloth & (1 - dark), np.ones((7, 7), np.uint8))
    out = frame.copy()
    out[y:y + h, x:x + w] = cv2.inpaint(part, mark, 5, cv2.INPAINT_TELEA)
    return out


def smeared_frames(source: list, made: list) -> list[int]:
    """Frames the video model blurred across a hard cut in the source: softer than their neighbours and
    within 3 frames of a jump. Frames are grayscale arrays of one size, the two clips in step."""
    change = [float(np.abs(a.astype(int) - b).mean()) for a, b in zip(source, source[1:])]
    if not change:
        return []
    cut = max(4.0, 4 * float(np.median(change)))
    jumps = [i + 1 for i, value in enumerate(change) if value > cut]
    height, width = made[0].shape  # the athlete, not the label and inset above, which fade on their own
    body = (slice(int(height * 0.375), int(height * 0.875)), slice(int(width * 0.11), int(width * 0.89)))
    sharp = [float(cv2.Laplacian(frame[body], cv2.CV_64F).var()) for frame in made]
    return [i for i in range(1, len(made))
            if any(abs(i - j) <= 3 for j in jumps) and sharp[i] < 0.85 * np.median(sharp[max(0, i - 5):i + 6])]


def _gray_frames(clip: Path, frames: int) -> list:
    capture, found = cv2.VideoCapture(str(clip)), []
    while len(found) < frames:
        ok, frame = capture.read()
        if not ok:
            break
        found.append(cv2.cvtColor(cv2.resize(frame, (270, 480), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY))
    capture.release()
    return found


def clean_clip(clip: Path, boxes: list, held: list[int], frames: int, target: Path, work: Path,
               settings: Settings) -> None:
    """Repairs what the video model got wrong: applies erase_marks to every frame (boxes are fractions of
    the frame) and shows the frame before in place of each smeared one in `held`."""
    folder = work / "erase"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    ffmpeg("-i", clip, "-vf", FIT, "-frames:v", frames, "-start_number", 0, folder / "%05d.png")
    for number, path in enumerate(sorted(folder.glob("*.png"))):
        if number in held and number:
            shutil.copyfile(folder / f"{number - 1:05d}.png", path)
            continue
        frame = cv2.imread(str(path))
        height, width = frame.shape[:2]
        for x, y, w, h in boxes:
            frame = erase_marks(frame, (round(x * width), round(y * height), round(w * width), round(h * height)))
        cv2.imwrite(str(path), frame)
    ffmpeg("-framerate", settings.fps, "-i", folder / "%05d.png", *_encode(settings), target)


def redraw_insets(base: Path, source: Path, boxes: list, frames: int, target: Path, work: Path,
                  settings: Settings) -> None:
    """Replaces each zoomed picture copied from the source with the same zoom of the new footage."""
    folders = {name: work / name for name in ("inset_src", "inset_base")}
    for name, clip in (("inset_src", source), ("inset_base", base)):
        folders[name].mkdir(exist_ok=True)
        ffmpeg("-i", clip, "-vf", f"fps={settings.fps},{FIT}", "-frames:v", frames, folders[name] / "%05d.png")
    names = sorted(p.name for p in folders["inset_base"].iterdir())
    bases = [cv2.imread(str(folders["inset_base"] / n)) for n in names]
    sources = [cv2.imread(str(folders["inset_src"] / n)) for n in names]
    for x, y, w, h in boxes:
        window = (round(x * WIDTH), round(y * HEIGHT), round(w * WIDTH), round(h * HEIGHT))
        bases = inset.redraw(sources, bases, window)
    for name, image in zip(names, bases):
        cv2.imwrite(str(folders["inset_base"] / name), image)
    ffmpeg("-framerate", settings.fps, "-i", folders["inset_base"] / "%05d.png", "-frames:v", frames,
           *_encode(settings), target)
    for folder in folders.values():
        shutil.rmtree(folder, ignore_errors=True)


def _with_overlay(base: list, overlay_dir: Path, frames: int, target: Path, settings: Settings) -> None:
    ffmpeg(*base, "-framerate", settings.fps, "-i", overlay_dir / "frame_%04d.png",
           "-filter_complex", "[0:v][1:v]overlay=0:0:eof_action=pass:format=auto[v]",
           "-map", "[v]", "-frames:v", frames, "-an", *_encode(settings), target)


def compose(plan: Plan, job_dir: Path, settings: Settings, progress=lambda message: None) -> Path:
    fps, work = settings.fps, job_dir / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    segments: list[Path] = []
    for shot in plan.shots:
        if not shot.raw_path or not (job_dir / shot.raw_path).exists():
            raise RuntimeError(f"shot {shot.index}: generated clip is missing")
        progress(f"upscaling shot {shot.index}/{len(plan.shots)}")
        frames = frame_count(shot, fps)
        big = work / f"up_{shot.index:02d}.mp4"
        upscale(job_dir / shot.raw_path, big, frames, work, settings, plan.warnings)
        held = set(shot.hold_frames)
        if shot.ref_path and (job_dir / shot.ref_path).exists():
            held |= set(smeared_frames(_gray_frames(job_dir / shot.ref_path, frames), _gray_frames(big, frames)))
        if held:
            progress(f"shot {shot.index}: replaced smeared frame(s) {sorted(held)}")
        if shot.erase_boxes or held:  # before the insets, which zoom into this footage
            clean = work / f"clean_{shot.index:02d}.mp4"
            clean_clip(big, shot.erase_boxes, sorted(held), frames, clean, work, settings)
            big = clean
        if shot.keep_boxes and shot.ref_path:
            kept = work / f"keep_{shot.index:02d}.mp4"
            keep_from_source(big, job_dir / shot.ref_path, shot.keep_boxes, frames, kept, work, settings)
            big = kept
        if shot.inset_boxes and shot.ref_path:
            zoomed = work / f"inset_{shot.index:02d}.mp4"
            redraw_insets(big, job_dir / shot.ref_path, shot.inset_boxes, frames, zoomed, work, settings)
            big = zoomed
        overlay_dir = job_dir / "overlays" / f"shot_{shot.index:02d}"
        if overlay_dir.is_dir():
            merged = work / f"seg_{shot.index:02d}.mp4"
            _with_overlay(["-i", big], overlay_dir, frames, merged, settings)
            big = merged
        segments.append(big)

    card = plan.brand_card
    card_dir = job_dir / "overlays" / "brand_card"
    if card.enabled and not (card_dir / "frame_0000.png").exists():
        raise RuntimeError("the MyBrand card frames are missing")
    if card.enabled and card.mode == "append":
        frames = round(card.duration_s * fps)
        last = work / "last.png"
        ffmpeg("-sseof", "-0.2", "-i", segments[-1], "-update", "1", "-vf", "gblur=sigma=30", last)
        outro = work / "card.mp4"
        _with_overlay(["-loop", "1", "-framerate", fps, "-i", last], card_dir, frames, outro, settings)
        segments.append(outro)

    listing = work / "concat.txt"
    listing.write_text("".join(f"file '{s.name}'\n" for s in segments), "utf-8")
    video = work / "video.mp4"
    ffmpeg("-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", video)
    total = expected_duration(plan, fps)

    if card.enabled and card.mode == "overlay":
        start = max(0.0, total - card.duration_s)
        shown = work / "video_card.mp4"
        ffmpeg("-i", video, "-framerate", fps, "-i", card_dir / "frame_%04d.png", "-filter_complex",
               f"[1:v]setpts=PTS+{start:.3f}/TB[c];[0:v][c]overlay=0:0:eof_action=pass:format=auto[v]",
               "-map", "[v]", "-frames:v", round(total * fps), *_encode(settings), shown)
        video = shown

    final = job_dir / FINAL_NAME
    final.unlink(missing_ok=True)
    if wants_audio(plan, settings):
        fade = max(0.0, total - 0.4)
        ffmpeg("-i", video, "-i", job_dir / "source.mp4", "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
               "-af", f"apad,{AUDIO_FILTER},afade=t=out:st={fade:.3f}:d=0.4", "-c:a", "aac", "-b:a", "192k",
               "-t", f"{total:.3f}", "-movflags", "+faststart", final)
    else:
        ffmpeg("-i", video, "-c", "copy", "-an", "-movflags", "+faststart", final)
    return final


def probe(path: Path) -> dict:
    data = json.loads(run_cmd(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-show_format",
                               "-of", "json", path]))
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), {})
    num, _, den = video.get("avg_frame_rate", "0/1").partition("/")
    return {
        "width": video.get("width", 0), "height": video.get("height", 0),
        "codec": video.get("codec_name", ""), "pix_fmt": video.get("pix_fmt", ""),
        "fps": round(float(num) / float(den or 1), 3) if float(den or 1) else 0.0,
        "duration_s": float(data["format"].get("duration", 0)),
        "frames": int(video.get("nb_read_frames", 0)),
        "has_audio": any(s["codec_type"] == "audio" for s in data["streams"]),
    }


def _decode_check(path: Path) -> tuple[str, float]:
    """Full decode: returns decoder errors and the seconds of black picture."""
    errors = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"],
                            capture_output=True, text=True, errors="replace", timeout=900)
    black = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-an", "-vf",
                            "blackdetect=d=0.1:pix_th=0.05", "-f", "null", "-"],
                           capture_output=True, text=True, errors="replace", timeout=900)
    seconds = sum(float(v) for v in re.findall(r"black_duration:([\d.]+)", black.stderr))
    problem = errors.stderr.strip() or ("decode failed" if errors.returncode else "")
    return problem[:500], seconds


def evaluate_qa(info: dict, expected_s: float, expect_audio: bool, fps: int = 30) -> QAReport:
    failures = []
    if (info.get("width"), info.get("height")) != (WIDTH, HEIGHT):
        failures.append(f"size is {info.get('width')}x{info.get('height')}, expected 1080x1920")
    if info.get("codec") != "h264":
        failures.append(f"video codec is {info.get('codec')}, expected h264")
    if info.get("pix_fmt") != "yuv420p":
        failures.append(f"pixel format is {info.get('pix_fmt')}, expected yuv420p")
    if abs(info.get("fps", 0) - fps) > 0.5:
        failures.append(f"frame rate is {info.get('fps')}, expected {fps}")
    if abs(info.get("duration_s", 0) - expected_s) > 0.25:
        failures.append(f"duration is {info.get('duration_s', 0):.2f}s, expected {expected_s:.2f}s")
    if abs(info.get("frames", 0) - round(expected_s * fps)) > 2:
        failures.append(f"has {info.get('frames')} frames, expected {round(expected_s * fps)}")
    if expect_audio and not info.get("has_audio"):
        failures.append("audio track is missing")
    if info.get("decode_errors"):
        failures.append(f"decode errors: {info['decode_errors']}")
    if info.get("black_ratio", 0) > 0.5:
        failures.append(f"{info['black_ratio']:.0%} of the video is black")
    return QAReport(passed=not failures, checked_at=now(), expected_duration_s=round(expected_s, 3),
                    measured=info, failures=failures)


def run_qa(path: Path, expected_s: float, expect_audio: bool, fps: int = 30) -> QAReport:
    try:
        info = probe(path)
        errors, black = _decode_check(path)
        info.update(decode_errors=errors, black_ratio=round(black / max(info["duration_s"], 0.01), 3))
    except (CommandError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        return QAReport(passed=False, checked_at=now(), expected_duration_s=expected_s,
                        failures=[f"file could not be checked: {exc}"])
    return evaluate_qa(info, expected_s, expect_audio, fps)
