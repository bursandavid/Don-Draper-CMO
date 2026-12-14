"""Run a job end to end, skipping stages whose inputs have not changed.

  python run.py "<tiktok or reel url>" --notes "hero: a boxer; hook: Stop guessing"
  python run.py --job-id <id> --card-style card_c_kinetic_pop     # swap only the card

A finished video is also sent to your Telegram chat when the bot is set up in .env (--no-send skips it).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import llm
import step1_ingest
import step2_flow_keyframes
import step3_blender_hud
import step4_seedance
import step5_upscale_qa
from config import Settings, load_settings
from deliver import send_to_owner
from notes import job_id_for, parse_notes
from schema import CARD_STYLES, STEPS, Generation, Plan, load_plan, save_plan
from util import JobBusy, ffmpeg, file_hash, fingerprint, job_lock, now


class QAFailed(RuntimeError):
    pass


def _mock_keyframes(plan: Plan, job_dir: Path) -> None:
    for shot in plan.shots:
        relative = f"shots/keyframe_{shot.index:02d}.png"
        ffmpeg("-i", job_dir / shot.frame_path, "-vf", "scale=720:1280", "-frames:v", "1", job_dir / relative)
        shot.keyframe_path, shot.keyframe_hash = relative, file_hash(job_dir / relative)


def _mock_clips(plan: Plan, job_dir: Path) -> None:
    for shot in plan.shots:
        relative = f"shots/raw_{shot.index:02d}.mp4"
        ffmpeg("-i", job_dir / shot.ref_path, "-vf", "hue=s=0.35", "-an", "-c:v", "libx264",
               "-pix_fmt", "yuv420p", job_dir / relative)
        shot.raw_path = relative


def check_marks(plan: Plan, job_dir: Path, settings: Settings, progress) -> None:
    """Looks over each new clip for another brand's logo and notes where to paint it out."""
    for shot in plan.shots:
        raw = job_dir / shot.raw_path if shot.raw_path else None
        if not raw or not raw.exists() or shot.marks_checked == file_hash(raw):
            continue
        folder = job_dir / "checks"
        folder.mkdir(exist_ok=True)
        stills = [folder / f"shot_{shot.index:02d}_{n}.png" for n in range(3)]
        for n, still in enumerate(stills):
            ffmpeg("-ss", f"{(shot.end_s - shot.start_s) * (n + 0.5) / 3:.3f}", "-i", raw, "-frames:v", "1", still)
        stills = [still for still in stills if still.exists()]  # a clip shorter than the shot
        logo = plan.brand_ui_profile.logo_path
        try:
            found = llm.find_marks(stills, Path(logo) if logo and Path(logo).is_file() else None, settings)
        except llm.LLMError as exc:
            found, reason = None, str(exc)
        else:
            reason = "no AI that can look at pictures is set up"
        if found is None:
            plan.warnings.append(f"shot {shot.index}: not checked for copied logos ({reason}); look at the clothing")
            continue
        shot.erase_boxes, shot.marks_checked = found, file_hash(raw)
        progress(f"shot {shot.index}: painting out {len(found)} copied logo(s)" if found
                 else f"shot {shot.index}: no copied logos")


def _fingerprint(step: str, plan: Plan, job_dir: Path, settings: Settings) -> str:
    def files(attr):
        return [file_hash(job_dir / p) if (p := getattr(s, attr)) and (job_dir / p).exists() else None
                for s in plan.shots]

    if step == "ingest":
        return fingerprint(plan.source_url, parse_notes(plan.plain_text_notes).creative.lower())
    if step == "keyframes":
        return fingerprint([(s.index, s.keyframe_prompt) for s in plan.shots],
                           plan.brand_ui_profile.colors,
                           *[file_hash(p) for p in step2_flow_keyframes.hero_sheets(settings)],
                           *[file_hash(p) for p in [step2_flow_keyframes.logo_file(plan, step2_flow_keyframes.hero_sheets(settings))] if p])
    if step == "hud":
        return fingerprint([(s.index, s.start_s, s.end_s, s.hud_overlay_type, s.hud_text) for s in plan.shots],
                           parse_notes(plan.plain_text_notes).hook,
                           plan.brand_card.model_dump(), plan.brand_ui_profile.model_dump(), settings.fps,
                           [file_hash(Path(p)) for p in [*plan.brand_ui_profile.screenshots,
                                                         plan.brand_ui_profile.logo_path]
                            if p and Path(p).is_file()],
                           step3_blender_hud.blender_ready(settings))
    if step == "seedance":
        return fingerprint([(s.index, s.motion_prompt, s.duration_s) for s in plan.shots], files("keyframe_path"),
                           files("ref_path"))
    return fingerprint(files("raw_path"), [(s.keep_boxes, s.inset_boxes, s.erase_boxes, s.hold_frames) for s in plan.shots],
                       _fingerprint("hud", plan, job_dir, settings), settings.audio_mode,
                       settings.video_encoder, settings.realesrgan_model,
                       bool(step5_upscale_qa.upscaler(settings)))


