import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def make_video(path: Path, seconds: float = 3.0, size: str = "360x640", audio: bool = True,
               source: str = "testsrc2") -> Path:
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "lavfi", "-i", f"{source}=size={size}:rate=30:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True)
    return path


@pytest.fixture
def video(tmp_path):
    return make_video(tmp_path / "src.mp4")


@pytest.fixture
def settings(tmp_path):
    from config import load_settings

    return load_settings(env_file=None, environ={
        "JOBS_DIR": str(tmp_path / "jobs"),
        "LLM_PROVIDER": "none",
        "BRAND_UI_DIR": str(tmp_path / "ui"),
        "BRAND_HEROES_DIR": str(tmp_path / "heroes"),
        "REALESRGAN_BIN": str(tmp_path / "no-such-realesrgan"),
        "BLENDER_BIN": str(tmp_path / "no-such-blender"),
        "BLENDER_SCENE_PATH": str(tmp_path / "no-scene.blend"),  # fast renderer in tests
    })
