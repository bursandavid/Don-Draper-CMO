"""Ask the owner to approve new character sheets through the bot, and remember the answer.

  python hero_review.py send <student sheet> <coach sheet>   send both with Accept / Reject buttons
  python hero_review.py status                               print the last request and its verdict

Sending never changes the cast. A tap only records "accepted" or "rejected" in logs/hero_review.json;
whoever asked reads it and does the work.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import sys
from pathlib import Path

from config import load_settings

STATE = Path(__file__).resolve().parent / "logs" / "hero_review.json"
PATTERN = r"^hero:"


def read(state: Path = STATE) -> dict:
    try:
        return json.loads(state.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def write(data: dict, state: Path = STATE) -> None:
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(data, indent=2), "utf-8")


def record(callback_data: str, state: Path = STATE) -> str | None:
    """Returns the verdict, or None for an old request or one already answered."""
    _, choice, token = callback_data.split(":", 2)
    data = read(state)
    if data.get("id") != token or data.get("verdict") or choice not in ("ok", "no"):
        return None
    data["verdict"] = "accepted" if choice == "ok" else "rejected"
    write(data, state)
    return data["verdict"]


def handler(allowed, state: Path = STATE):
    """The bot's handler for the two buttons; `allowed` is its owner-only check."""

    async def answer(update, context):
        if not allowed(update):
            return
        query = update.callback_query
        await query.answer()
        verdict = record(query.data, state)
        await query.edit_message_reply_markup(reply_markup=None)
        await update.effective_message.reply_text({
            "accepted": "Accepted. Claude will render the rest and switch the cast on its next check.",
            "rejected": "Rejected. Nothing changes. Tell Claude what to fix.",
        }.get(verdict, "That request is no longer open."))

    return answer


def send(files: list[Path], state: Path = STATE) -> None:
    from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup

    settings = load_settings()
    token, owner = settings.telegram_bot_token, settings.allowed_telegram_user_id
    if not token or owner is None:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN and ALLOWED_TELEGRAM_USER_ID in .env")
    missing = [str(f) for f in files if not f.is_file()]
    if missing:
        raise SystemExit(f"No such file: {', '.join(missing)}")
    request = secrets.token_hex(8)

    async def deliver():
        async with Bot(token) as bot:
            for path in files:
                with open(path, "rb") as handle:  # as a file, so Telegram does not shrink it
                    await bot.send_document(owner, handle, caption=path.stem, write_timeout=300)
            buttons = InlineKeyboardMarkup([[
                InlineKeyboardButton("Accept", callback_data=f"hero:ok:{request}"),
                InlineKeyboardButton("Reject", callback_data=f"hero:no:{request}")]])
            # recorded before the buttons can be tapped
            write({"id": request, "files": [str(f.resolve()) for f in files], "verdict": None}, state)
            await bot.send_message(owner, "New hero sheets. Make these the cast?", reply_markup=buttons)

    try:
        asyncio.run(deliver())
    except Exception as exc:
        raise SystemExit(f"Not sent: {str(exc).replace(token, '<token>')}") from None
    print("sent", request)


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "send":
        send([Path(a) for a in argv[1:]])
    elif argv == ["status"]:
        print(json.dumps(read()))
    else:
        print(__doc__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
