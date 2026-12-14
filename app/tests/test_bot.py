import asyncio
from types import SimpleNamespace

import pytest

import bot
from bot import is_allowed, parse_make


def test_parse_url_and_notes():
    assert parse_make("/make https://vm.tiktok.com/a | hero: robot | cta: go") == (
        "https://vm.tiktok.com/a", "hero: robot | cta: go")
    assert parse_make("/make@BrandBot https://vm.tiktok.com/a") == ("https://vm.tiktok.com/a", "")


@pytest.mark.parametrize("text", ["/make", "/make   ", "/make | only notes"])
def test_missing_url_is_an_error(text):
    with pytest.raises(ValueError):
        parse_make(text)


def test_only_the_configured_user_in_a_private_chat():
    assert is_allowed(42, "private", 42)
    assert not is_allowed(43, "private", 42)
    assert not is_allowed(42, "group", 42)
    assert not is_allowed(42, "private", None)


class Message:
    def __init__(self, text):
        self.text, self.replies, self.videos, self.markups, self.photos = text, [], [], [], []

    async def reply_photo(self, handle, caption=None):
        self.photos.append((handle.read(), caption))

    async def reply_text(self, text, reply_markup=None):
        self.replies.append(text)
        self.markups.append(reply_markup)
        return self

    async def edit_text(self, text):
        self.replies.append(text)

    async def reply_video(self, handle, **kw):
        self.videos.append((handle.read(), kw["filename"]))


def update_for(message, user_id=42):
    return SimpleNamespace(effective_user=SimpleNamespace(id=user_id),
                           effective_chat=SimpleNamespace(type="private"), effective_message=message)


@pytest.fixture
def calls(tmp_path, monkeypatch):
    seen = []
    (tmp_path / "still.png").write_bytes(b"png")

    def fake_pipeline(settings, progress, **job):
        if job.get("quote_only"):
            job.pop("on_quote")(0.06, 1.50, 0.0)
            (tmp_path / "job1").mkdir(exist_ok=True)
            return tmp_path / "job1" / "plan.json"
        seen.append({**job, "cap": settings.revana_max_cost_usd})
        progress("run ingest")
        if job.get("until") == "keyframes":
            return tmp_path / "job1" / "plan.json"
        (tmp_path / "final_1080p.mp4").write_bytes(b"mp4")
        return tmp_path / "final_1080p.mp4"

    monkeypatch.setattr(bot, "run_pipeline", fake_pipeline)
    monkeypatch.setattr(bot, "stills_of", lambda settings, job_id: [(1, tmp_path / "still.png")])
    monkeypatch.setattr(bot, "video_offer", lambda settings, job_id, shot=0, progress=None: bot.Offer(
        [bot.Pick(1, "kling-2.6-motion-control", "one clean rep", 0.40, 0.75)], 0.06))
    monkeypatch.setattr(bot, "apply_picks", lambda settings, job_id, picks, mine: seen.append({"picks": mine}))
    monkeypatch.setattr(bot, "redo_clip", lambda settings, job_id, shot, change, model="": seen.append(
        {"redo": shot, "change": change}))
    monkeypatch.setattr(bot, "shot_count", lambda settings, job_id: 2)
    return seen


class Query:
    def __init__(self, data):
        self.data = data

    async def answer(self):
        pass

    async def edit_message_reply_markup(self, reply_markup=None):
        pass


def tap(remix, message, choice, user_id=42):
    update = update_for(message, user_id)
    update.callback_query = Query(f"{choice}:{next(iter(remix.pending), 'gone')}")
    asyncio.run(remix.answer(update, None))


def priced(settings, limit=10.0):
    settings.allowed_telegram_user_id, settings.revana_max_cost_usd = 42, limit
    remix, message = bot.RemixBot(settings), Message("/make https://vm.tiktok.com/a | hero: robot")
    asyncio.run(remix.make(update_for(message), None))
    return remix, message


def test_the_first_tap_buys_the_stills_and_nothing_else(settings, calls):
    remix, message = priced(settings)
    assert calls == [] and message.videos == []
    assert "$0.06" in message.replies[-1] and "$1.50" in message.replies[-1]
    tap(remix, message, "ok")
    assert calls == [{"job_id": "job1", "url": "https://vm.tiktok.com/a", "notes": "hero: robot",
                      "until": "keyframes", "cap": pytest.approx(0.06, abs=1e-5)}]
    assert message.photos == [(b"png", "Shot 1")] and message.videos == []
    assert "one clean rep" in message.replies[-1] and "$0.40" in message.replies[-1]


def test_the_second_tap_buys_the_video_with_dons_picks(settings, calls):
    remix, message = priced(settings)
    tap(remix, message, "ok")
    tap(remix, message, "ok")
    assert calls[1] == {"picks": True}
    # already spent on stills + the picked clip, and not a cent more
    assert calls[2]["cap"] == pytest.approx(0.46, abs=1e-5) and "until" not in calls[2]
    assert message.videos == [(b"mp4", "final_1080p.mp4")]
    tap(remix, message, "ok")  # a third tap buys nothing
    assert len(calls) == 3 and "stale" in message.replies[-1]


