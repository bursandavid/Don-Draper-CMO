"""Redraws a source video's zoomed-in "muscle" inset from the new footage.

The inset is a part of the source frame, shrunk, with one area tinted. So: find
which part (template match), take the same part of the new footage, which follows
the same movement, and tint it where the source was tinted. Nothing is generated.
Frames are BGR arrays of one size; `window` is (x, y, width, height) in pixels.
"""
from __future__ import annotations

import cv2
import numpy as np

MIN_SCORE = 0.5   # below this the window is not a zoom of the frame: leave it alone
CORNER = 0.16     # share of the window taken by each corner bracket


def _corners(height: int, width: int) -> np.ndarray:
    mask = np.zeros((height, width), bool)
    h, w = round(height * CORNER), round(width * CORNER)
    mask[:h, :w] = mask[:h, -w:] = mask[-h:, :w] = mask[-h:, -w:] = True
    return mask


def _highlight(window: np.ndarray) -> tuple[int | None, np.ndarray]:
    """The tint colour (OpenCV hue) and every pixel of that colour."""
    hsv = cv2.cvtColor(window, cv2.COLOR_BGR2HSV)
    vivid = (hsv[..., 1] > 70) & (hsv[..., 2] > 80)  # grey skin stays near 30
    inner = vivid & ~_corners(*vivid.shape)
    if inner.sum() < 0.05 * inner.size:
        return None, np.zeros_like(vivid)
    hue = int(np.bincount(hsv[..., 0][inner], minlength=180).argmax())
    distance = np.abs(hsv[..., 0].astype(int) - hue)
    return hue, vivid & (np.minimum(distance, 180 - distance) <= 12)


def _core(window_image: np.ndarray, window: tuple) -> tuple:
    """A part that is certainly picture: around the tinted muscle."""
    x, y, w, h = window
    rows, cols = np.nonzero(_highlight(window_image)[1] & ~_corners(h, w))
    pad_x, pad_y = w // 10, h // 10
    left, top = max(0, int(cols.min()) - pad_x), max(0, int(rows.min()) - pad_y)
    return x + left, y + top, min(w, int(cols.max()) + pad_x) - left, min(h, int(rows.max()) + pad_y) - top


