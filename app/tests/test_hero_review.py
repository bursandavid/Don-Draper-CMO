import asyncio
from types import SimpleNamespace

import hero_review


def request(state, token="abc"):
    hero_review.write({"id": token, "files": [], "verdict": None}, state)


def test_a_tap_records_the_verdict_once(tmp_path):
    state = tmp_path / "review.json"
    request(state)
    assert hero_review.record("hero:ok:abc", state) == "accepted"
    assert hero_review.record("hero:no:abc", state) is None
    assert hero_review.read(state)["verdict"] == "accepted"


def test_an_old_button_changes_nothing(tmp_path):
    state = tmp_path / "review.json"
    request(state)
    assert hero_review.record("hero:ok:old", state) is None
    assert hero_review.read(state)["verdict"] is None


def test_only_the_owner_can_answer(tmp_path):
    state = tmp_path / "review.json"
    request(state)
    update = SimpleNamespace(callback_query=SimpleNamespace(data="hero:ok:abc"))
    asyncio.run(hero_review.handler(lambda u: False, state)(update, None))
    assert hero_review.read(state)["verdict"] is None
