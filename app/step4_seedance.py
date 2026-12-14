"""Stage 4: one Revana video generation per shot (REVANA_SEEDANCE_MODEL, 720p unless overridden).

Money rules: every new generation is quoted first (free), the total has to fit
REVANA_MAX_COST_USD before anything is bought, and the idempotency key and
generation id are saved so a retry polls the same job instead of paying again.

API reference: https://revana.si/llms-full.txt
"""
from __future__ import annotations

import copy
import math
import time
from dataclasses import replace
from pathlib import Path

import httpx

import prompt_rules
from config import Settings
from schema import Charge, Generation, Plan, Shot
from util import ffmpeg, file_hash, fingerprint

MIN_SECONDS, MAX_SECONDS = 4, 30
# Revana documents that a first frame "cannot be combined with reference media",
# so auto mode gets a free quote for each shape and takes the cheapest accepted
# one that still uses the reference clip.
MODES = ("first_frame_video", "reference", "first_frame")


def is_motion_model(model: str) -> bool:
    """Motion transfer: the person in one picture performs the moves of one clip."""
    return prompt_rules.family(model) == "motion"


class RevanaError(RuntimeError):
    pass


class BudgetExceeded(RevanaError):
    pass


class Rejected(RevanaError):
    """4xx: the request was not accepted and nothing was charged."""


class Refused(Rejected):
    """422: this input shape is not supported."""


