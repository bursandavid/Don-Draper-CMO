"""Pillow drawing helpers shared by the card and the HUD."""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from schema import UIProfile


def rgba(profile: UIProfile, key: str, alpha: float = 1.0) -> tuple[int, int, int, int]:
    value = profile.colors.get(key, "#FFFFFF").lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), round(alpha * 255))


def font(profile: UIProfile, weight: str, size: int) -> ImageFont.FreeTypeFont:
    for path in (profile.fonts.get(weight), profile.fonts.get("regular")):
        if path:
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def wrap(text: str, face: ImageFont.FreeTypeFont, max_width: int, max_lines: int) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        trial = f"{lines[-1]} {word}" if lines else word
        if lines and face.getlength(trial) <= max_width:
            lines[-1] = trial
        else:
            lines.append(word)
    clipped = len(lines) > max_lines
    lines = lines[:max_lines] or [""]
    for i, line in enumerate(lines):
        suffix = "…" if clipped and i == len(lines) - 1 else ""
        while line and face.getlength(line + suffix) > max_width:
            line, suffix = line[:-1], "…"
        lines[i] = line + suffix
    return lines


def text_image(profile: UIProfile, text: str, size: int, weight: str = "bold", color: str = "text",
               max_width: int = 900, max_lines: int = 2, alpha: float = 1.0) -> Image.Image:
    face = font(profile, weight, size)
    while size > 30 and len(wrap(text, face, max_width, max_lines + 1)) > max_lines:
        size -= 4
        face = font(profile, weight, size)
    lines = wrap(text, face, max_width, max_lines)
    line_h = round(size * 1.25)
    width = int(max(face.getlength(l) for l in lines)) + 16
    image = Image.new("RGBA", (width, line_h * len(lines) + 16), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    for i, line in enumerate(lines):
        pen.text((width / 2, 8 + i * line_h), line, font=face, fill=rgba(profile, color, alpha), anchor="ma")
    return image


def rounded(size: tuple[int, int], radius: int, fill, outline=None, width: int = 2) -> Image.Image:
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(image).rounded_rectangle(
        (0, 0, size[0] - 1, size[1] - 1), radius=min(radius, size[1] // 2), fill=fill,
        outline=outline, width=width)
    return image


def with_glow(shape: Image.Image, color: tuple, alpha: float, blur: int = 30, drop: int = 10) -> Image.Image:
    pad = blur * 2
    out = Image.new("RGBA", (shape.width + pad * 2, shape.height + pad * 2), (0, 0, 0, 0))
    glow = Image.new("RGBA", out.size, color[:3] + (0,))
    mask = Image.new("L", out.size, 0)
    mask.paste(shape.getchannel("A").point(lambda a: int(a * alpha)), (pad, pad + drop))
    glow.putalpha(mask.filter(ImageFilter.GaussianBlur(blur / 2)))
    out.alpha_composite(glow)
    out.alpha_composite(shape, (pad, pad))
    return out


def centered(base: Image.Image, top: Image.Image) -> Image.Image:
    base.alpha_composite(top, ((base.width - top.width) // 2, (base.height - top.height) // 2))
    return base


def pill(profile: UIProfile, text: str, size: int = 56, primary: bool = False,
         max_width: int = 820, max_lines: int = 2) -> Image.Image:
    """Glass pill (HUD) or ice-blue primary button (card)."""
    label = text_image(profile, text, size, "bold", "bg" if primary else "text", max_width, max_lines)
    box = (label.width + 88, label.height + 40)
    fill = rgba(profile, "accent") if primary else rgba(profile, "surface", 0.86)
    outline = None if primary else rgba(profile, "accent", 0.35)
    shape = centered(rounded(box, profile.button_radius * 2, fill, outline), label)
    return with_glow(shape, rgba(profile, "accent"), profile.glow_alpha) if primary else shape
