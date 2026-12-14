"""Everything Don says that is not written on the spot. Draft and rules: docs/DON_VOICE.md."""
from __future__ import annotations

from schema import CARD_STYLES

STYLE = """Voice: a sharp, sure CMO. Answer first. Short sentences. Dry wit, one line at most and never in
front of a number. Loyal to the boss. Say "I'd", not "you might consider". On failure say what broke and
what is next. Never bluff, never promise views or results. Write original lines; quote no TV show."""

HELP = ("You bring the link. I bring the video. Just talk to me, or use:\n"
        "/make <link> | notes   a price first\n/card <job id> <style>   a new ending\n/demo   free dry run\n"
        "Say \"post it\" to put the last video on TikTok and Instagram.\n"
        "Money only moves, and posts only go out, when you tap a button.\nCard styles: " + ", ".join(CARD_STYLES))
BAD_LINK = "That's not a TikTok or Reel link. Send me one that is."
NO_BRAIN = "My thinking cap is offline. Send me a link, or use /help."
NO_JOB = "Nothing on the desk yet. Send me a link."
CANCELLED = "Done. Not a cent spent."
EXPIRED = "That price is stale. Send it again and I'll get you a fresh one."
STARTING = "On it."
QUEUED = "One job at a time. Yours is next."
DEMO = "Dress rehearsal. Stand-in footage, nothing spent."
DELIVERED = ("Your video. It passed my file check, not your eyes. Watch the hands before you post.\n"
             "Want one shot redone? Tell me which and what's wrong.")
LOOK = "Look at these before we pay for motion. Tell me what's off, shot by shot."


POST_IT = "Want me to post it on TikTok and Instagram?"
NOT_POSTED = "Not posted. Say \"post it\" when you want it up."
NOTHING_TO_POST = "No finished video to post yet."
NOT_CONNECTED = "I'm not connected to Buffer yet. Put BUFFER_API_KEY in .env and restart me."
NETWORKS = {"tiktok": "TikTok", "instagram": "Instagram"}


def posted(results: dict) -> str:
    says = {"sent": "posted. {link}", "sending": "Buffer is still sending it.",
            "error": "not posted: {error}",
            "unknown": "I lost Buffer's answer, so it may be out. Check the account; I won't send it twice."}
    lines = []
    for name, result in results.items():
        line = says[result["status"]].format(link=result.get("link", ""), error=result.get("error", ""))
        lines.append(f"{NETWORKS[name]}: {line}".rstrip())
    return "\n".join(lines)


def no_such_shot(shot: int, shots: int) -> str:
    return f"There's no shot {shot}. This one has {shots}." if shots else NO_JOB


def failed(reason: str) -> str:
    return f"That one broke: {reason}\nTell me to try again, or change the plan."


def stills_price(images: float, video: float, spent: float, model: str) -> str:
    text = (f"${images + video:.2f} all in: ${images:.2f} for stills now, about ${video:.2f} for video on {model}. "
            "I'll check for a better model once you've seen the stills.")
    if spent:
        text += f"\nYou've put ${spent:.2f} into this one already."
    return text + "\nThe first tap buys the stills only. Nothing moves until you say so."


def over_limit(price: str, total: float, limit: float) -> str:
    return (f"{price}\n${total:.2f} is over your ${limit:.2f} limit (REVANA_MAX_COST_USD), so I didn't buy a "
            "thing. Raise it, restart me, send it again.")


def video_price(picks, default: str) -> str:
    if not picks:
        return "Every clip is already paid for. Tap and I'll put it together, free."
    lines = [f"Shot {p.shot}: {p.model}, ${p.usd:.2f}. {p.reason}" for p in picks]
    mine, usual = sum(p.usd for p in picks), sum(p.default_usd for p in picks)
    lines.append(f"Mine: ${mine:.2f}. All on {default}: ${usual:.2f}. Your call.")
    return "\n".join(lines)


def still_price(shot: int, price: float, change: str) -> str:
    fix = f" Fix: {change}." if change else ""
    return f"A new still for shot {shot}: ${price:.2f}.{fix} Say the word with a tap."


def claude_cost(calls: int, tokens: int) -> str:
    return f"Claude on this video so far: {calls} calls, about {tokens:,} tokens."


def cannot_follow(shot: int) -> str:
    return f"Motion control wants one unbroken, still-camera shot. Check shot {shot} is that before you tap."
