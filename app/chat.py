"""Plain words to one of Don's actions. Nothing here can spend or publish: that takes a button tap."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

import advisor
import llm
import voice
from config import Settings
from step1_ingest import check_url

ACTIONS = ("make", "redo_still", "redo_video", "set_model", "cancel", "demo", "card", "post", "status",
           "remember",
           "help", "chat")
LINK = re.compile(r"https?://\S+")


@dataclass
class Intent:
    action: str = "chat"
    url: str = ""
    notes: str = ""
    shot: int = 0
    change: str = ""
    model: str = ""
    card_style: str = ""
    reply: str = ""


def _ask(prompt: str, frames: list, model: str, settings: Settings) -> str:
    return llm._ask_claude(prompt, frames, model, settings, effort="low")


def _link(text: str) -> str:
    for found in LINK.findall(text):
        try:
            return check_url(found.rstrip(".,);"))
        except ValueError:
            continue
    return ""


OBVIOUS = {"cancel": "cancel", "stop": "cancel", "help": "help", "demo": "demo"}


def interpret(text: str, context: dict, settings: Settings, ask=None) -> Intent:
    said_alone = text.strip()
    if said_alone.lower() in OBVIOUS:
        return Intent(OBVIOUS[said_alone.lower()])
    if LINK.fullmatch(said_alone) and _link(said_alone):
        return Intent("make", url=_link(said_alone))
    prompt = f"""You are Don Draper, CMO, a Telegram assistant that remakes short fitness videos.
{voice.STYLE}
The user's brief:
{advisor.brief()}
What you know about their taste:
{advisor.taste(settings)}
Where things stand: {json.dumps(context)}
Video models you can use: {json.dumps(advisor.CANDIDATES)}

The user says: {json.dumps(text)}

Answer with JSON only:
{{"action":"", "url":"", "notes":"", "shot":0, "change":"", "model":"", "card_style":"", "reply":""}}
action is one of: {", ".join(ACTIONS)}.
- make: they give a TikTok or Reel link. notes: their creative wishes, else empty.
- redo_still / redo_video: they want one shot's picture / clip done again. change: what to fix, as an instruction.
- set_model: they ask for a certain model on a shot (shot 0 means every shot).
- post: they want the finished video put on TikTok and Instagram.
- remember: they tell you a preference or a verdict on a result. notes: that preference in one sentence.
- chat: anything else; answer in reply.
You cannot buy or publish anything. If they say to buy or approve, use chat and tell them to tap the button.
reply: what you say to them, in your voice, at most 40 words. Never invent a price or a result. You cannot watch videos, so never say you will check or flag one. Nothing is
redone or bought by itself, so never say something will be: every purchase waits for their tap."""
    try:
        data = llm.parse_llm_json((ask or _ask)(prompt, [], settings.don_chat_model, settings))
    except Exception:
        link = _link(text)
        return Intent("make", url=link) if link else Intent(reply=voice.NO_BRAIN)

    def said(key):
        return str(data.get(key) or "").strip()

    action = said("action") if said("action") in ACTIONS else "chat"
    intent = Intent(action, said("url"), said("notes"), 0, said("change"), said("model"), said("card_style"),
                    said("reply"))
    try:
        intent.shot = int(data.get("shot") or 0)
    except (TypeError, ValueError):
        intent.shot = 0
    if intent.model not in advisor.CANDIDATES:
        intent.model = ""
    if action == "post":
        intent.reply = ""  # the button says it all; nothing is out until it is tapped
    if action == "make":
        link = _link(text)  # only a link the user really sent
        if not link:
            return Intent(reply=intent.reply or voice.BAD_LINK)
        intent.url = link
    if action in ("redo_still", "redo_video"):
        shots = context.get("shots", 0)
        if not 1 <= intent.shot <= shots:
            return Intent(reply=voice.no_such_shot(intent.shot, shots))
    return intent
