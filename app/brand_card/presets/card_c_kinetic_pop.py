"""Option C: every element punches in with overshoot, then the button pulses."""
import math

from overlay import Pose, ease_out_back, progress

ORDER = {"logo": 0.05, "headline": 0.2, "subline": 0.35, "phone": 0.5, "cta": 0.85, "badges": 1.05, "note": 1.2}
TWIST = {"logo": -18, "headline": -7, "subline": 5, "phone": 8, "cta": -4, "badges": 0, "note": 0}


def animate(name: str, t: float, duration: float) -> Pose:
    if name == "backdrop":
        return Pose(alpha=progress(t, 0, 0.15))
    p = progress(t, ORDER.get(name, 0.5), 0.34)
    pop = ease_out_back(p)
    scale = 0.25 + 0.75 * pop
    if name == "cta" and t > 1.3:
        scale *= 1 + 0.045 * math.sin((t - 1.3) * 2 * math.pi * 1.4)
    return Pose(scale=max(0.01, scale), rz=TWIST.get(name, 0) * (1 - pop), alpha=min(1, p * 4))
