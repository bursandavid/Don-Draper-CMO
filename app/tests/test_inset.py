import cv2
import numpy as np

import inset

WINDOW = (265, 176, 190, 190)
REGION = (189, 556, 304, 304)  # what the source inset zooms into, 1.6x the window
BLUE = (235, 150, 20)          # BGR


def scene(seed):
    noise = np.random.default_rng(seed).integers(40, 215, (160, 90), np.uint8)
    grey = cv2.resize(noise, (720, 1280), interpolation=cv2.INTER_CUBIC)
    return cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR)


def zoom(frame):
    x, y, w, h = REGION
    return cv2.resize(frame[y:y + h, x:x + w], WINDOW[2:], interpolation=cv2.INTER_AREA)


def test_the_inset_is_redrawn_from_the_new_footage_with_the_same_highlight():
    source, new = scene(1), scene(2)
    x, y, w, h = WINDOW
    source[y:y + h, x:x + w] = zoom(source)
    source[y + 60:y + 120, x + 60:x + 120] = BLUE
    base = new.copy()
    base[y:y + h, x:x + w] = source[y:y + h, x:x + w]  # the source inset was copied over, as keep_boxes does

    out = inset.redraw([source] * 3, [base] * 3, WINDOW)[1]

    window, wanted = out[y:y + h, x:x + w].astype(int), zoom(new).astype(int)
    assert np.abs(window[130:180, 20:170] - wanted[130:180, 20:170]).mean() < 6, "plain part is the new footage"
    blue, _, red = window[90, 90]
    assert blue > red + 60, window[90, 90]  # still highlighted
    assert np.abs(window[70:110, 70:110] - BLUE).mean() > 5, "tinted footage, not a copy of the source patch"
    assert np.array_equal(out[800:900, 100:200], base[800:900, 100:200])


def test_an_inset_that_matches_nothing_is_left_alone():
    source, base = scene(1), scene(2)
    x, y, w, h = WINDOW
    source[y:y + h, x:x + w] = scene(3)[:h, :w]
    out = inset.redraw([source], [base], WINDOW)[0]
    assert np.array_equal(out, base)


def test_a_still_inset_stays_one_photo_while_the_athlete_moves():
    x, y, w, h = WINDOW
    first = scene(1)
    photo = zoom(first)
    photo[60:120, 60:120] = BLUE
    second = scene(4)
    for frame in (first, second):
        frame[y:y + h, x:x + w] = photo
    bases = [scene(2), scene(5)]
    out = inset.redraw([first, second], bases, WINDOW)
    a, b = (f[y:y + h, x:x + w].astype(int) for f in out)
    assert np.abs(a[130:180, 20:170] - zoom(bases[0])[130:180, 20:170].astype(int)).mean() < 6
    assert np.abs(a[20:170, 20:170] - b[20:170, 20:170]).mean() < 2


def test_a_faded_highlight_still_belongs_to_the_same_photo():
    x, y, w, h = WINDOW
    strong = scene(1)
    photo = zoom(strong)
    photo[60:120, 60:120] = BLUE
    faded = scene(1)
    strong[y:y + h, x:x + w] = photo
    pale = zoom(faded)
    pale[60:120, 60:120] = cv2.addWeighted(pale[60:120, 60:120], 0.75, np.full((60, 60, 3), BLUE, np.uint8), 0.25, 0)
    faded[y:y + h, x:x + w] = pale
    base = scene(2)
    out = inset.redraw([strong, faded], [base, base], WINDOW)[1]
    window = out[y:y + h, x:x + w].astype(int)
    assert np.abs(window[130:180, 20:170] - zoom(base)[130:180, 20:170].astype(int)).mean() < 6


