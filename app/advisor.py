"""Don's model advice: the best quality for a low-to-middle price, shot by shot.

The prices are free Revana quotes. Claude (on your plan, not Revana) looks at
frames of each reference shot and picks; the hard rules below overrule a pick
that the footage cannot support.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import httpx

import llm
import step4_seedance
from config import ROOT, Settings
from schema import Plan, Shot
from util import CommandError, ffmpeg, file_hash, fingerprint, now

MOTION = "kling-2.6-motion-control"
CANDIDATES = {
    MOTION: "Copies the reference movement onto the still. Liked for its look. Only for one continuous shot, "
            "one person, whole body visible, camera holding still. Weak on close-ups.",
    "wan-3.0": "New shot guided by the reference clip. Liked for quality and movement. Copes with cuts, camera "
               "moves and several people. Less exact than motion control.",
    "seedance-2.5-flash": "New shot guided by the reference clip. Not yet judged by the user.",
}


@dataclass
class Pick:
    shot: int
    model: str
    reason: str
    usd: float
    default_usd: float
    scene_prompt: str = ""


def allowed_models(facts: dict, cuts: list[float]) -> list[str]:
    """Motion control is offered only when what was seen supports it; anything unknown rules it out."""
    follows = (not cuts and facts.get("people") == 1 and facts.get("camera") == "static"
               and facts.get("full_body") is True and facts.get("close_up") is False)
    return [m for m in CANDIDATES if m != MOTION or follows]


def pending_shots(plan: Plan, job_dir: Path) -> list[Shot]:
    """Shots whose clip still has to be bought."""
    pending = []
    for shot in plan.shots:
        if not shot.keyframe_path or not (job_dir / shot.keyframe_path).exists():
            continue
        bought = (shot.generation.status == "succeeded"
                  and (job_dir / f"shots/raw_{shot.index:02d}.mp4").exists()
                  and shot.generation.input_hash == step4_seedance._input_hash(shot, job_dir))
        if not bought:
            pending.append(shot)
    return pending


def price(plan: Plan, job_dir: Path, settings: Settings, shots: list[Shot],
          transport: httpx.BaseTransport | None = None) -> dict[int, dict[str, float]]:
    """Free quotes: {shot: {model: dollars}}. A model that refuses a shot is left out."""
    if not shots:
        return {}
    client = step4_seedance.Client(settings, transport)
    models = list(dict.fromkeys([*CANDIDATES, settings.revana_model]))
    table: dict[int, dict[str, float]] = {}
    for shot in shots:
        image_url = client.upload(job_dir / shot.keyframe_path, "image/png")
        reference = step4_seedance.prepare_reference(
            job_dir / shot.ref_path, job_dir / f"shots/ref_{shot.index:02d}_padded.mp4", shot.duration_s)
        video_url = client.upload(Path(reference), "video/mp4")
        for model in models:
            one = step4_seedance.for_shot(client, shot.model_copy(update={"model": model}))
            try:
                table.setdefault(shot.index, {})[model] = step4_seedance._pick_shape(
                    one, shot, image_url, video_url)[2]
            except step4_seedance.RevanaError:
                continue
    return table


def _taste_file(settings: Settings) -> Path:
    return settings.jobs_dir / "don_taste.md"


def remember(settings: Settings, note: str) -> None:
    path = _taste_file(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"- {now()[:10]} {' '.join(note.split())[:300]}\n")


def taste(settings: Settings) -> str:
    path = _taste_file(settings)
    return path.read_text("utf-8")[-4000:] if path.exists() else "nothing yet"


def brief() -> str:
    path = ROOT / "docs" / "DON_BRIEF.md"
    return path.read_text("utf-8") if path.exists() else ""


def _frames(shot: Shot, job_dir: Path) -> list[Path]:
    """Start, middle and end of the reference side by side in one picture: camera movement shows,
    at about half the tokens of three pictures."""
    folder = job_dir / "advice"
    folder.mkdir(exist_ok=True)
    strip = folder / f"shot_{shot.index:02d}.jpg"
    try:
        step = max(shot.duration_s * 0.43, 0.04)
        ffmpeg("-ss", f"{shot.duration_s * 0.05:.3f}", "-i", job_dir / shot.ref_path,
               "-vf", f"fps=1/{step:.3f},scale=360:-2,tile=3x1", "-frames:v", "1", strip)
    except CommandError:
        pass
    if strip.exists():
        return [strip]
    return [job_dir / shot.frame_path] if shot.frame_path else []


def _ask(prompt: str, frames: list[Path], model: str, settings: Settings) -> str:
    return llm._ask_claude(prompt, frames, model, settings, 768, effort="medium")


def _remembered(job_dir: Path, key: str, answer: str | None = None) -> str | None:
    """One answer per question: asking again with the same footage, prices and taste costs nothing."""
    path = job_dir / "advice" / "cache.json"
    cache = json.loads(path.read_text("utf-8")) if path.exists() else {}
    if answer is not None:
        cache[key] = answer
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(cache), "utf-8")
    return cache.get(key)


def recommend(plan: Plan, job_dir: Path, settings: Settings, prices: dict[int, dict[str, float]],
              ask=None) -> list[Pick]:
    shots = [s for s in plan.shots if s.index in prices]
    frames, listing = [], []
    for shot in shots:
        mine = _frames(shot, job_dir)
        frames += mine
        listing.append({"index": shot.index, "seconds": shot.duration_s, "cuts_inside_at": shot.cuts_s,
                        "attached_images": len(mine), "movement": shot.motion_prompt[:300],
                        "prices_usd": prices[shot.index]})
    default = settings.revana_model
    prompt = f"""You choose the video model for each shot of a remake.

What the user is after:
{brief()}
What the user has said about past results:
{taste(settings)}

Models: {json.dumps(CANDIDATES)}
Shots, with real quotes in dollars. The attached images are in shot order:
{json.dumps(listing)}

Each image is one shot: its start, middle and end side by side.
Look at them and pick, per shot, the model that gives the most quality for a low-to-middle price.
Pay more only when the cheaper model would likely fail on this shot, and say what would fail.
Answer with JSON only:
{{"shots":[{{"index":1,"people":1,"camera":"static or moving","full_body":true,"close_up":false,
"model":"","reason":"one short plain sentence","scene_prompt":"background, lighting and look only, no movement"}}]}}"""
    try:
        key = fingerprint(prompt, [file_hash(f) for f in frames], settings.don_advisor_model)
        text = _remembered(job_dir, key)
        if text is None:
            text = (ask or _ask)(prompt, frames, settings.don_advisor_model, settings)
            llm.parse_llm_json(text)  # only a readable answer is worth keeping
            _remembered(job_dir, key, text)
        answers = llm.parse_llm_json(text)
        answers = {a.get("index"): a for a in answers.get("shots", []) if isinstance(a, dict)}
    except Exception:  # advice is optional: the default model always works
        answers = {}
    picks = []
    for shot in shots:
        table, found = prices[shot.index], answers.get(shot.index, {})
        fallback = default if default in table else min(table, key=table.get)
        allowed = [m for m in allowed_models(found, shot.cuts_s) if m in table]
        model, reason = found.get("model"), str(found.get("reason") or "")[:200]
        if model not in allowed:
            model = fallback
            reason = "staying on the default: I could not justify a change from what I saw"
        picks.append(Pick(shot.index, model, reason, table[model], table.get(default, table[model]),
                          str(found.get("scene_prompt") or "")[:600] if model == MOTION else ""))
    return picks
