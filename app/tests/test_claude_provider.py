import json
import subprocess

import pytest

import llm
from config import load_settings
from schema import Plan, Shot


def plan():
    return Plan(job_id="j", source_url="u", shots=[Shot(index=1, start_s=0, end_s=2)])


def answer(text, is_error=False):
    events = [{"type": "system"}, {"type": "result", "is_error": is_error, "result": text}]
    return subprocess.CompletedProcess([], 0, "\n".join(json.dumps(e) for e in events), "")


def test_claude_is_used_when_no_other_key_is_set(monkeypatch):
    monkeypatch.setattr(llm.shutil, "which", lambda name: "claude.exe")
    assert llm.provider_for(load_settings(env_file=None, environ={})) == "claude"
    assert llm.provider_for(load_settings(env_file=None, environ={"GEMINI_API_KEY": "g"})) == "gemini"
    assert llm.provider_for(load_settings(env_file=None, environ={"LLM_PROVIDER": "none"})) == ""


def test_claude_gets_the_frames_and_no_tools(tmp_path, monkeypatch):
    from PIL import Image

    Image.new("RGB", (8, 8)).save(tmp_path / "f.jpg")
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["input"] = cmd, kw["input"]
        return answer('{"shots":[{"index":1,"keyframe_prompt":"k","motion_prompt":"m"}]}')

    monkeypatch.setattr(llm.shutil, "which", lambda name: "claude.exe")
    monkeypatch.setattr(llm.subprocess, "run", fake_run)
    data = llm.analyze(plan(), [tmp_path / "f.jpg"], load_settings(env_file=None, environ={}))
    assert data["shots"][0]["keyframe_prompt"] == "k"
    cmd = seen["cmd"]
    assert cmd[cmd.index("--tools") + 1] == "", "downloaded text must never reach an agent with tools"
    assert "--strict-mcp-config" in cmd and cmd[cmd.index("--setting-sources") + 1] == ""
    content = json.loads(seen["input"])["message"]["content"]
    assert [part["type"] for part in content] == ["text", "image"]


def test_a_signed_out_claude_says_what_to_do(monkeypatch):
    monkeypatch.setattr(llm.shutil, "which", lambda name: "claude.exe")
    monkeypatch.setattr(llm.subprocess, "run", lambda cmd, **kw: answer("Invalid API key", is_error=True))
    with pytest.raises(llm.LLMError, match="sign in"):
        llm.analyze(plan(), [], load_settings(env_file=None, environ={}))