def _outputs_exist(step: str, plan: Plan, job_dir: Path) -> bool:
    def all_shots(attr):
        return bool(plan.shots) and all(getattr(s, attr) and (job_dir / getattr(s, attr)).exists()
                                        for s in plan.shots)

    if step == "ingest":
        return (job_dir / "source.mp4").exists() and all_shots("ref_path")
    if step == "keyframes":
        return all_shots("keyframe_path")
    if step == "hud":
        return (job_dir / "overlays").is_dir()
    if step == "seedance":
        return all_shots("raw_path")
    return (job_dir / step5_upscale_qa.FINAL_NAME).exists() and bool(plan.qa_report and plan.qa_report.passed)


def run_pipeline(settings: Settings, url: str | None = None, notes: str | None = None,
                 card_style: str | None = None, job_id: str | None = None, source_file: Path | None = None,
                 mock: bool = False, until: str | None = None, redo: str | None = None,
                 card_only: bool = False, quote_only: bool = False, progress=print, on_quote=None) -> Path:
    if not job_id:
        if not (url or source_file):
            raise ValueError("Give a URL, --source-file or --job-id")
        identity = url or f"file:{file_hash(source_file)}"
        job_id = job_id_for(identity, notes or "", mock)
    job_dir = settings.jobs_dir / job_id
    if (card_only or not (url or source_file)) and not (job_dir / "plan.json").exists():
        raise ValueError(f"No job {job_id} in {settings.jobs_dir}")
    with job_lock(job_dir), llm.for_video(job_id):
        return _run_job(settings, job_id, url, notes, card_style, source_file, mock, until, redo,
                        card_only, quote_only, progress, on_quote)


