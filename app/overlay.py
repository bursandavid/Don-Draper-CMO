"""Animated RGBA layers on a 1080x1920 canvas.

This module is the single source of animation truth: it turns a Pose into the
four 3D corners of each layer. The Pillow renderer here and blender_render.py
only draw those corners, so both produce the same motion.

Coordinates: pixels, origin at the canvas centre, x right, y down, z towards
the viewer. The camera sits at z = CAMERA_D, so a layer at z = 0 is 1:1.
"""
from __future__ import annotations

import json
import math
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

CANVAS = (1080, 1920)
CAMERA_D = 3200.0


@dataclass
class Pose:
    dx: float = 0
    dy: float = 0
    dz: float = 0
    scale: float = 1
    sx: float = 1  # extra horizontal scale (progress bars)
    rx: float = 0  # degrees
    ry: float = 0
    rz: float = 0
    alpha: float = 1


@dataclass
class Layer:
    name: str
    image: Image.Image
    cx: float
    cy: float


@dataclass
class Overlay:
    name: str
    duration_s: float
    layers: list[Layer]
    animate: Callable[[str, float, float], Pose]

    def frame_quads(self, t: float) -> list[dict]:
        quads = []
        for index, layer in enumerate(self.layers):
            pose = self.animate(layer.name, t, self.duration_s)
            quads.append({"name": layer.name, "alpha": round(min(1.0, max(0.0, pose.alpha)), 4),
                          "corners": _corners(layer, pose, index)})
        return quads


def _corners(layer: Layer, pose: Pose, index: int) -> list[list[float]]:
    w, h = layer.image.size
    hw, hh = w * pose.scale * pose.sx / 2, h * pose.scale / 2
    ax, ay, az = (math.radians(a) for a in (pose.rx, pose.ry, pose.rz))
    ox = layer.cx + pose.dx - CANVAS[0] / 2
    oy = layer.cy + pose.dy - CANVAS[1] / 2
    out = []
    for u, v in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)):
        x, y = u * math.cos(az) - v * math.sin(az), u * math.sin(az) + v * math.cos(az)
        y, z = y * math.cos(ax), y * math.sin(ax)
        x, z = x * math.cos(ay) + z * math.sin(ay), -x * math.sin(ay) + z * math.cos(ay)
        # the small per-layer z offset fixes draw order for coplanar layers in Blender
        out.append([round(x + ox, 3), round(y + oy, 3), round(z + pose.dz + index * 0.5, 3)])
    return out


def _project(corner: list[float]) -> tuple[float, float]:
    x, y, z = corner
    factor = CAMERA_D / max(1.0, CAMERA_D - z)
    return CANVAS[0] / 2 + x * factor, CANVAS[1] / 2 + y * factor


def _draw(canvas: Image.Image, source: Image.Image, quad: dict) -> None:
    if quad["alpha"] <= 0:
        return
    points = [_project(c) for c in quad["corners"]]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    left, top = max(0, math.floor(min(xs))), max(0, math.floor(min(ys)))
    right, bottom = min(CANVAS[0], math.ceil(max(xs))), min(CANVAS[1], math.ceil(max(ys)))
    if right - left < 2 or bottom - top < 2:
        return
    w, h = source.size
    rows, rhs = [], []
    for (x, y), (u, v) in zip(points, ((0, 0), (w, 0), (w, h), (0, h))):
        x, y = x - left, y - top
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        rhs += [u, v]
    try:
        coeffs = np.linalg.solve(np.array(rows, dtype=float), np.array(rhs, dtype=float))
    except np.linalg.LinAlgError:
        return  # edge-on layer: nothing visible
    warped = source.transform((right - left, bottom - top), Image.Transform.PERSPECTIVE,
                              tuple(coeffs), Image.Resampling.BICUBIC).convert("RGBA")
    if quad["alpha"] < 1:
        warped.putalpha(warped.getchannel("A").point(lambda a: int(a * quad["alpha"])))
    canvas.alpha_composite(warped, (left, top))


def _reset(out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    return out_dir


def frame_times(duration_s: float, fps: int) -> list[float]:
    return [i / fps for i in range(max(1, round(duration_s * fps)))]


def render_frames(overlay: Overlay, times: list[float], out_dir: Path) -> list[Path]:
    """Pillow renderer: one transparent PNG per time."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = {l.name: l.image.convert("RGBa") for l in overlay.layers}
    paths, previous, last_quads = [], None, None
    for i, t in enumerate(times):
        quads = overlay.frame_quads(t)
        path = out_dir / f"frame_{i:04d}.png"
        if quads == last_quads:
            shutil.copyfile(previous, path)
        else:
            canvas = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
            for quad in quads:
                _draw(canvas, sources[quad["name"]], quad)
            canvas.save(path, compress_level=1)
        previous, last_quads = path, quads
        paths.append(path)
    return paths


def write_manifest(overlay: Overlay, fps: int, out_dir: Path) -> Path:
    """Layer images plus per-frame corners, for blender_render.py."""
    out_dir = _reset(out_dir)
    layers = []
    for layer in overlay.layers:
        png = f"layer_{layer.name}.png"
        layer.image.save(out_dir / png)
        layers.append({"name": layer.name, "png": png})
    manifest = {"canvas": CANVAS, "camera_distance": CAMERA_D, "fps": fps, "layers": layers,
                "frames": [overlay.frame_quads(t) for t in frame_times(overlay.duration_s, fps)]}
    path = out_dir / "manifest.json"
    path.write_text(json.dumps(manifest), "utf-8")
    return path


def progress(t: float, start: float, length: float) -> float:
    return min(1.0, max(0.0, (t - start) / length))


def ease_out(p: float) -> float:
    return 1 - (1 - p) ** 3


def ease_out_back(p: float) -> float:
    c = 1.9
    return 1 + (c + 1) * (p - 1) ** 3 + c * (p - 1) ** 2
