import json

import numpy as np
import cv2

import llm
import run
from schema import Plan, Shot


def test_marks_come_back_as_small_padded_boxes(tmp_path, settings, monkeypatch):
    settings.llm_provider = "claude"
    seen = {}

    def answer(prompt, frames, model, s, size):
        seen["frames"], seen["prompt"] = frames, prompt
        return json.dumps({"boxes": [[0.30, 0.68, 0.06, 0.03], [0.0, 0.0, 0.9, 0.9], "junk"]})

    monkeypatch.setattr(llm, "_ask_claude", answer)
    found = llm.find_marks([tmp_path / "a.png"], tmp_path / "logo.png", settings)
    assert len(found) == 1, "a box covering most of the frame is not a logo"
    x, y, w, h = found[0]
    assert x < 0.30 and y < 0.68 and x + w > 0.36 and y + h > 0.71, "padded, since the model's aim is rough"
    assert seen["frames"][-1] == tmp_path / "logo.png" and "not our logo" in seen["prompt"].lower()


def test_without_an_ai_the_check_says_it_did_not_happen(tmp_path, settings):
    settings.llm_provider = "none"
    assert llm.find_marks([tmp_path / "a.png"], None, settings) is None


def _job(tmp_path):
    (tmp_path / "shots").mkdir()
    writer = cv2.VideoWriter(str(tmp_path / "shots/raw_01.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 30, (72, 128))
    for level in range(0, 240, 6):
        writer.write(np.full((128, 72, 3), level, np.uint8))
    writer.release()
    return Plan(job_id="j", source_url="u", shots=[
        Shot(index=1, start_s=0, end_s=1, raw_path="shots/raw_01.mp4")])


def test_each_new_clip_is_checked_once(tmp_path, settings, monkeypatch):
    plan, calls, said = _job(tmp_path), [], []
    monkeypatch.setattr(llm, "find_marks", lambda frames, logo, s: calls.append(frames) or [(0.1, 0.6, 0.1, 0.1)])
    run.check_marks(plan, tmp_path, settings, said.append)
    run.check_marks(plan, tmp_path, settings, said.append)
    assert len(calls) == 1 and all(f.exists() for f in calls[0])
    assert plan.shots[0].erase_boxes == [(0.1, 0.6, 0.1, 0.1)]
    assert any("painting out" in line for line in said)


def test_a_failed_check_warns_and_does_not_stop_the_video(tmp_path, settings, monkeypatch):
    plan = _job(tmp_path)

    def broken(*a):
        raise llm.LLMError("not signed in")

    monkeypatch.setattr(llm, "find_marks", broken)
    run.check_marks(plan, tmp_path, settings, lambda m: None)
    assert any("logo" in w for w in plan.warnings) and plan.shots[0].marks_checked is None
