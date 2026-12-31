"""Draws the buttons. The same pictures go to the editor and to the board."""
from __future__ import annotations

import functools
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

SCREEN_W, SCREEN_H, BAR_H = 800, 480, 16
NAMES_H, KNOB_PITCH = 30, 160  # the strip with the knobs' names, and how far apart the real knobs are
GAP, MARGIN = 12, 12
RADIUS = 16
FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def grid_rects(cols: int, rows: int, names=False) -> list[tuple[int, int, int, int]]:
    """`names`: leave room for the knobs' names below the buttons."""
    usable_h = SCREEN_H - BAR_H - (NAMES_H if names else 0)
    w = (SCREEN_W - 2 * MARGIN - (cols - 1) * GAP) // cols
    h = (usable_h - MARGIN - 4 - (rows - 1) * GAP) // rows
    x0 = (SCREEN_W - cols * w - (cols - 1) * GAP) // 2
    y0 = MARGIN
    return [(x0 + c * (w + GAP), y0 + r * (h + GAP), w, h) for r in range(rows) for c in range(cols)]


def name_rects(count: int) -> list[tuple[int, int, int, int]]:
    """Each knob's name stands right above it."""
    w, h = KNOB_PITCH - 10, NAMES_H - 4
    return [(SCREEN_W // 2 + (2 * i - (count - 1)) * KNOB_PITCH // 2 - w // 2, SCREEN_H - BAR_H - h - 1, w, h) for i in range(count)]


def name_plate(text: str, page_bg: str) -> Image.Image:
    """A knob's name, with a small knob beside it, at its real size."""
    S = 3
    _, _, w, h = name_rects(1)[0]
    back = color(page_bg, "#0b0e14")
    ink = (0, 0, 0) if sum(a * b for a, b in zip(back, (3, 6, 1))) > 1400 else (255, 255, 255)
    mix = lambda part: tuple(round(a + (b - a) * part) for a, b in zip(back, ink))
    im = Image.new("RGB", (w * S, h * S), back)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w * S - 1, h * S - 1), 8 * S, fill=mix(0.13))
    fnt, dial, gap = font("text", 15 * S), 12 * S, 7 * S
    line = _wrap(d, " ".join(text.split()), fnt, w * S - dial - gap - 16 * S, 1)[0]
    x = (w * S - dial - gap - d.textlength(line, font=fnt)) / 2
    mid = h * S / 2
    d.ellipse((x, mid - dial / 2, x + dial, mid + dial / 2), outline=mix(0.62), width=round(1.6 * S))
    d.line((x + dial / 2, mid - dial / 2, x + dial / 2, mid - S), fill=mix(0.62), width=round(1.8 * S))
    d.text((x + dial + gap, mid), line, font=fnt, fill=mix(0.88), anchor="lm")
    return im.resize((w, h), Image.LANCZOS)


def art(key: str) -> Image.Image | None:
    """The cover of the song that is playing."""
    from .media import player
    return player.covers.get(key)


@functools.lru_cache(64)
def font(kind: str, size: int):
    names = {
        "icon": ["SegoeIcons.ttf", "segmdl2.ttf"],
        "text": ["seguisb.ttf", "segoeui.ttf", "arialbd.ttf"],
        "emoji": ["seguiemj.ttf"],
    }[kind]
    for n in names:
        if (FONTS / n).exists():
            return ImageFont.truetype(str(FONTS / n), size)
    return ImageFont.load_default(size)


def color(value, fallback: str) -> tuple[int, int, int]:
    try:
        return ImageColor.getrgb(value)[:3]
    except (ValueError, AttributeError, TypeError):
        return ImageColor.getrgb(fallback)


