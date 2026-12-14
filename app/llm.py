"""Turns shots, transcript, UI profile and notes into per-shot prompts.

Uses Gemini or OpenAI over HTTP when a key is set, otherwise the Claude Code
program already signed in on this PC (no extra key). With none of those it
falls back to template prompts and says so in plan.warnings.
"""
from __future__ import annotations

import base64
import contextvars
import io
import json
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
from PIL import Image

import prompt_rules
from config import Settings
from notes import parse_notes
from schema import HUD_TYPES, Plan

DEFAULT_MODELS = {"gemini": "gemini-flash-latest", "openai": "gpt-4.1-mini", "claude": "sonnet"}
CARD_TEXT = ("headline", "subline")  # the button and waitlist line stay yours


class LLMError(RuntimeError):
    pass


def instructions(plan: Plan, model: str) -> str:
    ui = plan.brand_ui_profile
    keyframe_rules, motion_rules = prompt_rules.for_writer(model)
    shots = [{"index": s.index, "seconds": s.duration_s, "speech": s.transcript_text} for s in plan.shots]
    return f"""You plan a vertical 9:16 remix of a short video as an advert for MyBrand, an AI fitness coach app.
One frame per shot is attached, in shot order.

Brand look: {ui.style_notes} Colours: {json.dumps(ui.colors)}.
Creative notes from the user (follow them exactly): {plan.plain_text_notes or "none"}
Shots: {json.dumps(shots)}

For every shot write:
- keyframe_prompt: a still image prompt for the first frame. Same framing, pose and camera angle as the frame,
  but with an original fictional character (never a real, identifiable person), no logos, watermarks,
  captions or on-screen text. Include the brand colour mood.
  If a second person is in the frame, call them the coach. Never mention a coach otherwise.
{keyframe_rules}
- motion_prompt: how the subject and camera move during the shot, matching the reference clip.
{motion_rules}
- keep_boxes: the video is remade exactly, only characters and branding change. List the teaching graphics that
  must be copied unchanged (muscle labels, diagrams, inset pictures) as [x, y, width, height], fractions of the
  frame, one box per graphic, with a small margin. Never logos, handles, watermarks or a brand's captions.
- inset_boxes: for any zoomed-in picture of the character (for example a muscle close-up), the square of that
  picture only, inside its corner marks, same [x, y, width, height] form.
- hud_overlay_type: one of {", ".join(HUD_TYPES)}. Use "none" unless the creative notes ask for on-screen text.
- hud_text: at most 6 words, empty when the type is "none". No claims about results, prices or free access.

Answer with JSON only:
{{"shots":[{{"index":1,"keyframe_prompt":"","motion_prompt":"","keep_boxes":[],"inset_boxes":[],"hud_overlay_type":"none","hud_text":""}}],
"brand_card":{{"headline":"","subline":""}}}}"""


def _jpeg(path: Path, size: int = 768) -> str:
    with Image.open(path) as image:
        image = image.convert("RGB")
        image.thumbnail((size, size))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=80)
    return base64.b64encode(buffer.getvalue()).decode()


def parse_llm_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        raise LLMError("the model did not return JSON")
    try:
        return json.loads(match.group(0))
    except ValueError as exc:
        raise LLMError(f"the model returned broken JSON: {exc}") from exc


def fallback_analysis(plan: Plan) -> dict:
    extra = f" Direction from the creator: {plan.plain_text_notes}." if plan.plain_text_notes else ""
    accent = plan.brand_ui_profile.colors.get("accent", "#BFE6FF")
    shots = []
    for shot in plan.shots:
        spoken = f" Spoken line: {shot.transcript_text}." if shot.transcript_text else ""
        shots.append({
            "index": shot.index,
            "keyframe_prompt": (f"Photorealistic vertical 9:16 fitness scene matching the reference framing and pose, "
                                f"original fictional athlete, deep navy gym with soft {accent} rim light, "
                                f"no text, no logos.{extra}"),
            "motion_prompt": f"Natural athletic movement that follows the reference clip, steady camera.{spoken}{extra}",
            "hud_overlay_type": "none",
            "hud_text": "",
        })
    return {"shots": shots, "brand_card": {}}


