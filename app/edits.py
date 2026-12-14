"""Changes to one shot of an existing job: redo its still or its clip without buying the others again."""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

import httpx

import advisor
import llm
import step2_flow_keyframes
import step4_seedance
from advisor import Pick
from config import Settings
from schema import Generation, Plan, Shot, load_plan, save_plan
from util import file_hash, job_lock


def plan_of(settings: Settings, job_id: str) -> tuple[Plan, Path]:
    job_dir = settings.jobs_dir / job_id
    if not (job_dir / "plan.json").exists():
        raise ValueError(f"No job {job_id}")
    return load_plan(job_dir / "plan.json"), job_dir


def _shot(plan: Plan, index: int) -> Shot:
    for shot in plan.shots:
        if shot.index == index:
            return shot
    raise ValueError(f"There is no shot {index}: this video has {len(plan.shots)}")


def _with_change(prompt: str, change: str) -> str:
    return f"{prompt}\nChange: {change.strip()}" if change.strip() else prompt


def _reopen(plan: Plan, *steps: str) -> None:
    """"pending" makes the run do the step again, and only for what is now missing. A stale "done" would
    make it treat every still as outdated and buy them all."""
    for step in steps:
        plan.step_status[step].status = "pending"


def redo_still(settings: Settings, job_id: str, index: int, change: str) -> None:
    plan, job_dir = plan_of(settings, job_id)
    with job_lock(job_dir):
        shot = _shot(plan, index)
        old = job_dir / f"shots/keyframe_{index:02d}.png"
        if old.exists():  # paid for: kept, not deleted
            aside = job_dir / "shots" / "previous"
            aside.mkdir(exist_ok=True)
            old.replace(aside / f"{file_hash(old)[:8]}_{old.name}")
        clip = job_dir / f"shots/raw_{index:02d}.mp4"
        if clip.exists():  # the run drops it once the new still arrives: keep a copy of what was paid for
            aside = job_dir / "shots" / "previous"
            aside.mkdir(exist_ok=True)
            shutil.copyfile(clip, aside / f"{file_hash(clip)[:8]}_{clip.name}")
        shot.keyframe_prompt = _with_change(shot.keyframe_prompt, change)
        shot.keyframe_generation = Generation()
        shot.keyframe_path = shot.keyframe_hash = None
        _reopen(plan, "keyframes", "seedance", "upscale_qa")
        save_plan(plan, job_dir / "plan.json")


def redo_clip(settings: Settings, job_id: str, index: int, change: str, model: str = "") -> None:
    plan, job_dir = plan_of(settings, job_id)
    with job_lock(job_dir):
        shot = _shot(plan, index)
        old = job_dir / f"shots/raw_{index:02d}.mp4"
        if old.exists():
            aside = job_dir / "shots" / "previous"
            aside.mkdir(exist_ok=True)
            old.replace(aside / f"{file_hash(old)[:8]}_{old.name}")
        shot.motion_prompt = _with_change(shot.motion_prompt, change)
        if shot.scene_prompt:
            shot.scene_prompt = _with_change(shot.scene_prompt, change)
        if model:
            shot.model = model
        shot.generation = Generation()
        shot.raw_path = None
        _reopen(plan, "seedance", "upscale_qa")
        save_plan(plan, job_dir / "plan.json")


def quote_still(settings: Settings, job_id: str, index: int, change: str,
                transport: httpx.BaseTransport | None = None) -> float:
    """What a new still of one shot would cost. Changes nothing, buys nothing."""
    plan, job_dir = plan_of(settings, job_id)
    if settings.flow_mode != "revana":
        return 0.0
    shot = _shot(plan, index).model_copy(deep=True)
    shot.keyframe_prompt = _with_change(shot.keyframe_prompt, change)
    shot.keyframe_generation = Generation()
    return step2_flow_keyframes.revana_keyframes(plan.model_copy(deep=True), job_dir, settings, [shot],
                                                 lambda: None, lambda message: None,
                                                 transport=transport, quote_only=True)


def stills_of(settings: Settings, job_id: str) -> list[tuple[int, Path]]:
    plan, job_dir = plan_of(settings, job_id)
    return [(s.index, job_dir / s.keyframe_path) for s in plan.shots
            if s.keyframe_path and (job_dir / s.keyframe_path).exists()]


@dataclass
class Offer:
    """The video price about to be put to the user: nothing in it has been bought."""

    picks: list[Pick]
    spent: float
    prices: dict[int, dict[str, float]] = field(default_factory=dict)


def shot_count(settings: Settings, job_id: str) -> int:
    return len(plan_of(settings, job_id)[0].shots)


def spent_on(settings: Settings, job_id: str) -> float:
    return step4_seedance.committed_usd(plan_of(settings, job_id)[0])


def video_offer(settings: Settings, job_id: str, shot: int = 0, progress=lambda message: None) -> Offer:
    """Free quotes and advice for every clip still to be bought, plus `shot` if one is to be redone."""
    plan, job_dir = plan_of(settings, job_id)
    with job_lock(job_dir):
        targets = advisor.pending_shots(plan, job_dir)
        if shot and shot not in [s.index for s in targets]:
            targets.append(_shot(plan, shot))
        if any(not s.keyframe_path for s in targets):
            raise ValueError("Make that shot's still first, then we talk video.")
        progress("getting free quotes")
        prices = advisor.price(plan, job_dir, settings, targets)
        progress("choosing models")
        with llm.for_video(job_id):
            picks = advisor.recommend(plan, job_dir, settings, prices)
    return Offer(picks, step4_seedance.committed_usd(plan), prices)


def apply_picks(settings: Settings, job_id: str, picks: list[Pick], mine: bool) -> None:
    """Writes the chosen models into the plan; `mine=False` keeps the default model everywhere."""
    plan, job_dir = plan_of(settings, job_id)
    with job_lock(job_dir):
        for pick in picks:
            shot = _shot(plan, pick.shot)
            chosen = pick.model if mine and pick.model != settings.revana_model else ""
            shot.model, shot.scene_prompt = chosen, pick.scene_prompt if chosen else ""
        save_plan(plan, job_dir / "plan.json")
