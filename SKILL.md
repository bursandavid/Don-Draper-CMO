---
name: don-draper-cmo
description: Install and run Don, a private Telegram "CMO" that remakes a TikTok or Instagram Reel with your own characters and branding. Use when the user wants to set up Don, fix or change the bot, add their brand or characters, or understand its costs.
---

# Don Draper CMO

Send Don a reel link in plain words. He keeps the hook, timing and structure, swaps in your two
characters and your branding, and asks before every purchase: first the stills, then the video.

The code is in `app/`. The [license](LICENSE) lets anyone use it, not change it: set it up through the
settings files, and do not edit the code for the user.

## Setting it up (do these with the user, one at a time)

1. Check: Windows 10 or 11, Python 3.13, FFmpeg on PATH, Claude Code signed in.
2. In `app/`: `python -m venv .venv`, then `.venv\Scripts\python -m pip install -r requirements.txt`.
3. Copy `app/.env.example` to `app/.env`. The user types their own keys into it; never ask for them in chat:
   - `TELEGRAM_BOT_TOKEN`: from @BotFather in Telegram.
   - `ALLOWED_TELEGRAM_USER_ID`: their numeric id (from @userinfobot). Don answers nobody else.
   - `REVANA_API_KEY`: from revana.si, which sells the image and video generations.
4. Brand: run `python scripts/setup_brand.py "Their Brand"` from the skill folder, once.
5. Characters and logo: see `app/assets/heroes/CAST.md`. Without them Don invents an athlete.
   Optional, for Blender-rendered overlays (without it a built-in renderer draws them): in `app/`, run\n   `.venv\\Scripts\\python blender_render.py -- --make-base assets/base_scene.blend`.\n6. Check for free: `.venv\Scripts\python -m pytest -q`, then `python demo.py`.
7. Start him at every sign-in: `powershell -ExecutionPolicy Bypass -File scripts\autostart.ps1`
   (`-Restart` after a code change, `-Remove` to undo). The PC must be on and awake.

## Posting (optional)

1. Connect one TikTok and one Instagram channel in Buffer (buffer.com).
2. The user puts the key from Buffer's Settings > API into `BUFFER_API_KEY` in `app/.env` themselves.
3. Write the text for the posts in `app/post_caption.txt`.
4. Check the connection, posting nothing: `.venv\Scripts\python poster.py` (in `app/`).

Both posts are labelled as AI-generated unless `POST_AI_LABEL=false`.

## Costs

- Revana: stills and video, only after a tap on a price. `REVANA_MAX_COST_USD=0` keeps it locked.
- Claude: the user's plan. `DON_CLAUDE_TOKENS_PER_VIDEO` caps each video (80,000 by default).

## Making him yours (allowed by the license)

| What | Where |
|---|---|
| Keys, limits, models, end card wording | `app/.env` |
| What he optimises for | `app/docs/DON_BRIEF.md` |
| Cast, logo, colours | `app/assets/heroes/`, `OUTFITS`, `app/assets/brand_ui/` |

Money moves, and posts go out, only on a button tap. Words can only ask.