def _boxes(raw) -> list[tuple[float, float, float, float]]:
    """Only boxes that lie inside the frame and are not most of it (that would undo the rebrand)."""
    boxes = []
    for box in raw if isinstance(raw, list) else []:
        if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box)):
            continue
        x, y, w, h = map(float, box)
        if x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= 1 and y + h <= 1 and w * h <= 0.25:
            boxes.append((x, y, w, h))
    return boxes


def apply_analysis(plan: Plan, data: dict) -> None:
    """Copies model output into the plan, filling gaps from the fallback."""
    items = data.get("shots")
    by_index = {int(str(s["index"])): s for s in (items if isinstance(items, list) else [])
                if isinstance(s, dict) and str(s.get("index")).isdigit()}
    card = data.get("brand_card") if isinstance(data.get("brand_card"), dict) else {}
    spare = {s["index"]: s for s in fallback_analysis(plan)["shots"]}
    for shot in plan.shots:
        item = by_index.get(shot.index) or spare[shot.index]
        shot.keyframe_prompt = str(item.get("keyframe_prompt") or spare[shot.index]["keyframe_prompt"])
        shot.motion_prompt = str(item.get("motion_prompt") or spare[shot.index]["motion_prompt"])
        kind = item.get("hud_overlay_type")
        shot.hud_overlay_type = kind if kind in HUD_TYPES else "none"
        shot.hud_text = str(item.get("hud_text") or "")[:80]
        shot.keep_boxes = _boxes(item.get("keep_boxes"))
        shot.inset_boxes = _boxes(item.get("inset_boxes"))
    for key in CARD_TEXT:
        value = str(card.get(key) or "").strip()
        if value:
            setattr(plan.brand_card, key, value[:80])


def provider_for(settings: Settings) -> str:
    if settings.llm_provider:
        return "" if settings.llm_provider == "none" else settings.llm_provider
    if settings.gemini_api_key:
        return "gemini"
    if settings.openai_api_key:
        return "openai"
    return "claude" if shutil.which(settings.claude_bin) else ""


_video: contextvars.ContextVar[str] = contextvars.ContextVar("video", default="")


@contextmanager
def for_video(job_id: str):
    """Claude calls made inside count against this video's cap."""
    token = _video.set(job_id)
    try:
        yield
    finally:
        _video.reset(token)


def _ledger(settings: Settings) -> Path:
    return settings.jobs_dir / "claude_usage.jsonl"


def used(settings: Settings, job_id: str) -> dict:
    path, calls, tokens = _ledger(settings), 0, 0
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            entry = json.loads(line)
            if entry.get("video") == job_id:
                calls, tokens = calls + 1, tokens + entry.get("tokens", 0)
    return {"calls": calls, "tokens": tokens}


def _record(settings: Settings, model: str, usage: dict) -> None:
    tokens = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                             "cache_read_input_tokens", "output_tokens"))
    path = _ledger(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"video": _video.get(), "model": model, "tokens": tokens}) + "\n")


def _ask_claude(prompt: str, frames: list[Path], model: str, settings: Settings, size: int = 768,
                effort: str = "") -> str:
    """One headless Claude Code call. It gets no tools, MCP servers or project settings:
    the prompt holds speech from a downloaded video, which must not be able to do anything."""
    cap, video = settings.don_claude_tokens_per_video, _video.get()
    if cap and video and used(settings, video)["tokens"] >= cap:
        raise LLMError(f"this video reached its Claude cap of {cap:,} tokens (DON_CLAUDE_TOKENS_PER_VIDEO)")
    binary = shutil.which(settings.claude_bin)
    if not binary:
        raise LLMError(f"'{settings.claude_bin}' was not found (CLAUDE_BIN)")
    content = [{"type": "text", "text": prompt}]
    content += [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _jpeg(f, size)}}
                for f in frames]
    command = [binary, "-p", "--model", model, "--input-format", "stream-json", "--output-format", "stream-json",
               "--verbose", "--tools", "", "--strict-mcp-config", "--setting-sources", "",
               "--disable-slash-commands", "--no-session-persistence",
               "--system-prompt", "You write prompts for a video tool. Reply with JSON only."]
    if effort:
        command += ["--effort", effort]
    try:
        with tempfile.TemporaryDirectory() as empty:
            done = subprocess.run(command, input=json.dumps({"type": "user", "message": {
                "role": "user", "content": content}}) + "\n", capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=300, cwd=empty)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LLMError(f"Claude did not answer: {exc}") from exc
    result = {}
    for line in done.stdout.splitlines():
        if line.startswith("{") and '"result"' in line:
            event = json.loads(line)
            result = event if event.get("type") == "result" else result
    _record(settings, model, result.get("usage") or {})
    if done.returncode or result.get("is_error") or not result.get("result"):
        detail = (result.get("result") or done.stderr or "no reply").strip()[:300]
        raise LLMError(f"Claude failed: {detail}. Run `claude` in a terminal once and sign in, then retry.")
    return result["result"]