def prepare_reference(source: Path, target: Path, seconds: float) -> Path:
    """Reference clips must be at least 4s: hold the last frame of shorter shots."""
    if seconds >= MIN_SECONDS:
        return source
    ffmpeg("-i", source, "-vf", f"tpad=stop_mode=clone:stop_duration={MIN_SECONDS - seconds + 0.1:.2f}",
           "-t", str(MIN_SECONDS), "-an", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", target)
    return target


def build_input(mode: str, shot: Shot, image_url: str, video_url: str, settings: Settings) -> dict:
    if mode == "motion":  # length and shape follow the clip and the picture
        return {"prompt": shot.scene_prompt or shot.motion_prompt, "image_url": image_url, "video_url": video_url,
                "resolution": "720p", **settings.revana_extra_input}
    data = {"prompt": shot.motion_prompt, "resolution": "720p", "aspect_ratio": "9:16", "audio": False,
            "duration": min(MAX_SECONDS, max(MIN_SECONDS, math.ceil(shot.duration_s - 1e-6)))}
    if mode == "first_frame_video":
        data.update(image_url=image_url, video_urls=[video_url])
    elif mode == "reference":
        data.update(image_urls=[image_url], video_urls=[video_url])
        data["prompt"] = ("Start on the composition and character of @Image1 and follow the motion of @Video1. "
                          + shot.motion_prompt)
    elif mode == "first_frame":
        data.update(image_url=image_url)
    else:
        raise RevanaError(f"REVANA_INPUT_MODE must be auto or one of {MODES}, not '{mode}'")
    data["prompt"] = prompt_rules.finish(settings.revana_model, data["prompt"])
    data.update(settings.revana_extra_input)
    return data


class Client:
    def __init__(self, settings: Settings, transport=None, sleep=time.sleep):
        if not settings.revana_api_key:
            raise RevanaError("REVANA_API_KEY is not set in .env")
        self.settings, self.sleep = settings, sleep
        self.base = settings.revana_base_url.rstrip("/")
        self.auth = {"Authorization": f"Bearer {settings.revana_api_key}"}
        self.http = httpx.Client(timeout=300, transport=transport)

    def request(self, method: str, url: str, auth: bool = True, headers: dict | None = None, **kw) -> httpx.Response:
        """Retries network errors, 429 and 5xx. The same headers (and idempotency key) are resent."""
        url = url if url.startswith("http") else self.base + url
        headers = {**(self.auth if auth else {}), **(headers or {})}
        for attempt in range(1, 7):
            try:
                response = self.http.request(method, url, headers=headers, follow_redirects=True, **kw)
            except httpx.TransportError as exc:
                if attempt == 6:
                    raise RevanaError(f"network error talking to Revana: {exc}") from exc
                self.sleep(min(60, 2**attempt))
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 6:
                    break
                wait = response.headers.get("Retry-After", "")
                self.sleep(float(wait) if wait.replace(".", "", 1).isdigit() else min(60, 2**attempt))
                continue
            break
        if response.status_code >= 400:
            code = response.status_code
            error = Refused if code == 422 else Rejected if code < 500 and code not in (409, 429) else RevanaError
            raise error(f"Revana {method} {response.url.path} -> {response.status_code}: {response.text[:400]}")
        return response

    def upload(self, path: Path, content_type: str) -> str:
        ticket = self.request("POST", self.settings.revana_upload_endpoint, json={
            "content_type": content_type, "bytes": path.stat().st_size, "filename": path.name}).json()
        # the upload_url is pre-signed: never send our key to it
        self.request(ticket.get("upload_method", "PUT"), ticket["upload_url"], auth=False,
                     headers=ticket.get("upload_headers") or {}, content=path.read_bytes())
        return ticket["url"]

    def quote(self, payload: dict) -> float:
        body = self.request("POST", self.settings.revana_seedance_endpoint + "/quote", json=payload).json()
        if body.get("enough_credit") is False:
            raise RevanaError(f"Not enough Revana credit (available ${body.get('available_usd')})")
        return float(body["quoted_usd"])


def for_shot(client: Client, shot: Shot) -> Client:
    """The same connection, set to the shot's own model when it has one."""
    if not shot.model:
        return client
    other = copy.copy(client)
    other.settings = replace(client.settings, revana_model=shot.model)
    return other


def _pick_shape(client: Client, shot: Shot, image_url: str, video_url: str) -> tuple[str, dict, float]:
    settings = client.settings
    modes = MODES if settings.revana_input_mode == "auto" else (settings.revana_input_mode,)
    if is_motion_model(settings.revana_model):
        modes = ("motion",)
    refusal, offers = None, []
    for mode in modes:
        if mode == "first_frame" and offers:
            break  # it drops the reference clip: only a last resort
        payload = {"model": settings.revana_model,
                   "input": build_input(mode, shot, image_url, video_url, settings)}
        try:
            offers.append((mode, payload, client.quote(payload)))
        except Refused as exc:
            refusal = exc
    if not offers:
        raise RevanaError(f"shot {shot.index}: Revana refused every input shape: {refusal}")
    return min(offers, key=lambda offer: offer[2])  # ties keep the listed order


def committed_usd(plan: Plan) -> float:
    """Everything this job has bought or may have bought."""
    return sum(c.usd for c in plan.revana_charges)


def _check_cap(plan: Plan, planned: float, settings: Settings) -> None:
    total = committed_usd(plan) + planned
    if total > settings.revana_max_cost_usd + 1e-9:
        raise BudgetExceeded(f"This job would reach ${total:.2f}, over REVANA_MAX_COST_USD="
                             f"${settings.revana_max_cost_usd:.2f}. Nothing new was bought.")


def _charge(plan: Plan, key: str) -> Charge:
    return next(c for c in reversed(plan.revana_charges) if c.idempotency_key == key)


def _input_hash(shot: Shot, job_dir: Path) -> str:
    # deliberately no settings here: changing .env must never re-buy a finished shot (use --redo seedance)
    return fingerprint(shot.motion_prompt, shot.duration_s, file_hash(job_dir / shot.keyframe_path),
                       file_hash(job_dir / shot.ref_path))


def warn_cut_references(plan: Plan, settings: Settings, say) -> None:
    """Motion control wants one continuous shot: say so before anything is bought."""
    for shot in plan.shots:
        if shot.cuts_s and is_motion_model(shot.model or settings.revana_model):
            at = ", ".join(f"{t:g}s" for t in shot.cuts_s)
            say(f"warning: shot {shot.index} has cuts at {at}; motion control needs one continuous shot "
                f"and may return a shorter clip")


def generate_shots(plan: Plan, job_dir: Path, settings: Settings, save=lambda: None,
                   progress=lambda message: None, transport=None, sleep=time.sleep,
                   prepare_ref=prepare_reference, quote_only: bool = False) -> float:
    """Returns the price of the generations still to be bought."""
    client = Client(settings, transport, sleep)
    warn_cut_references(plan, settings, progress)
    pending: list[tuple[Shot, str]] = []
    for shot in plan.shots:
        digest = _input_hash(shot, job_dir)
        raw = f"shots/raw_{shot.index:02d}.mp4"
        if shot.generation.input_hash != digest and quote_only:
            pending.append((shot, raw))
            shot.generation = Generation(input_hash=digest)
            continue
        if shot.generation.input_hash != digest:
            shot.generation = Generation(input_hash=digest)
            (job_dir / raw).unlink(missing_ok=True)
        if (job_dir / raw).exists() and shot.generation.status == "succeeded":
            shot.raw_path = raw
        else:
            pending.append((shot, raw))

    # 1. quote everything that still has to be bought, then check the budget once
    orders: dict[int, tuple[dict, float]] = {}
    for shot, _ in pending:
        if shot.generation.generation_id or shot.generation.status == "submitting":
            continue  # already bought, or a purchase to resend as it was
        progress(f"quote shot {shot.index}/{len(plan.shots)}")
        image_url = client.upload(job_dir / shot.keyframe_path, "image/png")
        reference = prepare_ref(job_dir / shot.ref_path, job_dir / f"shots/ref_{shot.index:02d}_padded.mp4",
                                shot.duration_s)
        video_url = client.upload(Path(reference), "video/mp4")
        mode, payload, price = _pick_shape(for_shot(client, shot), shot, image_url, video_url)
        shot.generation.mode = mode
        orders[shot.index] = (payload, price)
    planned = sum(price for _, price in orders.values())
    if orders:
        progress(f"Revana quote: ${planned:.2f} for {len(orders)} shot(s)")
    if quote_only:
        return planned
    _check_cap(plan, planned, settings)

    # 2. buy, poll, download
    for shot, raw in pending:
        _run_one(client, plan, shot, shot.generation, job_dir / raw, orders.get(shot.index), save, progress)
        shot.raw_path = raw
        save()
    return planned


def _run_one(client: Client, plan: Plan, shot: Shot, gen: Generation, target: Path, order, save, progress,
             kind: str = "") -> None:
    """Buys (or resumes) one generation, video or image, and downloads it to target."""
    settings = client.settings
    tries = 0
    while True:
        if not gen.generation_id:
            if gen.status != "submitting":
                if order is None:
                    raise RevanaError(f"shot {shot.index}: no quote available")
                payload, price = order
                _check_cap(plan, price, settings)  # again: retries buy too
                gen.attempt = 1 + sum(c.shot == shot.index and c.input_hash == gen.input_hash
                                      for c in plan.revana_charges)
                tries += 1
                gen.idempotency_key = f"brand-{plan.job_id}-{kind}{shot.index}-{gen.input_hash}-{gen.attempt}"
                gen.request = {**payload, "max_cost_usd": price}
                gen.quoted_usd = price
                gen.status = "submitting"
                plan.revana_charges.append(Charge(shot=shot.index, input_hash=gen.input_hash,
                                                  idempotency_key=gen.idempotency_key, usd=price))
                save()
            try:
                # after a crash this resends the same body with the same key, so it cannot charge twice
                body = client.request("POST", settings.revana_seedance_endpoint,
                                      headers={"Idempotency-Key": gen.idempotency_key}, json=gen.request).json()
            except Rejected:
                _charge(plan, gen.idempotency_key).usd = 0
                gen.status = "rejected"
                save()
                raise
            gen.generation_id, gen.status = body["id"], body.get("status", "queued")
            save()

        deadline = time.time() + settings.revana_timeout_s
        while True:
            body = client.request("GET", f"{settings.revana_seedance_endpoint}/{gen.generation_id}").json()
            gen.status = body.get("status")
            if gen.status in ("succeeded", "failed"):
                break
            if time.time() > deadline:
                raise RevanaError(f"shot {shot.index}: still {gen.status} after {settings.revana_timeout_s}s; "
                                  f"run the job again to keep waiting")
            progress(f"shot {shot.index}: {gen.status}")
            client.sleep(settings.revana_poll_s)

        if gen.status == "succeeded":
            gen.cost_usd = body.get("cost_usd")
            if gen.cost_usd is not None:
                _charge(plan, gen.idempotency_key).usd = gen.cost_usd
            save()
            content = client.request("GET", f"{settings.revana_seedance_endpoint}/{gen.generation_id}/content")
            partial = target.with_suffix(".part")
            partial.write_bytes(content.content)
            partial.replace(target)
            return

        error = body.get("error") or {}
        reason = f"{error.get('code')}: {error.get('message')}"
        gen.generation_id = None
        _charge(plan, gen.idempotency_key).usd = 0  # Revana does not bill failed generations
        save()
        if not error.get("retryable") or tries >= settings.revana_max_attempts or order is None:
            gen.status = "failed"
            save()
            raise RevanaError(f"shot {shot.index} failed ({reason})")
        progress(f"shot {shot.index}: retrying after {reason}")
        client.sleep(settings.revana_poll_s)
