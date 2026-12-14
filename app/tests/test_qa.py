from conftest import make_video
from step5_upscale_qa import evaluate_qa, probe, run_qa


def good():
    return {"width": 1080, "height": 1920, "codec": "h264", "pix_fmt": "yuv420p", "fps": 30.0,
            "duration_s": 6.0, "frames": 180, "has_audio": True, "decode_errors": "", "black_ratio": 0.0}


def test_good_file_passes():
    assert evaluate_qa(good(), expected_s=6.0, expect_audio=True).passed


def test_each_fault_fails_the_gate():
    faults = {"width": 720, "height": 1280, "codec": "vp9", "pix_fmt": "yuv444p", "fps": 24.0,
              "duration_s": 5.0, "frames": 150, "has_audio": False, "decode_errors": "boom", "black_ratio": 0.9}
    for key, value in faults.items():
        report = evaluate_qa({**good(), key: value}, expected_s=6.0, expect_audio=True)
        assert not report.passed, key
        assert report.failures, key


def test_probe_reads_a_real_file(tmp_path):
    info = probe(make_video(tmp_path / "a.mp4", seconds=2))
    assert (info["width"], info["height"], info["frames"]) == (360, 640, 60)
    assert info["has_audio"]


def test_real_wrong_size_file_fails(tmp_path):
    report = run_qa(make_video(tmp_path / "a.mp4", seconds=2), expected_s=2.0, expect_audio=True)
    assert not report.passed and any("1080x1920" in f for f in report.failures)


def test_missing_file_fails_without_crashing(tmp_path):
    report = run_qa(tmp_path / "none.mp4", expected_s=2.0, expect_audio=False)
    assert not report.passed
