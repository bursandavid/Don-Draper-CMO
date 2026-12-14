import numpy as np
from PIL import Image

import llm
import step5_upscale_qa as qa
from schema import Plan, Shot


def clip(path, colour):
    qa.ffmpeg("-f", "lavfi", "-i", f"color=c={colour}:size=720x1280:rate=30:duration=1", "-pix_fmt", "yuv420p", path)


def test_marked_areas_are_copied_from_the_source_clip(tmp_path, settings):
    (tmp_path / "shots").mkdir()
    clip(tmp_path / "shots/raw_01.mp4", "blue")
    clip(tmp_path / "shots/ref_01.mp4", "red")
    plan = Plan(job_id="j", source_url="u", shots=[
        Shot(index=1, start_s=0, end_s=1, raw_path="shots/raw_01.mp4", ref_path="shots/ref_01.mp4",
             keep_boxes=[(0.3, 0.1, 0.4, 0.2)])])
    plan.brand_card.enabled = False
    final = qa.compose(plan, tmp_path, settings)
    qa.ffmpeg("-i", final, "-frames:v", "1", tmp_path / "f.png")
    image = Image.open(tmp_path / "f.png").convert("RGB")
    inside, outside = image.getpixel((540, 384)), image.getpixel((540, 1400))
    assert inside[0] > 200 and inside[2] < 60, inside
    assert outside[2] > 200 and outside[0] < 60, outside


def test_the_analysis_can_mark_graphics_to_keep_and_bad_boxes_are_dropped():
    plan = Plan(job_id="j", source_url="u", shots=[Shot(index=1, start_s=0, end_s=4)])
    llm.apply_analysis(plan, {"shots": [{"index": 1, "keep_boxes": [
        [0.3, 0.05, 0.4, 0.25], [0.9, 0.1, 0.5, 0.1], "top", [0, 0, 1, 1]]}]})
    assert plan.shots[0].keep_boxes == [(0.3, 0.05, 0.4, 0.25)]  # off-frame, junk and whole-frame are ignored


def test_marked_insets_are_redrawn_after_the_copy(tmp_path, settings, monkeypatch):
    (tmp_path / "shots").mkdir()
    clip(tmp_path / "shots/raw_01.mp4", "blue")
    clip(tmp_path / "shots/ref_01.mp4", "red")
    plan = Plan(job_id="j", source_url="u", shots=[
        Shot(index=1, start_s=0, end_s=1, raw_path="shots/raw_01.mp4", ref_path="shots/ref_01.mp4",
             inset_boxes=[(0.25, 0.25, 0.25, 0.125)])])
    plan.brand_card.enabled = False
    seen = []

    def green(sources, bases, window):
        seen.append(window)
        return [np.full_like(b, (0, 255, 0)) for b in bases]

    monkeypatch.setattr(qa.inset, "redraw", green)
    final = qa.compose(plan, tmp_path, settings)
    qa.ffmpeg("-i", final, "-frames:v", "1", tmp_path / "f.png")
    assert seen == [(270, 480, 270, 240)]
    assert Image.open(tmp_path / "f.png").convert("RGB").getpixel((100, 100))[1] > 200


def test_a_copied_logo_on_dark_cloth_is_painted_out_and_skin_is_left_alone():
    frame = np.full((200, 200, 3), 130, np.uint8)   # skin
    frame[40:160, 40:200] = 15                      # black shorts
    frame[80:110, 90:120] = (30, 90, 230)           # their logo, fully on the cloth
    out = qa.erase_marks(frame, (20, 20, 160, 160))
    assert out[80:110, 90:120].max() < 40
    assert (out[:38] == frame[:38]).all() and (out[:, :38] == frame[:, :38]).all()


def test_a_smeared_frame_is_replaced_by_the_one_before(tmp_path, settings):
    import cv2

    folder = tmp_path / "in"
    folder.mkdir()
    for number, grey in enumerate((40, 120, 200)):
        cv2.imwrite(str(folder / f"{number}.png"), np.full((1920, 1080, 3), grey, np.uint8))
    clip, out = tmp_path / "clip.mp4", tmp_path / "out.mp4"
    qa.ffmpeg("-framerate", settings.fps, "-i", folder / "%d.png", "-c:v", "libx264", "-pix_fmt", "yuv420p", clip)
    qa.clean_clip(clip, [], [1], 3, out, tmp_path / "work", settings)
    capture = cv2.VideoCapture(str(out))
    levels = [capture.read()[1].mean() for _ in range(3)]
    assert abs(levels[1] - levels[0]) < 4 and levels[2] - levels[1] > 100


def _take(levels_of_detail, jump_at=6):
    """Grayscale frames: detail varies per frame, and the whole picture changes at `jump_at`."""
    rng = np.random.default_rng(3)
    scenes = [rng.integers(0, 255, (480, 270)).astype(np.float32) for _ in range(2)]
    frames = []
    for number, detail in enumerate(levels_of_detail):
        scene = scenes[number >= jump_at]
        frames.append((scene * detail + scene.mean() * (1 - detail)).astype(np.uint8))
    return frames


def test_a_blurred_frame_next_to_a_cut_in_the_source_is_found():
    source = _take([1] * 12)
    made = _take([1, 1, 1, 1, 0.4, 1, 1, 1, 1, 1, 1, 1])
    assert qa.smeared_frames(source, made) == [4]


def test_soft_frames_away_from_any_cut_are_left_alone():
    source = _take([1] * 30, jump_at=25)
    made = _take([1, 1, 1, 1, 0.4] + [1] * 25, jump_at=25)
    assert qa.smeared_frames(source, made) == []
