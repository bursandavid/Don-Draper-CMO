"""The rules of docs/PROMPT_PLAYBOOK.md that the pipeline applies by itself.

Change the playbook and this file together. `for_writer` guides the AI that writes
the prompts; `finish` is added to the prompt as it is sent, so the saved prompt
(and with it any clip already paid for) stays the same.
"""
from __future__ import annotations

import re

RIGID = "Any bar, handle or weight keeps one rigid shape and the hands never leave it."
NEGATIVE = "No bending bar. No extra fingers. No subtitles. No watermark."

KEYFRAME = """  Show the whole body and head unobstructed, with the same framing and pose as the frame (not the performer's body)
  and empty room for the movement. Both hands grip the equipment, five fingers each, and any bar is one rigid piece."""

MOVEMENT = """  The picture already sets subject, scene and style: write only what moves and what the camera does.
  One shot, one main action, one clear end state. Describe the movement in body terms (start, path, end, return).
  If the camera holds still, write "Fixed shot, camera static, position unchanged." Bars stay rigid.
  If a muscle is tinted in the frame, say which, its colour and that the colour stays on that muscle."""

SCENE_ONLY = """  The reference clip supplies the movement, so do not describe the choreography: describe only the background,
  lighting and the look of the character."""


def family(model: str) -> str:
    """"motion" copies a clip's movement, "wan" has its own prompt syntax, the rest share one."""
    if model.endswith("-motion-control") or model == "wan-2.2-animate":
        return "motion"
    return "wan" if model.startswith(("wan-", "happywan")) else "other"


def for_writer(model: str) -> tuple[str, str]:
    """Extra lines for the keyframe prompt and the motion prompt."""
    return KEYFRAME, SCENE_ONLY if family(model) == "motion" else MOVEMENT


def finish(model: str, prompt: str) -> str:
    kind = family(model)
    if kind == "motion":
        return prompt
    if kind == "wan":  # Wan writes "Image 1", and reads the negative list last
        prompt = re.sub(r"@(Image|Video)(\d)", r"\1 \2", prompt)
        return f"{prompt} {RIGID} {NEGATIVE}"
    return f"{prompt} {RIGID}"
