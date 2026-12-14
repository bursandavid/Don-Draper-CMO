# Don Draper CMO

A private Telegram bot that remakes a short video with your characters and your brand, and a
[Claude Code skill](SKILL.md) that installs it with you.

- Talk to him in plain words: "do this one, here is the link", "redo shot 2, the back looks mushy".
- Two approvals: stills first, then video. Words can never spend money; only buttons can.
- He picks a video model per shot and tells you why and what it costs.
- Posts the finished video to TikTok and Instagram through Buffer, only when you tap Post.
- A hard cap on Claude tokens per video.
- Starts himself when you sign in to Windows.

## Install

```powershell
git clone https://github.com/bursandavid/Don-Draper-CMO "$HOME\.claude\skills\don-draper-cmo"
```

Then open Claude Code and say: **set up Don**.

## You need

Windows, Python 3.13, FFmpeg, Claude Code, a Telegram account and a Revana account (a Buffer account
too if you want him to post; Revana is paid per
generation; typical stills are a few cents and a 5 second clip under a dollar, but check current
prices).

## License

Free to use, not to change or redistribute. See [LICENSE](LICENSE).

## Use it responsibly

You are responsible for what you make. Remaking someone else's video can break their copyright and
the platforms' originality rules. Only use footage, sound, characters and marks you have the right
to use, and label AI-generated video where the platform asks for it. Source audio is off by default.

## Status

Tested against a stand-in for the video service. Model picks are judgement, not a guarantee.