def _post(client: httpx.Client, url: str, sleep, **kw) -> httpx.Response:
    for attempt in range(1, 4):
        try:
            response = client.post(url, **kw)
        except httpx.TransportError as exc:
            if attempt == 3:
                raise LLMError(f"could not reach the model: {exc}") from exc
        else:
            if response.status_code != 429 and response.status_code < 500 or attempt == 3:
                return response
        sleep(5 * attempt)


def analyze(plan: Plan, frames: list[Path], settings: Settings,
            transport: httpx.BaseTransport | None = None, sleep=time.sleep) -> dict:
    provider = provider_for(settings)
    if not provider:
        plan.warnings.append("No AI used for prompts (none set up, or switched off): used template prompts")
        return fallback_analysis(plan)
    model = settings.llm_model or DEFAULT_MODELS.get(provider, "")
    prompt = instructions(plan, settings.revana_model)
    if provider == "claude":
        return parse_llm_json(_ask_claude(prompt, frames, model, settings))
    with httpx.Client(timeout=180, transport=transport) as client:
        if provider == "gemini":
            parts = [{"text": prompt}]
            parts += [{"inline_data": {"mime_type": "image/jpeg", "data": _jpeg(f)}} for f in frames]
            response = _post(
                client, f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                sleep,
                headers={"x-goog-api-key": settings.gemini_api_key},
                json={"contents": [{"parts": parts}],
                      "generationConfig": {"responseMimeType": "application/json"}})
        elif provider == "openai":
            content = [{"type": "text", "text": prompt}]
            content += [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_jpeg(f)}"}}
                        for f in frames]
            response = _post(
                client, "https://api.openai.com/v1/chat/completions", sleep,
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json={"model": model, "messages": [{"role": "user", "content": content}],
                      "response_format": {"type": "json_object"}})
        else:
            raise LLMError(f"LLM_PROVIDER must be claude, gemini, openai or none, not '{provider}'")
    if response.status_code != 200:
        raise LLMError(f"{provider} returned {response.status_code}: {response.text[:400]}")
    body = response.json()
    try:
        if provider == "gemini":
            text = "".join(p.get("text", "") for p in body["candidates"][0]["content"]["parts"])
        else:
            text = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"unexpected {provider} response: {json.dumps(body)[:400]}") from exc
    return parse_llm_json(text)


MARKS_PROMPT = """These are frames of one video of our own fictional athlete. The last image is our logo.
The video model sometimes copies another brand's logo from the reference footage onto the athlete.
List every logo, emblem, skull, wordmark or print on the athlete's clothing or shoes that is NOT our logo.
Ignore our own logo, the muscle labels and pictures at the top, and parts of the machine.
Answer with JSON only: {"boxes":[[x,y,width,height]]} as fractions of a video frame, one box per mark,
covering where it sits in all the frames. Use {"boxes":[]} if there is none."""


def find_marks(frames: list[Path], logo: Path | None, settings: Settings) -> list | None:
    """Where foreign logos sit on the generated athlete, as boxes (fractions); None if no AI can look."""
    if provider_for(settings) != "claude":
        return None
    images = [*frames, logo] if logo else list(frames)
    data = parse_llm_json(_ask_claude(MARKS_PROMPT, images, settings.llm_model or DEFAULT_MODELS["claude"],
                                      settings, 1024))
    found = []
    for x, y, w, h in _boxes(data.get("boxes")):
        if w * h > 0.03:  # a logo is small; a large box would paint out the athlete
            continue
        left, top = max(0.0, x - 0.35 * w), max(0.0, y - 0.35 * h)
        found.append((round(left, 4), round(top, 4), round(min(1.0, x + 1.35 * w) - left, 4),
                      round(min(1.0, y + 1.35 * h) - top, 4)))
    return found
