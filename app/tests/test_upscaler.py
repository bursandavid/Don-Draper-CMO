from pathlib import Path

import step5_upscale_qa as qa
from config import ROOT, load_settings


def test_fast_video_model_is_the_default_and_runs_at_2x():
    settings = load_settings(env_file=None, environ={})
    assert settings.realesrgan_model == "realesr-animevideov3"
    assert qa.model_scale(settings.realesrgan_model) == "2"
    assert qa.model_scale("realesrgan-x4plus") == "4"


def test_the_copy_in_the_tools_folder_is_found(monkeypatch):
    monkeypatch.setattr(qa.shutil, "which", lambda name: None)
    bundled = ROOT / "tools" / "realesrgan" / "realesrgan-ncnn-vulkan.exe"
    monkeypatch.setattr(Path, "is_file", lambda self: self == bundled)
    assert qa.upscaler(load_settings(env_file=None, environ={})) == str(bundled)
    assert qa.upscaler(load_settings(env_file=None, environ={"REALESRGAN_BIN": "C:/nowhere/x.exe"})) is None


def test_a_clip_that_is_already_1080p_is_not_run_through_the_anime_upscaler(tmp_path, monkeypatch):
    raw, out = tmp_path / "raw.mp4", tmp_path / "up.mp4"
    qa.ffmpeg("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30:duration=0.5", "-pix_fmt", "yuv420p", raw)
    monkeypatch.setattr(qa, "upscaler", lambda settings: "realesrgan")
    real = qa.run_cmd

    def only_probes(cmd, *a, **k):
        assert cmd[0] != "realesrgan", "upscaler ran"
        return real(cmd, *a, **k)

    monkeypatch.setattr(qa, "run_cmd", only_probes)
    qa.upscale(raw, out, 15, tmp_path, load_settings(env_file=None, environ={}), [])
    assert out.stat().st_size > 0
