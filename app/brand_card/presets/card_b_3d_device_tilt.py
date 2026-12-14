"""Option B: the phone swings in from depth, settles with a slow 3D float."""
import math

from overlay import Pose, ease_out, progress


def animate(name: str, t: float, duration: float) -> Pose:
    if name == "backdrop":
        return Pose(alpha=ease_out(progress(t, 0, 0.35)))
    if name == "phone":
        p = ease_out(progress(t, 0.05, 1.1))
        float_y = math.sin(t * 2.2) * 5 * p
        return Pose(ry=-62 * (1 - p) - 9 * p + float_y, rx=22 * (1 - p) + 3 * p,
                    rz=-6 * (1 - p), dz=-900 * (1 - p), alpha=min(1, p * 2.5))
    delay = {"logo": 0.35, "headline": 0.5, "subline": 0.65, "cta": 0.95, "badges": 1.15, "note": 1.35}.get(name, 0.5)
    p = ease_out(progress(t, delay, 0.45))
    if name == "cta":
        return Pose(rx=-70 * (1 - p), alpha=p)
    return Pose(dz=-500 * (1 - p), alpha=p)
