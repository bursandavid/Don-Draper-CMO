"""Runs started on the PC send the finished video to the owner's Telegram chat."""
import pytest
import telegram

import run
from config import load_settings

SETTINGS = load_settings(env_file=None, environ={"TELEGRAM_BOT_TOKEN": "123:secret",
                                                 "ALLOWED_TELEGRAM_USER_ID": "42"})


@pytest.fixture
def sent(monkeypatch):
    calls = []

    class FakeBot:
        def __init__(self, token):
            self.token = token

        async def __aenter__(self):
            return self

        async def __aexit__(self, *error):
            return False

        async def send_video(self, chat_id, handle, **options):
            calls.append((chat_id, handle.read(), options))

    monkeypatch.setattr(telegram, "Bot", FakeBot)
    return calls


def video(tmp_path):
    (tmp_path / "job1").mkdir()
    final = tmp_path / "job1" / "final_1080p.mp4"
    final.write_bytes(b"mp4")
    return final


def test_the_video_goes_to_the_owner_as_the_bot_would_send_it(tmp_path, sent):
    from deliver import send_to_owner

    said = []
    send_to_owner(SETTINGS, video(tmp_path), said.append)
    [(chat_id, data, options)] = sent
    assert (chat_id, data) == (42, b"mp4")
    assert options["caption"] == "Job job1 passed QA."
    assert (options["width"], options["height"], options["supports_streaming"]) == (1080, 1920, True)
    assert said == ["sent to your Telegram chat"]


def test_nothing_is_sent_when_telegram_is_not_set_up(tmp_path, sent):
    from deliver import send_to_owner

    send_to_owner(load_settings(env_file=None, environ={}), video(tmp_path), pytest.fail)
    assert sent == []


def test_a_failed_send_only_warns_and_hides_the_token(tmp_path, monkeypatch):
    from deliver import send_to_owner

    def broken(token):
        raise RuntimeError(f"no network for {token}")

    monkeypatch.setattr(telegram, "Bot", broken)
    said = []
    send_to_owner(SETTINGS, video(tmp_path), said.append)
    assert said == ["warning: the video is saved but was not sent to Telegram: no network for <token>"]


@pytest.mark.parametrize("arguments, result, expected", [
    (["--job-id", "j"], "final_1080p.mp4", 1),
    (["--job-id", "j", "--no-send"], "final_1080p.mp4", 0),
    (["--job-id", "j", "--mock"], "final_1080p.mp4", 0),
    (["--job-id", "j", "--until", "hud"], "plan.json", 0),
])
def test_run_sends_only_a_real_finished_video(tmp_path, monkeypatch, arguments, result, expected):
    delivered = []
    monkeypatch.setattr(run, "load_settings", lambda: SETTINGS)
    monkeypatch.setattr(run, "run_pipeline", lambda *args, **kwargs: tmp_path / result)
    monkeypatch.setattr(run, "send_to_owner", lambda settings, final: delivered.append(final))
    assert run.main(arguments) == 0
    assert len(delivered) == expected