def test_you_can_keep_the_default_model_instead(settings, calls):
    remix, message = priced(settings)
    tap(remix, message, "ok")
    tap(remix, message, "def")
    assert calls[1] == {"picks": False} and calls[2]["cap"] == pytest.approx(0.81, abs=1e-5)


def test_cancel_and_strangers_build_nothing(settings, calls):
    remix, message = priced(settings)
    tap(remix, message, "ok", user_id=7)
    assert calls == [] and remix.pending
    tap(remix, message, "no")
    assert calls == [] and not remix.pending and "Not a cent" in message.replies[-1]


def test_a_locked_limit_lets_approve_unlock_only_the_quoted_price(settings, calls):
    remix, message = priced(settings, limit=0.0)
    assert calls == [] and message.markups[-1] is not None
    tap(remix, message, "ok")
    assert [call["cap"] for call in calls] == [pytest.approx(0.06, abs=1e-5)]
    assert remix.settings.revana_max_cost_usd == 0  # locked again for everything else


def test_a_price_over_the_limit_offers_no_approve_button(settings, calls):
    remix, message = priced(settings, limit=1.0)
    assert "$1.56" in message.replies[-1] and "limit" in message.replies[-1]
    assert not remix.pending and message.markups[-1] is None


def say(settings, remix, text, intent, monkeypatch, user_id=42):
    monkeypatch.setattr(bot, "interpret", lambda said, context, settings_: intent)
    message = Message(text)
    asyncio.run(remix.talk(update_for(message, user_id), None))
    return message


def test_a_link_in_plain_words_gets_a_price_not_a_purchase(settings, calls, monkeypatch):
    settings.allowed_telegram_user_id, settings.revana_max_cost_usd = 42, 10.0
    remix = bot.RemixBot(settings)
    message = say(settings, remix, "try https://vm.tiktok.com/a",
                  bot.Intent("make", url="https://vm.tiktok.com/a", reply="Good pick."), monkeypatch)
    assert message.replies[0] == "Good pick." and remix.pending and calls == []


def test_asking_for_a_redo_prices_it_and_waits_for_a_tap(settings, calls, monkeypatch):
    remix, message = priced(settings)
    tap(remix, message, "ok")
    del calls[:]
    asked = say(settings, remix, "redo shot 1, mushy back",
                bot.Intent("redo_video", shot=1, change="crisp back"), monkeypatch)
    assert calls == [] and "$0.40" in asked.replies[-1]
    tap(remix, asked, "ok")
    assert {"redo": 1, "change": "crisp back"} in calls


def test_strangers_cannot_talk_to_don(settings, calls, monkeypatch):
    settings.allowed_telegram_user_id = 42
    remix = bot.RemixBot(settings)
    message = say(settings, remix, "hi", bot.Intent(reply="hello"), monkeypatch, user_id=7)
    assert message.replies == []


def test_card_command_only_restyles(settings, calls):
    settings.allowed_telegram_user_id = 42
    message = Message("/card abc card_c_kinetic_pop")
    context = SimpleNamespace(args=["abc", "card_c_kinetic_pop"])
    asyncio.run(bot.RemixBot(settings).card(update_for(message), context))
    assert calls == [{"job_id": "abc", "card_style": "card_c_kinetic_pop", "card_only": True,
                      "cap": settings.revana_max_cost_usd}]


def test_strangers_get_no_answer_and_start_nothing(settings, calls):
    settings.allowed_telegram_user_id = 42
    message = Message("/make https://vm.tiktok.com/a")
    asyncio.run(bot.RemixBot(settings).make(update_for(message, user_id=7), None))
    assert calls == [] and message.replies == []


def test_demo_command_sends_a_free_rehearsal(settings, tmp_path, monkeypatch):
    settings.allowed_telegram_user_id = 42
    (tmp_path / "final_1080p.mp4").write_bytes(b"demo")

    def fake_demo(settings, progress, source_file=None, notes=""):
        return tmp_path / "final_1080p.mp4"

    monkeypatch.setattr(bot, "run_demo", fake_demo)
    message = Message("/demo")
    asyncio.run(bot.RemixBot(settings).demo(update_for(message), None))
    assert message.videos == [(b"demo", "final_1080p.mp4")]