def _wrap(draw, text: str, fnt, width: int, max_lines: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            trial = f"{cur} {word}".strip()
            if not cur or draw.textlength(trial, font=fnt) <= width:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[: max_lines - 1] + [" ".join(lines[max_lines - 1 :])]
    out = []
    for ln in lines:
        if draw.textlength(ln, font=fnt) > width:
            while ln and draw.textlength(ln + "…", font=fnt) > width:
                ln = ln[:-1]
            ln = ln.rstrip() + "…"
        out.append(ln)
    return out


def tile(btn: dict, w: int, h: int, page_bg: str, icons: Path) -> Image.Image:
    """One button at its real size."""
    S = 3
    W, H = w * S, h * S
    back = color(page_bg, "#0b0e14")
    bg, fg = color(btn.get("bg"), "#222a37"), color(btn.get("fg"), "#ffffff")
    face = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(face)
    label = str(btn.get("label") or "").strip()
    icon = btn.get("icon") or {}
    kind = icon.get("kind")
    scale = max(0.4, min(1.6, float(icon.get("scale") or 1)))

    size = max(12, min(int(h * 0.145), int(w * 0.145), 26)) * S
    if not kind and not btn.get("value"):
        size = int(size * 1.35)
    fnt = font("text", size)
    pad = 9 * S
    if btn.get("single"):  # a song: title and artist on a line each
        lines = [ln for part in label.split("\n")[:2] for ln in _wrap(d, part, fnt, W - 2 * pad, 1)]
    else:
        lines = _wrap(d, label, fnt, W - 2 * pad, 2 if kind or btn.get("value") else 3) if label else []
    lh = int(size * 1.18)
    text_h = lh * len(lines)

    cover = kind == "image" and icon.get("cover")
    value = str(btn.get("value") or "")
    if value and not cover:
        kind = None  # the number takes the icon's place
    if kind:
        room = H if cover else H - (text_h + pad if lines else 0)
        box = int(min(W, room) * (0.52 if lines else 0.56) * scale)
        cx, cy = W // 2, room // 2 + (2 * S if lines else 0)
        if kind == "image":
            path = icons / os.path.basename(str(icon.get("file", "")))
            try:
                if icon.get("art"):
                    im = art(icon["art"]).convert("RGBA")
                else:
                    with Image.open(path) as im:
                        im = ImageOps.exif_transpose(im).convert("RGBA")
            except (OSError, ValueError, AttributeError):
                im = None
            if im and cover:
                im = ImageOps.fit(im, (W, H), Image.LANCZOS)
                face.paste(im, (0, 0), im)
                if lines:  # keep the label readable over a photo
                    shade = Image.linear_gradient("L").resize((W, text_h + 4 * pad)).point(lambda v: int(v * 0.8))
                    face.paste((0, 0, 0), (0, H - shade.height), shade)
            elif im:
                box = int(box * 1.18)
                im = ImageOps.contain(im, (box, box), Image.LANCZOS)
                face.paste(im, (cx - im.width // 2, cy - im.height // 2), im)
        elif kind == "glyph":
            try:
                ch = chr(int(str(icon.get("code")), 16))
                d.text((cx, cy), ch, font=font("icon", max(8, box)), fill=color(icon.get("color"), btn.get("fg") or "#ffffff"), anchor="mm")
            except (ValueError, OverflowError):
                pass
        elif kind == "emoji":
            d.text((cx, cy), str(icon.get("text", ""))[:8], font=font("emoji", max(8, box)), embedded_color=True, fill=fg, anchor="mm")

    if value:
        room = H - (text_h + pad if lines else 0)
        level = btn.get("level")
        big = int(min(room * 0.52, W * 0.4))
        while big > 12 and d.textlength(value, font=font("text", big)) > W - 2 * pad:
            big = int(big * 0.92)
        cy = room // 2 + (2 * S if lines else 0) - (4 * S if level is not None else 0)
        d.text((W // 2, cy), value, font=font("text", big), fill=fg, anchor="mm")
        if level is not None:  # a thin bar under the number
            x0, x1, y0 = W * 0.18, W * 0.82, cy + big * 0.62
            mix = tuple((3 * a + b) // 4 for a, b in zip(bg, fg))
            d.rounded_rectangle((x0, y0, x1, y0 + 5 * S), 2.5 * S, fill=mix)
            if level > 0:
                d.rounded_rectangle((x0, y0, x0 + max(5 * S, (x1 - x0) * min(100, level) / 100), y0 + 5 * S), 2.5 * S, fill=fg)

    if lines:
        y = H - pad - text_h if kind or value else (H - text_h) // 2
        for i, ln in enumerate(lines):
            d.text((W // 2, y + i * lh + lh // 2), ln, font=fnt, fill=fg, anchor="mm")

    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), RADIUS * S, fill=255)
    out = Image.new("RGB", (W, H), back)
    out.paste(face, (0, 0), mask)
    return out.resize((w, h), Image.LANCZOS)


def rgb565(img: Image.Image) -> bytes:
    a = np.asarray(img.convert("RGB")).astype(np.uint16)
    v = ((a[..., 0] >> 3) << 11) | ((a[..., 1] >> 2) << 5) | (a[..., 2] >> 3)
    return v.astype("<u2").tobytes()


LOOK = ("label", "icon", "bg", "fg", "value", "level", "single")


def key(btn: dict, *extra) -> str:
    """Identifies a button's looks, whatever it does."""
    return json.dumps([btn.get(k) for k in LOOK] + list(extra), sort_keys=True)
