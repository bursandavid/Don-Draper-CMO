from config import load_settings
from conftest import make_video


def test_the_installed_audio_library_can_read_a_video(tmp_path):
    """faster-whisper breaks with newer PyAV releases; this needs no model."""
    from faster_whisper.audio import decode_audio

    samples = decode_audio(str(make_video(tmp_path / "a.mp4", seconds=1)))
    assert 15_000 < len(samples) < 18_000


def test_transcription_can_be_switched_off():
    assert load_settings(env_file=None, environ={"WHISPER_MODEL": "off"}).whisper_model == ""
    assert load_settings(env_file=None, environ={"WHISPER_MODEL": "small"}).whisper_model == "small"