@pytest.fixture
def launcher(settings, tmp_path, monkeypatch):
    import telegram.ext

    started = {}

    class App:
        def add_handler(self, handler):
            pass

        def run_polling(self, **kw):
            started.update(kw)

    class Builder:
        def token(self, _):
            return self

        def concurrent_updates(self, _):
            return self

        def build(self):
            return App()

    monkeypatch.setattr(telegram.ext.Application, "builder", staticmethod(Builder))
    settings.telegram_bot_token, settings.allowed_telegram_user_id = "1:x", 42
    monkeypatch.setattr(bot, "load_settings", lambda: settings)
    monkeypatch.setattr(bot, "LOCK_DIR", tmp_path / "lock")
    return started


def test_messages_sent_while_the_pc_was_off_are_answered(launcher):
    """Safe since nothing is bought without a tap, and a restart forgets every open price."""
    assert bot.main() == 0
    assert launcher == {"drop_pending_updates": False, "bootstrap_retries": -1}


def test_only_one_don_runs_at_a_time(launcher, tmp_path):
    from util import job_lock

    with job_lock(tmp_path / "lock"):
        assert bot.main() == bot.ALREADY_RUNNING
    assert launcher == {}


@pytest.fixture
def posts(settings, monkeypatch):
    """A connected bot; publishing is faked and recorded."""
    settings.buffer_api_key, seen = "key", []
    results = [{"tiktok": {"status": "sent", "link": "https://t/1"},
                "instagram": {"status": "sent", "link": "https://i/1"}}]

    def fake_publish(settings_, final, progress):
        seen.append(final)
        return results[min(len(seen), len(results)) - 1]

    monkeypatch.setattr(bot.poster, "publish", fake_publish)
    return SimpleNamespace(seen=seen, results=results)


def delivered(settings, calls):
    remix, message = priced(settings)
    tap(remix, message, "ok")
    tap(remix, message, "ok")
    return remix, message


def test_after_the_video_don_asks_and_publishes_nothing_until_the_tap(settings, calls, posts, tmp_path):
    remix, message = delivered(settings, calls)
    assert posts.seen == [] and "post it" in message.replies[-1] and message.markups[-1] is not None
    tap(remix, message, "ok")
    assert posts.seen == [tmp_path / "final_1080p.mp4"]
    assert "https://t/1" in message.replies[-1] and "https://i/1" in message.replies[-1]
    tap(remix, message, "ok")  # a second tap posts nothing
    assert len(posts.seen) == 1


def test_not_now_publishes_nothing(settings, calls, posts):
    remix, message = delivered(settings, calls)
    tap(remix, message, "no")
    assert posts.seen == [] and "Not posted" in message.replies[-1]


def test_a_stranger_cannot_tap_post(settings, calls, posts):
    remix, message = delivered(settings, calls)
    tap(remix, message, "ok", user_id=7)
    assert posts.seen == []


def test_without_a_buffer_key_don_does_not_ask(settings, calls):
    remix, message = delivered(settings, calls)
    assert not remix.pending


def test_a_demo_is_never_offered_for_posting(settings, posts, tmp_path, monkeypatch):
    settings.allowed_telegram_user_id = 42
    (tmp_path / "final_1080p.mp4").write_bytes(b"demo")
    monkeypatch.setattr(bot, "run_demo", lambda settings, progress, source_file=None, notes="":
                        tmp_path / "final_1080p.mp4")
    remix = bot.RemixBot(settings)
    asyncio.run(remix.demo(update_for(Message("/demo")), None))
    assert not remix.pending


def test_a_failed_network_gets_a_retry_button(settings, calls, posts):
    posts.results.insert(0, {"tiktok": {"status": "sent", "link": ""},
                             "instagram": {"status": "error", "error": "needs a creator account"}})
    remix, message = delivered(settings, calls)
    tap(remix, message, "ok")
    assert "needs a creator account" in message.replies[-1] and remix.pending
    tap(remix, message, "ok")
    assert len(posts.seen) == 2 and not remix.pending


def test_saying_post_it_only_brings_the_button_back(settings, calls, posts, monkeypatch):
    remix, message = delivered(settings, calls)
    tap(remix, message, "no")
    final = settings.jobs_dir / "job1" / "final_1080p.mp4"
    final.parent.mkdir(parents=True)
    final.write_bytes(b"mp4")
    asked = say(settings, remix, "post it", bot.Intent("post"), monkeypatch)
    assert posts.seen == [] and remix.pending
    tap(remix, asked, "ok")
    assert posts.seen == [final]


def test_post_it_with_no_finished_video_offers_nothing(settings, posts, monkeypatch):
    settings.allowed_telegram_user_id = 42
    remix = bot.RemixBot(settings)
    asked = say(settings, remix, "post it", bot.Intent("post"), monkeypatch)
    assert not remix.pending and asked.replies


def test_starting_another_run_drops_the_post_button(settings, calls, posts):
    remix, message = delivered(settings, calls)
    stale = next(iter(remix.pending))
    message.text = "/card job1 card_c_kinetic_pop"
    asyncio.run(remix.card(update_for(message), SimpleNamespace(args=["job1", "card_c_kinetic_pop"])))
    assert stale not in remix.pending
