"""Option A: the phone slides up, copy wipes in from the side, the button rises last."""
from overlay import Pose, ease_out, progress

COPY_DELAY = {"logo": 0.15, "headline": 0.28, "subline": 0.42}


def animate(name: str, t: float, duration: float) -> Pose:
    if name == "backdrop":
        return Pose(alpha=ease_out(progress(t, 0, 0.3)))
    if name == "phone":
        p = ease_out(progress(t, 0.1, 0.75))
        return Pose(dy=1100 * (1 - p), alpha=min(1, p * 3))
    if name in COPY_DELAY:
        p = ease_out(progress(t, COPY_DELAY[name], 0.45))
        return Pose(dx=-240 * (1 - p), alpha=p)
    delay = {"cta": 0.75, "badges": 1.0}.get(name, 1.2)
    p = ease_out(progress(t, delay, 0.4))
    return Pose(dy=90 * (1 - p), alpha=p)