def test_the_photo_fades_in_the_way_theirs_does():
    x, y, w, h = WINDOW
    backdrop, base = scene(7), scene(2)
    photo = zoom(scene(1))
    photo[60:120, 60:120] = BLUE
    sources = [backdrop.copy() for _ in range(3)]
    sources[1][y:y + h, x:x + w] = cv2.addWeighted(photo, 0.5, backdrop[y:y + h, x:x + w], 0.5, 0)
    sources[2] = scene(1)
    sources[2][y:y + h, x:x + w] = photo
    # the new footage drew its own version of their inset: none of it may show through
    bases = [s.copy() for s in sources]
    for copied in bases:
        copied[:500] = copied[:500]
        copied[500:] = base[500:]
    out = inset.redraw(sources, bases, WINDOW)
    part = (slice(130, 180), slice(20, 170))
    empty, half, full = (f[y:y + h, x:x + w][part].astype(int) for f in out)
    ours, behind = zoom(base)[part].astype(int), backdrop[y:y + h, x:x + w][part].astype(int)
    assert np.abs(empty - behind).mean() < 6, "nothing shows before theirs does"
    assert np.abs(half - (ours + behind) // 2).mean() < 10
    assert np.abs(full - ours).mean() < 6


def test_another_muscles_photo_is_never_taken_for_the_empty_background():
    x, y, w, h = WINDOW
    backdrop, base = scene(7), scene(2)
    blue = zoom(scene(1))
    blue[60:120, 60:120] = BLUE
    other = zoom(scene(9))
    other[60:120, 60:120] = (0, 140, 255)  # orange

    def showing(picture, amount=1.0):
        frame = backdrop.copy()
        frame[y:y + h, x:x + w] = cv2.addWeighted(picture, amount, backdrop[y:y + h, x:x + w], 1 - amount, 0)
        return frame

    sources = [backdrop.copy(), showing(blue, 0.5), showing(blue), showing(other), showing(other)]
    sources[2] = scene(1)
    sources[2][y:y + h, x:x + w] = blue
    bases = [s.copy() for s in sources]
    for copied in bases:
        copied[500:] = base[500:]
    out = inset.redraw(sources, bases, WINDOW)
    part = (slice(130, 180), slice(20, 170))
    half = out[1][y:y + h, x:x + w][part].astype(int)
    mix = (zoom(base)[part].astype(int) + backdrop[y:y + h, x:x + w][part].astype(int)) // 2
    assert np.abs(half - mix).mean() < 10


def _muscle(seed, colour, patch, amount=1.0):
    """A source frame whose inset zooms its own main picture, with one area tinted."""
    x, y, w, h = WINDOW
    frame = scene(seed)
    photo = zoom(frame)
    rows, cols = patch
    flat = np.full(photo[rows, cols].shape, colour, np.uint8)
    photo[rows, cols] = cv2.addWeighted(flat, amount, photo[rows, cols], 1 - amount, 0)
    frame[y:y + h, x:x + w] = photo
    return frame


def test_their_tint_is_copied_with_its_own_shape_over_the_new_shading():
    x, y, w, h = WINDOW
    frame = _muscle(1, BLUE, (slice(60, 130), slice(30, 160)))
    frame[y:y + h, x:x + w][60:130, 90:97] = zoom(scene(1))[60:130, 90:97]  # the narrow gap between two halves
    base = scene(2)
    out = inset.redraw([frame], [base], WINDOW)[0][y:y + h, x:x + w]
    saturation = cv2.cvtColor(out, cv2.COLOR_BGR2HSV)[..., 1].astype(int)
    assert saturation[70:120, 93].mean() < 80, "the gap stays"
    assert saturation[70:120, 40:80].mean() > 120
    light = lambda image: cv2.cvtColor(image, cv2.COLOR_BGR2LAB)[70:120, 40:80, 0].astype(int)
    assert np.corrcoef(light(out).ravel(), light(zoom(base)).ravel())[0, 1] > 0.95, "light and shade stay ours"


def test_two_muscles_with_close_colours_get_their_own_photos():
    x, y, w, h = WINDOW
    lats = _muscle(1, (0, 128, 255), (slice(60, 120), slice(40, 100)))       # orange
    upper = _muscle(9, (0, 187, 255), (slice(60, 120), slice(100, 160)))     # yellow, 7 hue steps away
    bases = [scene(2), scene(3)]
    out = inset.redraw([lats, upper], bases, WINDOW)
    for frame, base in zip(out, bases):
        lower = frame[y:y + h, x:x + w][130:180, 20:170].astype(int)
        assert np.abs(lower - zoom(base)[130:180, 20:170].astype(int)).mean() < 6


def test_the_tint_is_as_strong_as_their_strongest_frame():
    x, y, w, h = WINDOW
    patch = (slice(60, 120), slice(60, 120))
    pale = _muscle(1, BLUE, patch, 0.55)
    vivid = _muscle(1, BLUE, patch)
    noise = np.random.default_rng(5).integers(-12, 12, vivid.shape)
    main = np.clip(vivid[500:].astype(int) + noise[500:], 0, 255).astype(np.uint8)
    vivid[500:] = main  # so the pale frame is the better geometric match
    base = scene(2)
    out = inset.redraw([pale, pale, pale, vivid], [base] * 4, WINDOW)[3]
    saturation = lambda image: cv2.cvtColor(image[y:y + h, x:x + w][70:110, 70:110], cv2.COLOR_BGR2HSV)[..., 1].mean()
    assert saturation(out) > 0.8 * saturation(vivid)


def test_none_of_their_logo_comes_across_with_the_tint():
    x, y, w, h = WINDOW
    frame = _muscle(1, (0, 0, 230), (slice(60, 130), slice(30, 160)))  # red tint, like their logo's red
    logo = (slice(95, 115), slice(40, 62))
    frame[y:y + h, x:x + w][logo] = 0
    frame[y:y + h, x:x + w][101:109, 46:56] = 255  # white mark on black shorts
    base = scene(2)
    out = inset.redraw([frame], [base], WINDOW)[0][y:y + h, x:x + w]
    ours = cv2.cvtColor(zoom(base), cv2.COLOR_BGR2LAB)[101:109, 46:56, 0].astype(int)
    theirs_kept = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)[101:109, 46:56, 0].astype(int) - ours
    assert theirs_kept.mean() < 25
