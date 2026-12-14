"""Publishes a finished video to TikTok and Instagram through Buffer. Only a button tap in the bot calls
publish: docs/POSTING_DESIGN.md.

  python poster.py     check the connection, posting nothing
"""
from __future__ import annotations

import base64
import json
import sys
import time
from pathlib import Path

import httpx

from config import Settings, load_settings
from deliver import fit_for_telegram

API = "https://api.buffer.com"
UPLOADS = "https://uploads.buffer.com/uploads"
SERVICES = ("tiktok", "instagram")
MAX_UPLOAD = 100 * 1024 * 1024  # one request carries at most this
POLLS, POLL_S = 60, 10.0
RECORD = "posts.json"


class PostError(RuntimeError):
    """Nothing was published."""


def _reply(response: httpx.Response) -> dict:
    try:
        data = response.json()
    except ValueError:
        data = {}
    errors = data.get("errors") or ([data["error"]] if data.get("error") else [])
    if response.status_code >= 400 or errors:
        first = errors[0] if errors else f"HTTP {response.status_code}"
        raise PostError(f"Buffer said: {first.get('message', first) if isinstance(first, dict) else first}")
    return data


class _Buffer:
    def __init__(self, settings: Settings, transport=None):
        if not settings.buffer_api_key:
            raise PostError("BUFFER_API_KEY is not set in .env")
        self.http = httpx.Client(transport=transport, timeout=httpx.Timeout(60.0, write=600.0, read=600.0),
                                 headers={"Authorization": f"Bearer {settings.buffer_api_key}"})

    def ask(self, query: str, variables: dict | None = None) -> dict:
        return _reply(self.http.post(API, json={"query": query, "variables": variables or {}}))["data"]

    def organization(self) -> str:
        found = self.ask("query { account { organizations { id } } }")["account"]["organizations"]
        if not found:
            raise PostError("Your Buffer account has no organization yet. Open Buffer once, then try again.")
        return found[0]["id"]

    def channels(self, organization: str) -> tuple[dict, dict]:
        """(usable channel per service, why not for the others)"""
        listed = self.ask("query C($input: ChannelsInput!) { channels(input: $input) "
                          "{ id service name isDisconnected isLocked } }",
                          {"input": {"organizationId": organization}})["channels"]
        usable, problems = {}, {}
        for service in SERVICES:
            mine = [c for c in listed if c["service"] == service]
            working = [c for c in mine if not (c["isDisconnected"] or c["isLocked"])]
            if len(working) == 1:
                usable[service] = working[0]
            elif working:
                problems[service] = f"Buffer has {len(working)} {service} channels. Keep only the one to post to."
            else:
                problems[service] = (f"The {service} channel in Buffer needs reconnecting." if mine
                                     else f"No {service} channel is connected in Buffer.")
        return usable, problems

    def upload(self, video: Path, organization: str) -> str:
        def encoded(text: str) -> str:
            return base64.b64encode(text.encode()).decode()

        size = video.stat().st_size
        with open(video, "rb") as handle:
            data = _reply(self.http.post(UPLOADS, content=handle.read(), headers={
                "Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream",
                "Upload-Length": str(size),
                "Upload-Metadata": f"filename {encoded(video.name)},organizationId {encoded(organization)}"}))
        return data["id"]

    def create(self, post: dict) -> str:
        made = self.ask("mutation P($input: CreatePostInput!) { createPost(input: $input) "
                        "{ ... on PostActionSuccess { post { id } } ... on MutationError { message } } }",
                        {"input": post})["createPost"]
        if not made.get("post"):
            raise PostError(made.get("message") or "Buffer refused the post")
        return made["post"]["id"]

    def state(self, post_id: str) -> dict:
        return self.ask("query S($input: PostInput!) { post(input: $input) "
                        "{ status externalLink error { message } } }", {"input": {"id": post_id}})["post"]


def connected(settings: Settings, transport=None) -> dict:
    """Channel name per connected network. Publishes nothing."""
    buffer = _Buffer(settings, transport)
    usable, _ = buffer.channels(buffer.organization())
    return {service: channel["name"] for service, channel in usable.items()}


def _caption(settings: Settings) -> str:
    try:
        text = settings.post_caption_file.read_text("utf-8-sig").strip()
    except OSError:
        text = ""
    if not text:
        raise PostError(f"There is no caption: write it in {settings.post_caption_file.name}")
    return text


def _metadata(service: str, settings: Settings) -> dict:
    fields = {"isAiGenerated": settings.post_ai_label}
    if service == "instagram":
        fields = {"type": "reel", "shouldShareToFeed": True, **fields}
    return {service: fields}


def publish(settings: Settings, final: Path, progress=print, transport=None, sleep=time.sleep) -> dict:
    """Posts to each network once per job. Returns {service: {status, link | error}}; status is sent,
    sending, error (safe to retry) or unknown (it may be out: never retried)."""
    record = final.parent / RECORD
    try:
        done = json.loads(record.read_text("utf-8"))
    except (OSError, ValueError):
        done = {}

    def save(service: str, **entry):
        done[service] = entry
        record.write_text(json.dumps(done, indent=1), "utf-8")

    waiting = {s: done[s]["post_id"] for s in SERVICES
               if done.get(s, {}).get("status") in ("sending", "unknown") and done[s].get("post_id")}
    new = [s for s in SERVICES if done.get(s, {}).get("status") not in ("sent", "sending", "unknown")]
    if new or waiting:
        buffer = _Buffer(settings, transport)
    if new:
        text = _caption(settings)
        organization = buffer.organization()
        usable, problems = buffer.channels(organization)
        for service in new:
            if service not in usable:
                save(service, status="error", error=problems[service])
        ready = [s for s in new if s in usable]
        if ready:
            video = final if final.stat().st_size <= MAX_UPLOAD else fit_for_telegram(final)
            progress("uploading the video to Buffer")
            asset = buffer.upload(video, organization)
        for service in ready:
            progress(f"posting to {service}")
            save(service, status="unknown")  # written first: a crash here must not lead to a second post
            try:
                post_id = buffer.create({
                    "channelId": usable[service]["id"], "text": text, "mode": "shareNow",
                    "schedulingType": "automatic", "assets": [{"video": {"id": asset}}],
                    "metadata": _metadata(service, settings)})
            except PostError as exc:
                save(service, status="error", error=str(exc))
            except (httpx.HTTPError, KeyError, TypeError):
                pass  # no answer we can read: it stays unknown
            else:
                save(service, status="sending", post_id=post_id)
                waiting[service] = post_id
    for attempt in range(POLLS):
        for service, post_id in list(waiting.items()):
            try:
                state = buffer.state(post_id)
            except (PostError, httpx.HTTPError, KeyError, TypeError):
                continue  # asking again is harmless
            if state["status"] == "sent":
                save(service, status="sent", post_id=post_id, link=state.get("externalLink") or "")
                del waiting[service]
            elif state["status"] == "error":
                save(service, status="error",
                     error=(state.get("error") or {}).get("message") or "Buffer could not publish it")
                del waiting[service]
        if not waiting:
            break
        sleep(POLL_S)
    return {s: {k: v for k, v in done[s].items() if k != "post_id"} for s in SERVICES if s in done}


if __name__ == "__main__":
    try:
        found = connected(load_settings())
    except (PostError, httpx.HTTPError) as exc:
        sys.exit(str(exc))
    for service in SERVICES:
        print(f"{service}: {found.get(service, 'NOT connected')}")