def _run(on: np.ndarray, first: int, last: int) -> tuple[int, int]:
    """Stretches first..last over its neighbours that are also on, stepping over small gaps."""
    gap = max(2, len(on) // 40)
    while first > 0 and on[max(0, first - gap):first].any():
        first -= 1
    while last < len(on) and on[last:last + gap].any():
        last += 1
    return first, last


def _locate(frame: np.ndarray, rect: tuple, window: tuple) -> tuple[float, tuple]:
    """Where the picture in `rect` came from, searched at 1.1x to 3x its size."""
    x, y, w, h = rect
    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    wanted = grey[y:y + h, x:x + w].copy()
    wx, wy, ww, wh = window
    grey[max(0, wy - 20):wy + wh + 10, max(0, wx - 10):wx + ww + 10] = 0  # not the inset itself
    best = (-1.0, (0, 0, 0, 0))
    for k in np.arange(1.1, 3.01, 0.05):
        small = cv2.resize(grey, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA)
        if small.shape[0] < h or small.shape[1] < w:
            break
        _, score, _, spot = cv2.minMaxLoc(cv2.matchTemplate(small, wanted, cv2.TM_CCOEFF_NORMED))
        if score > best[0]:
            best = (score, (round(spot[0] * k), round(spot[1] * k), round(w * k), round(h * k)))
    # the search ran on a shrunk frame, so settle the last few pixels at full size
    score, (rx, ry, rw, rh) = best
    left, top = max(0, rx - 4), max(0, ry - 4)
    near = grey[top:ry + rh + 4, left:rx + rw + 4]
    large = cv2.resize(wanted, (rw, rh), interpolation=cv2.INTER_CUBIC)
    if near.shape[0] >= rh and near.shape[1] >= rw:
        spot = cv2.minMaxLoc(cv2.matchTemplate(near, large, cv2.TM_CCOEFF_NORMED))[3]
        rx, ry = left + spot[0], top + spot[1]
    return score, (rx, ry, rw, rh)


def _crop(frame: np.ndarray, region: tuple, size: tuple) -> np.ndarray:
    """The region at `size`; parts outside the frame repeat the edge."""
    rx, ry, rw, rh = region
    matrix = np.float32([[rw / size[0], 0, rx], [0, rh / size[1], ry]])
    return cv2.warpAffine(frame, matrix, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)


def _find(frame: np.ndarray, window: tuple) -> tuple[float, tuple, tuple]:
    """(score, picture rectangle, the frame region it shows)."""
    x, y, w, h = window
    core = _core(frame[y:y + h, x:x + w], window)
    score, (rx, ry, rw, _) = _locate(frame, core, window)
    k = rw / core[2]
    whole = (rx - (core[0] - x) * k, ry - (core[1] - y) * k, w * k, h * k)
    theirs = frame[y:y + h, x:x + w]
    same = np.abs(_crop(frame, whole, (w, h)).astype(int) - theirs.astype(int)).mean(axis=2) < 22
    same = cv2.blur((same | _highlight(theirs)[1]).astype(np.float32), (9, 9)) > 0.6
    inside = (slice(core[1] - y, core[1] - y + core[3]), slice(core[0] - x, core[0] - x + core[2]))
    top, bottom = _run(same[:, inside[1]].mean(axis=1) > 0.6, inside[0].start, inside[0].stop)
    left, right = _run(same[inside[0]].mean(axis=0) > 0.6, inside[1].start, inside[1].stop)
    rect = (x + left, y + top, right - left, bottom - top)
    return score, rect, (whole[0] + left * k, whole[1] + top * k, (right - left) * k, (bottom - top) * k)


def redraw(sources: list, bases: list, window: tuple) -> list:
    """`bases` are the new frames with the source's graphics copied on; returns them with the inset redrawn."""
    x, y, w, h = window
    hues = [_highlight(f[y:y + h, x:x + w])[0] for f in sources]
    # a frame too faint to have a colour belongs to the photo that is about to appear
    coming, following = [], next((hue for hue in reversed(hues) if hue is not None), None)
    for hue in reversed(hues):
        following = following if hue is None else hue
        coming.append(following)
    coming.reverse()
    # runs of frames with the same tint colour, compared with the run's first one so it cannot drift
    # (their Lats orange and Upper Lats yellow are only about 7 hue steps apart)
    groups: list[list[int]] = []
    for index, hue in enumerate(coming):
        first = coming[groups[-1][0]] if groups else None
        if groups and (hue is None or min(abs(hue - first), 180 - abs(hue - first)) <= 5):
            groups[-1].append(index)
        else:
            groups.append([index])

    out = [b.copy() for b in bases]
    for group in groups:
        if all(hues[index] is None for index in group):
            continue
        # their inset is a still photo, so one good frame makes the photo for the whole group
        found = {index: _find(sources[index], window) for index in group[::3] if hues[index] is not None}
        found = found or {i: _find(sources[i], window) for i in group if hues[i] is not None}
        best = max(found, key=lambda i: found[i][0])
        score, rect, region = found[best]
        if score < MIN_SCORE:
            continue
        rx, ry, rw, rh = rect
        # where to zoom comes from the best match; what to tint comes from their most vivid frame
        vivid = max((i for i in group if hues[i] is not None),
                    key=lambda i: _strength(sources[i], sources[i], rect))
        photo = bases[best].copy()
        _paint(photo, sources[vivid], bases[best], window, rect, region)
        full = _strength(sources[vivid], sources[vivid], rect)
        behind = _behind([f for f, hue in zip(sources, hues) if hue is None], sources[vivid], rect)
        for index in group:
            shows = 1.0 if behind is None else _opacity(sources[index], sources[vivid], behind, rect)
            pulse = min(1.0, _strength(sources[index], sources[vivid], rect) / max(full, 1.0))
            shown = photo.copy()
            if pulse < 1 and shows >= 0.9:  # their highlight breathes: fade ours back towards the plain photo
                plain = bases[best].copy()
                _paint(plain, sources[vivid], bases[best], window, rect, region, tint=False)
                shown = cv2.addWeighted(photo, pulse, plain, 1 - pulse, 0)
            if shows < 0.02:
                continue  # theirs is not there yet: keep what was copied from their frame
            if shows < 0.9:  # fade in over their backdrop, never over whatever the model drew there
                backdrop = bases[index].copy()
                backdrop[ry:ry + rh, rx:rx + rw] = behind.astype(np.uint8)
                shown = cv2.addWeighted(photo, shows, backdrop, 1 - shows, 0)
            brackets = _highlight(_cut(sources[index], window))[1] & _corners(window[3], window[2])
            keep = brackets[ry - y:ry - y + rh, rx - x:rx - x + rw][..., None]
            out[index][ry:ry + rh, rx:rx + rw] = np.where(keep, out[index][ry:ry + rh, rx:rx + rw],
                                                          shown[ry:ry + rh, rx:rx + rw])
    return out


def _behind(sources: list, reference: np.ndarray, rect: tuple) -> np.ndarray | None:
    """What their frame shows there with no photo: taken from the frames least like the photo."""
    wanted = _cut(reference, rect).astype(float)
    cuts = [_cut(frame, rect) for frame in sources]
    differs = [np.abs(cut - wanted).mean() for cut in cuts]
    unlike = [i for i in sorted(range(len(cuts)), key=lambda i: -differs[i]) if differs[i] > 25]
    if not unlike:
        return None  # no empty view to compare with: nothing fades
    return np.median([cuts[i] for i in unlike[:max(1, len(cuts) // 20)]], axis=0)


def _opacity(frame: np.ndarray, reference: np.ndarray, behind: np.ndarray, rect: tuple) -> float:
    """How far their photo has faded in: the mix of backdrop and full photo that fits this frame."""
    plain = ~_highlight(_cut(reference, rect))[1]  # the tint pulses on its own
    full = (_cut(reference, rect).astype(float) - behind)[plain]
    seen = (_cut(frame, rect).astype(float) - behind)[plain]
    likeness = (seen * full).sum() / max(1.0, np.linalg.norm(seen) * np.linalg.norm(full))
    if likeness < 0.5:
        return 0.0  # something else moved there (a cable, the bar): not their photo
    return float(np.clip((seen * full).sum() / max(1.0, (full * full).sum()), 0, 1))


def _cut(frame: np.ndarray, box: tuple) -> np.ndarray:
    x, y, w, h = box
    return frame[y:y + h, x:x + w]


def _strength(frame: np.ndarray, reference: np.ndarray, rect: tuple) -> float:
    """How saturated the reference's tinted area is in this frame."""
    tinted = _highlight(_cut(reference, rect))[1]
    saturation = cv2.cvtColor(_cut(frame, rect), cv2.COLOR_BGR2HSV)[..., 1]
    return float(saturation[tinted].mean()) if tinted.any() else 0.0


def _area(theirs: np.ndarray, hue: int) -> tuple[np.ndarray, np.ndarray]:
    """(pixels of their tint colour, the large areas it covers). Small specks, like a red logo, stay out."""
    hsv = cv2.cvtColor(theirs, cv2.COLOR_BGR2HSV)
    distance = np.abs(hsv[..., 0].astype(int) - hue)
    same = (np.minimum(distance, 180 - distance) <= 12) & (hsv[..., 1] > 20) & (hsv[..., 2] > 20)
    strong = cv2.morphologyEx((same & (hsv[..., 1] > 60)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    outlines = cv2.findContours(strong, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    area = np.zeros_like(strong)
    cv2.drawContours(area, [c for c in outlines if cv2.contourArea(c) > 0.02 * strong.size], -1, 1, cv2.FILLED)
    return same, cv2.dilate(area, np.ones((7, 7), np.uint8)).astype(bool)


def _paint(out, source, base, window, rect, region, tint: bool = True) -> None:
    """Writes the zoom of `base` into `out` at rect, wearing the colour of `source`'s tint."""
    x, y, w, h = rect
    zoomed = _crop(base, region, (w, h))
    theirs = source[y:y + h, x:x + w]
    hue = _highlight(theirs)[0]
    if hue is not None and tint:
        # their tint is copied as they drew it (shape, gap, fade into shadow); light and shade stay ours
        same, area = _area(theirs, hue)
        top, left = y - window[1], x - window[0]
        area &= ~_corners(*window[:1:-1])[top:top + h, left:left + w]
        ridge = cv2.morphologyEx(cv2.cvtColor(theirs, cv2.COLOR_BGR2GRAY), cv2.MORPH_TOPHAT,
                                 cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        # very sharp bright detail is a logo on their clothes, never part of the tint: keep all of it out
        area &= cv2.dilate((ridge > 60).astype(np.uint8), np.ones((15, 15), np.uint8)) == 0
        ours = cv2.cvtColor(zoomed, cv2.COLOR_BGR2LAB).astype(float)
        lab = cv2.cvtColor(theirs, cv2.COLOR_BGR2LAB).astype(float)
        weight = cv2.GaussianBlur((same & area).astype(np.float32), (0, 0), 0.7)[..., None]
        ours[..., 1:] = ours[..., 1:] * (1 - weight) + lab[..., 1:] * weight
        # their tint also brightens what is under it: measured against their own picture without it
        under = cv2.cvtColor(_crop(source, region, (w, h)), cv2.COLOR_BGR2LAB)[..., 0]
        tinted = area & same & (cv2.cvtColor(theirs, cv2.COLOR_BGR2HSV)[..., 1] > 60)  # not the faint fringe
        if tinted.any():
            gain = np.clip(np.median(lab[..., 0][tinted]) / max(1.0, float(np.median(under[tinted]))), 0.8, 1.5)
            lit = cv2.GaussianBlur(tinted.astype(np.float32), (0, 0), 0.7)
            ours[..., 0] = np.clip(ours[..., 0] * (1 + (gain - 1) * lit), 0, 255)
        line = area & (ridge > 14)  # their thin light outline
        ours[..., 0] = np.where(line, np.maximum(ours[..., 0], lab[..., 0]), ours[..., 0])
        zoomed = cv2.cvtColor(ours.round().astype(np.uint8), cv2.COLOR_LAB2BGR)
    out[y:y + h, x:x + w] = zoomed
