"""Private Telegram front end: Don. Talk to him in plain words, or use the commands.

  /make <url> | <optional notes>     price, then stills on a tap, then the video on a second tap
  /card <job_id> <style>             swap only the Download MyBrand card
  /demo                              free rehearsal: sends a sample video, buys nothing
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import secrets
import sys
from pathlib import Path

import hero_review
import llm
import poster
import voice
from advisor import Pick, remember
from chat import Intent, interpret
from config import Settings, load_settings
from deliver import fit_for_telegram, video_options
from demo import run_demo
from edits import (Offer, apply_picks, quote_still, redo_clip, redo_still, shot_count, spent_on, stills_of,
                   video_offer)
from run import run_pipeline
from schema import CARD_STYLES
from step1_ingest import check_url
from step5_upscale_qa import FINAL_NAME
from util import JobBusy, job_lock

LOCK_DIR = Path(__file__).resolve().parent / "logs"
ALREADY_RUNNING = 3

def parse_make(text: str) -> tuple[str, str]:
    parts = (text or "").split(maxsplit=1)
    body = parts[1] if len(parts) > 1 else ""
    url, _, notes = body.partition("|")
    url = url.strip()
    if not url:
        raise ValueError("Send: /make <link> | optional notes")
    return url, notes.strip()


def is_allowed(user_id: int | None, chat_type: str, allowed: int | None) -> bool:
    return allowed is not None and user_id == allowed and chat_type == "private"


def keyboard(token: str, rows: list[tuple[str, str]]):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=f"{choice}:{token}")]
                                 for label, choice in rows])


def _quote_still(settings, progress, job_id, shot, change):
    return quote_still(settings, job_id, shot, change)


def _redo_still(settings, progress, shot, change, **job):
    redo_still(settings, job["job_id"], shot, change)
    return run_pipeline(settings, progress=progress, until="keyframes", **job)


def _video(settings, progress, offer, mine, redo, **job):
    apply_picks(settings, job["job_id"], offer.picks, mine)
    if redo:
        shot, change = redo
        model = next((p.model for p in offer.picks if p.shot == shot), "") if mine else ""
        redo_clip(settings, job["job_id"], shot, change, model)
    return run_pipeline(settings, progress=progress, **job)


class RemixBot:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.lock = asyncio.Lock()  # one job at a time: one browser profile, one GPU
        self.pending: dict[str, dict] = {}  # the one offer waiting for a tap; forgotten on restart
        self.history: list[str] = []
        self.state_file = settings.jobs_dir / "don_state.json"
        try:
            self.current: dict = json.loads(self.state_file.read_text("utf-8"))
        except (OSError, ValueError):
            self.current = {}

    def allowed(self, update) -> bool:
        user, chat = update.effective_user, update.effective_chat
        return bool(user and chat) and is_allowed(user.id, chat.type, self.settings.allowed_telegram_user_id)

    async def help(self, update, context):
        if self.allowed(update):
            await update.effective_message.reply_text(voice.HELP)

    async def make(self, update, context):
        if not self.allowed(update):
            return
        try:
            url, notes = parse_make(update.effective_message.text)
            check_url(url)
        except ValueError as exc:
            await update.effective_message.reply_text(f"{exc}\n\n{voice.HELP}")
            return
        await self.ask_price(update.effective_message, url, notes)

    def remember_job(self, job_id: str, url: str, notes: str):
        self.current = {"job_id": job_id, "url": url, "notes": notes}
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(self.current), "utf-8")

    async def offer(self, message, text: str, rows: list[tuple[str, str]], **pending):
        """Only the newest price can be tapped."""
        token = secrets.token_hex(8)
        self.pending.clear()
        self.pending[token] = pending
        await message.reply_text(text, reply_markup=keyboard(token, rows))

    def over(self, total: float) -> bool:
        limit = self.settings.revana_max_cost_usd  # 0 means locked: only what is tapped is bought
        return limit > 0 and total > limit + 1e-9

    def capped(self, total: float) -> Settings:
        """The approved price is the ceiling: if anything costs more by then, the run stops."""
        return dataclasses.replace(self.settings, revana_max_cost_usd=total + 1e-6)

    async def ask_price(self, message, url: str, notes: str):
        quote: dict = {}
        plan_path = await self.work(message, run_pipeline, self.settings, url=url, notes=notes, quote_only=True,
                                    on_quote=lambda images, video, spent: quote.update(
                                        images=images, video=video, spent=spent))
        if plan_path is None:
            return
        job_id = plan_path.parent.name
        self.remember_job(job_id, url, notes)
        images, video, spent = quote["images"], quote["video"], quote["spent"]
        text = voice.stills_price(images, video, spent, self.settings.revana_model)
        if self.over(spent + images + video):
            await message.reply_text(voice.over_limit(text, spent + images + video,
                                                      self.settings.revana_max_cost_usd))
            return
        await self.offer(message, text, [(f"Make stills (${images:.2f})", "ok"), ("Cancel", "no")],
                         stage="stills", ceiling=spent + images, job=dict(self.current))

    async def show_stills(self, message, job_id: str, only: int = 0):
        for index, path in await asyncio.to_thread(stills_of, self.settings, job_id):
            if only in (0, index):
                with open(path, "rb") as handle:
                    await message.reply_photo(handle, caption=f"Shot {index}")

    async def offer_video(self, message, job: dict, shot: int = 0, change: str = "", model: str = ""):
        offer = await self.work(message, video_offer, self.settings, job_id=job["job_id"], shot=shot)
        if offer is None:
            return
        if model:
            self.use_model(offer, model, shot)
        await self.show_video(message, job, offer, (shot, change) if shot else None)

    def use_model(self, offer: Offer, model: str, shot: int) -> list[int]:
        changed = []
        for pick in offer.picks:
            if shot in (0, pick.shot):
                pick.model, pick.reason, pick.scene_prompt = model, "Your choice.", ""
                pick.usd = offer.prices.get(pick.shot, {}).get(model, pick.usd)
                changed.append(pick.shot)
        return changed

    async def show_video(self, message, job: dict, offer: Offer, redo):
        mine = sum(p.usd for p in offer.picks)
        usual = sum(p.default_usd for p in offer.picks)
        rows = []
        if not self.over(offer.spent + mine):
            rows.append((f"My picks (${mine:.2f})" if offer.picks else "Put it together (free)", "ok"))
        differs = any(p.model != self.settings.revana_model for p in offer.picks)
        if differs and not self.over(offer.spent + usual):
            rows.append((f"All {self.settings.revana_model} (${usual:.2f})", "def"))
        text = voice.video_price(offer.picks, self.settings.revana_model)
        if not rows:
            await message.reply_text(voice.over_limit(text, offer.spent + mine,
                                                      self.settings.revana_max_cost_usd))
            return
        await self.offer(message, text, [*rows, ("Cancel", "no")], stage="video", offer=offer, redo=redo,
                         job=job)

    async def answer(self, update, context):
        if not self.allowed(update):
            return
        query = update.callback_query
        await query.answer()
        choice, _, token = query.data.partition(":")
        waiting = self.pending.pop(token, None)  # popped first, so a double tap cannot buy twice
        await query.edit_message_reply_markup(reply_markup=None)
        message = update.effective_message
        if waiting is None:
            await message.reply_text(voice.EXPIRED)
        elif choice not in ("ok", "def"):
            await message.reply_text(voice.NOT_POSTED if waiting["stage"] == "post" else voice.CANCELLED)
        elif waiting["stage"] == "post":
            await self.publish(message, waiting["final"])
        elif waiting["stage"] == "video":
            offer, mine = waiting["offer"], choice == "ok"
            total = offer.spent + sum(p.usd if mine else p.default_usd for p in offer.picks)
            await self.run_job(update, runner=_video, settings=self.capped(total), offer=offer, mine=mine,
                               redo=waiting["redo"], **waiting["job"])
            spent = await asyncio.to_thread(llm.used, self.settings, waiting["job"]["job_id"])
            if spent["calls"]:
                await message.reply_text(voice.claude_cost(**spent))
        else:  # stills, the first time or one again
            job, only = waiting["job"], waiting.get("shot", 0)
            runner = _redo_still if only else run_pipeline
            extra = {"shot": only, "change": waiting["change"]} if only else {"until": "keyframes"}
            done = await self.work(message, runner, self.capped(waiting["ceiling"]), **job, **extra)
            if done is None:
                return
            await self.show_stills(message, job["job_id"], only)
            await message.reply_text(voice.LOOK)
            await self.offer_video(message, job)

    async def talk(self, update, context):
        """Plain words. The most they can do is put a price with a button in front of you."""
        if not self.allowed(update):
            return
        message = update.effective_message
        waiting = next(iter(self.pending.values()), None)
        known = {"waiting_for_a_tap_on": waiting["stage"] if waiting else None, "recent": self.history[-6:],
                 "shots": 0}
        if self.current:
            try:
                known["shots"] = await asyncio.to_thread(shot_count, self.settings, self.current["job_id"])
            except ValueError:
                pass
        intent = await asyncio.to_thread(interpret, message.text, known, self.settings)
        self.history = [*self.history, f"user: {message.text}"[:300], f"don: {intent.reply}"[:300]][-6:]
        if intent.reply:
            await message.reply_text(intent.reply)
        try:
            await self.act(update, message, intent, waiting)
        except Exception as exc:
            logging.exception("could not act on a message")
            await message.reply_text(voice.failed(str(exc)[:1500]))

    async def act(self, update, message, intent: Intent, waiting):
        job = dict(self.current)
        if intent.action == "make":
            await self.ask_price(message, intent.url, intent.notes)
        elif intent.action in ("redo_still", "redo_video", "card", "set_model") and not job:
            await message.reply_text(voice.NO_JOB)
        elif intent.action == "redo_still":
            price = await self.work(message, _quote_still, self.settings, job_id=job["job_id"],
                                    shot=intent.shot, change=intent.change)
            if price is None:
                return
            plan_spent = await asyncio.to_thread(spent_on, self.settings, job["job_id"])
            text = voice.still_price(intent.shot, price, intent.change)
            if self.over(plan_spent + price):
                await message.reply_text(voice.over_limit(text, plan_spent + price,
                                                          self.settings.revana_max_cost_usd))
                return
            await self.offer(message, text, [(f"New still (${price:.2f})", "ok"), ("Cancel", "no")],
                             stage="redo_still", ceiling=plan_spent + price, shot=intent.shot,
                             change=intent.change, job=job)
        elif intent.action == "redo_video":
            await self.offer_video(message, job, intent.shot, intent.change, intent.model)
        elif intent.action == "set_model" and intent.model:
            if not waiting or waiting["stage"] != "video":
                await message.reply_text("Let me price the video first, then tell me the model.")
                return
            for shot in self.use_model(waiting["offer"], intent.model, intent.shot):
                if intent.model.endswith("-motion-control"):
                    await message.reply_text(voice.cannot_follow(shot))
            await self.show_video(message, waiting["job"], waiting["offer"], waiting["redo"])
        elif intent.action == "cancel":
            self.pending.clear()
            if not intent.reply:
                await message.reply_text(voice.CANCELLED)
        elif intent.action == "remember" and intent.notes:
            await asyncio.to_thread(remember, self.settings, intent.notes)
        elif intent.action == "post":
            final = self.settings.jobs_dir / job.get("job_id", "") / FINAL_NAME
            if not self.settings.buffer_api_key:
                await message.reply_text(voice.NOT_CONNECTED)
            elif not job or not final.is_file():
                await message.reply_text(voice.NOTHING_TO_POST)
            else:
                await self.offer_post(message, final)
        elif intent.action == "demo":
            await self.demo(update, None)
        elif intent.action == "card" and intent.card_style in CARD_STYLES:
            await self.run_job(update, job_id=job["job_id"], card_style=intent.card_style, card_only=True)
        elif intent.action == "help":
            await message.reply_text(voice.HELP)

    async def card(self, update, context):
        if not self.allowed(update):
            return
        args = context.args or []
        if len(args) != 2 or args[1] not in CARD_STYLES or not args[0].replace("-", "").isalnum():
            await update.effective_message.reply_text(voice.HELP)
            return
        await self.run_job(update, job_id=args[0], card_style=args[1], card_only=True)

    async def demo(self, update, context):
        if self.allowed(update):
            await self.run_job(update, runner=run_demo, caption=voice.DEMO, postable=False)

    async def offer_post(self, message, final: Path, text: str = voice.POST_IT, label: str = "Post"):
        await self.offer(message, text, [(label, "ok"), ("Not now", "no")], stage="post", final=final)

    async def publish(self, message, final: Path):
        """Only ever reached from a tap on the button."""
        results = await self.work(message, poster.publish, self.settings, final=final)
        if results is None:
            return
        text = voice.posted(results)
        states = {result["status"] for result in results.values()}
        if "error" in states:
            await self.offer_post(message, final, text, "Try again")
        elif "sending" in states:
            await self.offer_post(message, final, text, "Check again")
        else:
            await message.reply_text(text)

    async def run_job(self, update, runner=None, caption=None, settings=None, postable=True, **job):
        message = update.effective_message
        self.pending.clear()  # the file a Post button points at may be about to change
        final = await self.work(message, runner or run_pipeline, settings or self.settings, **job)
        if final is None:
            return
        try:
            video = await asyncio.to_thread(fit_for_telegram, final)
            with open(video, "rb") as handle:
                await message.reply_video(handle, **video_options(final, caption or f"{voice.DELIVERED}\nJob {final.parent.name}"))
        except Exception as exc:
            logging.exception("sending the video failed")
            await message.reply_text(voice.failed(str(exc)[:1500]))
            return
        if postable and self.settings.buffer_api_key:
            await self.offer_post(message, final)

    async def work(self, message, func, settings, **job):
        """Runs a pipeline call with a live status message. None means it failed and said so."""
        status = await message.reply_text(voice.QUEUED if self.lock.locked() else voice.STARTING)
        async with self.lock:
            loop = asyncio.get_running_loop()
            lines: list[str] = []
            changed = asyncio.Event()

            def progress(text: str):  # called from the worker thread
                loop.call_soon_threadsafe(lambda: (lines.append(text), changed.set()))

            async def report():
                while True:
                    await changed.wait()
                    changed.clear()
                    try:
                        await status.edit_text("\n".join(lines[-8:]))
                    except Exception:
                        logging.debug("status edit failed", exc_info=True)
                    await asyncio.sleep(2)

            reporter = asyncio.create_task(report())
            try:
                return await asyncio.to_thread(func, settings, progress=progress, **job)
            except Exception as exc:
                logging.exception("job failed")
                await message.reply_text(voice.failed(str(exc)[:1500]))
                return None
            finally:
                reporter.cancel()


def main() -> int:
    from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

    settings = load_settings()
    if not settings.telegram_bot_token or settings.allowed_telegram_user_id is None:
        print("Set TELEGRAM_BOT_TOKEN and ALLOWED_TELEGRAM_USER_ID in .env", file=sys.stderr)
        return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its request lines contain the bot token
    bot = RemixBot(settings)
    app = Application.builder().token(settings.telegram_bot_token).concurrent_updates(True).build()
    app.add_handler(CommandHandler(["start", "help"], bot.help))
    app.add_handler(CommandHandler("make", bot.make))
    app.add_handler(CommandHandler("card", bot.card))
    app.add_handler(CommandHandler("demo", bot.demo))
    app.add_handler(CallbackQueryHandler(bot.answer, pattern="^(ok|def|no):"))
    app.add_handler(CallbackQueryHandler(hero_review.handler(bot.allowed), pattern=hero_review.PATTERN))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.UpdateType.MESSAGE, bot.talk))
    try:
        with job_lock(LOCK_DIR):
            # messages sent while the PC was off are answered: none of them can spend without a new tap.
            # -1: keep trying until the network is up, as it may not be right after logon
            app.run_polling(drop_pending_updates=False, bootstrap_retries=-1)
    except JobBusy:
        print("Don is already running.", file=sys.stderr)
        return ALREADY_RUNNING
    return 0


if __name__ == "__main__":
    sys.exit(main())