def _run_job(settings, job_id, url, notes, card_style, source_file, mock, until, redo, card_only,
             quote_only, progress, on_quote) -> Path:
    job_dir = settings.jobs_dir / job_id
    plan_path = job_dir / "plan.json"

    if plan_path.exists():
        plan = load_plan(plan_path)
        if plan.mock != mock:
            raise ValueError(f"Job {job_id} was created {'with' if plan.mock else 'without'} --mock")
    else:
        if not (url or source_file):
            raise ValueError(f"No job {job_id} in {settings.jobs_dir}")
        if url:
            step1_ingest.check_url(url)
        plan = Plan(job_id=job_id, source_url=url or f"file:{Path(source_file).name}",
                    plain_text_notes=notes or "", mock=mock)
    if notes is not None and notes != plan.plain_text_notes:
        plan.plain_text_notes = notes
        if plan.card_base:  # start from a clean card so removed settings do not stick
            plan.brand_card = plan.card_base.model_copy(deep=True)
        step1_ingest.apply_card_overrides(plan, None)
    if card_style:
        plan.brand_card.style, plan.brand_card.enabled = card_style, True
    save_plan(plan, plan_path)
    progress(f"job {job_id}")

    if quote_only:  # revana images cost money, so a price check stops before them
        until = "ingest" if settings.flow_mode == "revana" else "keyframes"
    wanted = STEPS[: STEPS.index(until) + 1] if until else STEPS
    if card_only:  # restyle a finished job: the paid stages are never run
        unfinished = [s for s in ("ingest", "keyframes", "seedance")
                      if plan.step_status[s].status != "done" or not _outputs_exist(s, plan, job_dir)]
        if unfinished:
            raise ValueError(f"Job {job_id} has to finish first ({', '.join(unfinished)} not done). "
                             f"Run it again without --card-style.")
        wanted = ("hud", "upscale_qa")
    if not mock and "seedance" in wanted and plan.step_status["seedance"].status != "done":
        if not settings.revana_api_key:  # fail before spending time on keyframes
            raise step4_seedance.RevanaError("REVANA_API_KEY is not set in .env (or use --mock / --until keyframes)")

    def save():
        save_plan(plan, plan_path)

    def ingest():
        step1_ingest.ingest(plan, job_dir, settings, source_file)
        plan.card_base = plan.brand_card.model_copy(deep=True)
        step1_ingest.apply_card_overrides(plan, card_style)

    def keyframes():
        if mock:
            _mock_keyframes(plan, job_dir)
        else:
            step2_flow_keyframes.generate_keyframes(plan, job_dir, settings, save, progress)

    def hud():
        renderer = step3_blender_hud.render_overlays(plan, job_dir, settings)
        progress(f"overlays drawn with {renderer}")

    def seedance():
        if mock:
            _mock_clips(plan, job_dir)
        else:
            step4_seedance.generate_shots(plan, job_dir, settings, save, progress)

    def upscale_qa():
        if not mock:
            check_marks(plan, job_dir, settings, progress)
        final = step5_upscale_qa.compose(plan, job_dir, settings, progress)
        plan.qa_report = step5_upscale_qa.run_qa(
            final, step5_upscale_qa.expected_duration(plan, settings.fps),
            step5_upscale_qa.wants_audio(plan, settings), settings.fps)
        if not plan.qa_report.passed:
            final.replace(job_dir / "final_1080p.rejected.mp4")
            raise QAFailed("QA failed: " + "; ".join(plan.qa_report.failures))

    actions = {"ingest": ingest, "keyframes": keyframes, "hud": hud, "seedance": seedance,
               "upscale_qa": upscale_qa}
    forced = STEPS.index(redo) if redo else len(STEPS)
    for position, step in enumerate(wanted):
        state = plan.step_status[step]
        current = _fingerprint(step, plan, job_dir, settings)
        if (position < forced and state.status == "done" and state.fingerprint == current
                and _outputs_exist(step, plan, job_dir)):
            progress(f"skip {step} (unchanged)")
            continue
        if step == "keyframes" and state.status == "done" and (state.fingerprint != current or position >= forced):
            aside = job_dir / "shots" / "previous"  # paid for: a blocked new quote must not cost the old image
            for stale in (job_dir / "shots").glob("keyframe_*.png"):
                aside.mkdir(exist_ok=True)
                stale.replace(aside / f"{file_hash(stale)[:8]}_{stale.name}")
        if step == "keyframes" and redo and position >= forced:
            for shot in plan.shots:  # an explicit --redo buys new images; the cap still counts the old ones
                shot.keyframe_generation = Generation()
        if step == "seedance" and redo and position >= forced:
            for shot in plan.shots:  # an explicit --redo buys again; the cap still counts the old ones
                shot.generation = Generation()
                (job_dir / f"shots/raw_{shot.index:02d}.mp4").unlink(missing_ok=True)
        progress(f"run {step}")
        known = len(plan.warnings)
        state.status, state.started_at, state.error, state.finished_at = "running", now(), None, None
        save()
        try:
            actions[step]()
        except BaseException as exc:
            state.status, state.error, state.finished_at = "failed", str(exc)[:1000], now()
            save()
            raise
        for warning in plan.warnings[known:]:
            progress(f"warning: {warning}")
        state.status, state.finished_at = "done", now()
        state.fingerprint = _fingerprint(step, plan, job_dir, settings)
        save()
    if quote_only:
        if mock:
            raise ValueError("--quote-only asks Revana for a price, so it cannot be used with --mock")
        preview, images = plan.model_copy(deep=True), 0.0
        if settings.flow_mode == "revana":
            images = step2_flow_keyframes.revana_keyframes(preview, job_dir, settings, preview.shots,
                                                           lambda: None, progress, quote_only=True)
            for shot in preview.shots:  # the source frame stands in: the video price does not depend on it
                if shot.keyframe_path and (job_dir / shot.keyframe_path).exists():
                    continue  # keep a bought image, so what is already paid for is not priced again
                shot.keyframe_path = f"shots/quote_{shot.index:02d}.png"
                ffmpeg("-i", job_dir / shot.frame_path, "-frames:v", "1", job_dir / shot.keyframe_path)
        video = step4_seedance.generate_shots(preview, job_dir, settings, progress=progress, quote_only=True)
        progress(f"Price for this video: ${images + video:.2f} (images ${images:.2f}, video ${video:.2f}). "
                 f"Nothing was bought.")
        if on_quote:
            on_quote(images, video, step4_seedance.committed_usd(plan))
    return job_dir / step5_upscale_qa.FINAL_NAME if "upscale_qa" in wanted else plan_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Remix a TikTok/Reel into a MyBrand video")
    parser.add_argument("url", nargs="?", help="TikTok or Instagram Reel link")
    parser.add_argument("--notes", help='e.g. "hero: a boxer; hook: Stop guessing; card_c_kinetic_pop"')
    parser.add_argument("--card-style", choices=CARD_STYLES)
    parser.add_argument("--job-id", help="continue or restyle an existing job")
    parser.add_argument("--source-file", type=Path, help="use a local video instead of a link")
    parser.add_argument("--until", choices=STEPS, help="stop after this stage")
    parser.add_argument("--redo", choices=STEPS, help="re-run from this stage (seedance may cost money again)")
    parser.add_argument("--quote-only", action="store_true",
                        help="ask Revana the price of images and video, buy nothing")
    parser.add_argument("--mock", action="store_true", help="offline: stand-in keyframes and clips, no paid calls")
    parser.add_argument("--no-send", action="store_true", help="do not send the finished video to Telegram")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    card_only = bool(args.job_id and args.card_style and not (args.url or args.source_file or args.redo or args.until)
                     and args.notes is None)
    try:
        settings = load_settings()
        result = run_pipeline(settings, args.url, args.notes, args.card_style, args.job_id,
                              args.source_file, args.mock, args.until, args.redo, card_only, args.quote_only)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"DONE: {result}")
    if result.name == step5_upscale_qa.FINAL_NAME and not (args.mock or args.no_send):
        send_to_owner(settings, result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
