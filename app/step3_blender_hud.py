"""Stage 3: HUD accents and the Download MyBrand card as RGBA PNG sequences.

Blender renders them when the base .blend exists and either the Blender app
(BLENDER_BIN) or the bpy module (pip) is available; otherwise the Pillow
renderer in overlay.py draws the same motion.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

from config import ROOT, Settings
from hud import build_hud
from notes import parse_notes
from overlay import Overlay, frame_times, render_frames, write_manifest
from schema import Plan
from util import run_cmd
from brand_card import build_card


def overlays_for(plan: Plan, fps: int) -> list[Overlay]:
    found = []
    hook = parse_notes(plan.plain_text_notes).hook
    for position, shot in enumerate(plan.shots):
        frames = round(shot.end_s * fps) - round(shot.start_s * fps)
        kind, text = shot.hud_overlay_type, shot.hud_text
        if hook and position == 0:  # the user's hook always wins on the opening shot
            kind, text = "hook_banner", hook
        overlay = build_hud(kind, text, frames / fps, plan.brand_ui_profile)
        if overlay:
            overlay.name = f"shot_{shot.index:02d}"
            found.append(overlay)
    if plan.brand_card.enabled:
        found.append(build_card(plan.brand_card, plan.brand_ui_profile))
    return found


def blender_ready(settings: Settings) -> str:
    """'app', 'module' or '' when Blender cannot be used."""
    if not settings.blender_scene_path.is_file():
        return ""
    if shutil.which(settings.blender_bin) or Path(settings.blender_bin).is_file():
        return "app"
    return "module" if importlib.util.find_spec("bpy") else ""


def _blender_command(mode: str, job_id: str, settings: Settings) -> list:
    script = ROOT / "blender_render.py"
    if mode == "app":
        return [settings.blender_bin, "-b", settings.blender_scene_path, "--python-exit-code", "1",
                "-P", script, "--", job_id, settings.jobs_dir]
    return [sys.executable, script, "--", "--blend", settings.blender_scene_path, job_id, settings.jobs_dir]


def render_overlays(plan: Plan, job_dir: Path, settings: Settings) -> str:
    root = job_dir / "overlays"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    overlays = overlays_for(plan, settings.fps)
    if not overlays:
        return "none"
    mode = blender_ready(settings)
    if mode:
        for overlay in overlays:
            write_manifest(overlay, settings.fps, root / overlay.name)
        run_cmd(_blender_command(mode, plan.job_id, settings), timeout=3600)
        return "blender"
    for overlay in overlays:
        render_frames(overlay, frame_times(overlay.duration_s, settings.fps), root / overlay.name)
    return "pillow"
