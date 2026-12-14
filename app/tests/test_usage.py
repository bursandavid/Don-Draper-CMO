"""Claude usage: what a video costs in tokens, a hard cap, and no paying twice for one answer."""
import json
import subprocess
from types import SimpleNamespace

import pytest

import advisor
import chat
import llm
from schema import load_plan
from test_don import job, pick_for, prices, KLING  # noqa: F401  (job is a fixture)


@pytest.fixture
def fake_claude(monkeypatch):
    commands = []

    def run(command, **kw):
        commands.append(command)
        event = {"type": "result", "result": '{"ok":1}',
                 "usage": {"input_tokens": 100, "cache_creation_input_tokens": 900, "output_tokens": 50}}
        return SimpleNamespace(returncode=0, stdout=json.dumps(event), stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(llm.shutil, "which", lambda name: "claude")
    return commands


def test_each_call_is_counted_against_its_video(settings, fake_claude):
    with llm.for_video("job1"):
        llm._ask_claude("hi", [], "sonnet", settings)
        llm._ask_claude("hi", [], "sonnet", settings, effort="low")
    llm._ask_claude("chat", [], "sonnet", settings)
    assert llm.used(settings, "job1") == {"calls": 2, "tokens": 2100}
    assert fake_claude[1][-2:] == ["--effort", "low"]


def test_a_video_cannot_go_past_its_cap(settings, fake_claude):
    settings.don_claude_tokens_per_video = 2000
    with llm.for_video("job1"):
        llm._ask_claude("one", [], "sonnet", settings)
        llm._ask_claude("two", [], "sonnet", settings)
        with pytest.raises(llm.LLMError, match="cap"):
            llm._ask_claude("three", [], "sonnet", settings)
    assert len(fake_claude) == 2
    with llm.for_video("job2"):  # the next video starts fresh
        llm._ask_claude("one", [], "sonnet", settings)


def test_the_same_advice_is_not_asked_twice(job):
    settings, job_dir = job
    asked = []

    def ask(*a):
        asked.append(1)
        return json.dumps({"shots": [pick_for(1, KLING), pick_for(2, KLING)]})

    plan = load_plan(job_dir / "plan.json")
    first = advisor.recommend(plan, job_dir, settings, prices(), ask=ask)
    assert advisor.recommend(plan, job_dir, settings, prices(), ask=ask) == first and len(asked) == 1
    advisor.remember(settings, "no more Kling")  # new taste: worth asking again
    advisor.recommend(plan, job_dir, settings, prices(), ask=ask)
    assert len(asked) == 2


@pytest.mark.parametrize("text,action", [("https://vm.tiktok.com/abc", "make"), ("cancel", "cancel"),
                                         ("Help", "help"), ("demo", "demo")])
def test_the_obvious_needs_no_ai(settings, text, action):
    def never(*a):
        raise AssertionError("asked the AI")

    assert chat.interpret(text, {}, settings, ask=never).action == action
