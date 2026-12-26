"""Captions in a built-in 5x7 pixel font (original glyphs, uppercase only), with a 1 px
outline so they read on any background. Drawn after the camera, so they never shake.

Shot "text" is a string, or {"text", "y", "size", "color", "outline", "in_s", "out_s"}:
y in native pixels (default: just inside the top safe zone), size a whole-number
pixel multiple, in_s/out_s seconds into the shot. A newline in the text starts a new line.

A scene's "label" (series part, such as "PART 1/10") is the same kind of spec, drawn on
every frame of the short, above the captions; its y defaults to [series] label_y.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from PIL import Image, ImageChops, ImageFilter

W, H, GAP, LEADING = 5, 7, 1, 2
G = {
    "A": (14, 17, 17, 31, 17, 17, 17), "B": (30, 17, 17, 30, 17, 17, 30), "C": (14, 17, 16, 16, 16, 17, 14),
    "D": (30, 17, 17, 17, 17, 17, 30), "E": (31, 16, 16, 30, 16, 16, 31), "F": (31, 16, 16, 30, 16, 16, 16),
    "G": (14, 17, 16, 23, 17, 17, 15), "H": (17, 17, 17, 31, 17, 17, 17), "I": (14, 4, 4, 4, 4, 4, 14),
    "J": (7, 2, 2, 2, 2, 18, 12), "K": (17, 18, 20, 24, 20, 18, 17), "L": (16, 16, 16, 16, 16, 16, 31),
    "M": (17, 27, 21, 21, 17, 17, 17), "N": (17, 17, 25, 21, 19, 17, 17), "O": (14, 17, 17, 17, 17, 17, 14),
    "P": (30, 17, 17, 30, 16, 16, 16), "Q": (14, 17, 17, 17, 21, 18, 13), "R": (30, 17, 17, 30, 20, 18, 17),
    "S": (15, 16, 16, 14, 1, 1, 30), "T": (31, 4, 4, 4, 4, 4, 4), "U": (17, 17, 17, 17, 17, 17, 14),
    "V": (17, 17, 17, 17, 17, 10, 4), "W": (17, 17, 17, 21, 21, 21, 10), "X": (17, 17, 10, 4, 10, 17, 17),
    "Y": (17, 17, 10, 4, 4, 4, 4), "Z": (31, 1, 2, 4, 8, 16, 31), "Ñ": (13, 22, 0, 25, 21, 19, 17),
    "0": (14, 17, 19, 21, 25, 17, 14), "1": (4, 12, 4, 4, 4, 4, 14), "2": (14, 17, 1, 2, 4, 8, 31),
    "3": (31, 2, 4, 2, 1, 17, 14), "4": (2, 6, 10, 18, 31, 2, 2), "5": (31, 16, 30, 1, 1, 17, 14),
    "6": (6, 8, 16, 30, 17, 17, 14), "7": (31, 1, 2, 4, 8, 8, 8), "8": (14, 17, 17, 14, 17, 17, 14),
    "9": (14, 17, 17, 15, 1, 2, 12), " ": (0,) * 7, ".": (0, 0, 0, 0, 0, 12, 12), ",": (0, 0, 0, 0, 12, 4, 8),
    "!": (4, 4, 4, 4, 4, 0, 4), "?": (14, 17, 1, 2, 4, 0, 4), "'": (4, 4, 8, 0, 0, 0, 0),
    '"': (10, 10, 0, 0, 0, 0, 0), "-": (0, 0, 0, 31, 0, 0, 0), ":": (0, 12, 12, 0, 12, 12, 0),
    "/": (1, 1, 2, 4, 8, 16, 16), "(": (2, 4, 8, 8, 8, 4, 2), ")": (8, 4, 2, 2, 2, 4, 8),
    "&": (12, 18, 20, 8, 21, 18, 13), "…": (0, 0, 0, 0, 0, 0, 21),
}
WHITE, INK = (255, 255, 255, 255), (24, 20, 37, 255)


def spec_of(text) -> dict:
    return {"text": text} if isinstance(text, str) else dict(text)


def normalize(s: str) -> str:
    return s.upper().replace("’", "'").replace("“", '"').replace("”", '"')


def unknown_chars(s: str) -> set[str]:
    return {c for c in normalize(s) if c not in G and c != "\n"}


def wrap(s: str, max_chars: int) -> list[str]:
    """Words joined into lines of at most max_chars; a newline in the text always starts a new line."""
    lines = []
    for para in normalize(s).split("\n"):
        line = ""
        for word in para.split():
            candidate = f"{line} {word}".strip()
            if len(candidate) <= max_chars or not line:
                line = candidate
            else:
                lines.append(line)
                line = word
        if line:
            lines.append(line)
    return lines


def max_chars(width: int, size: int) -> int:
    """Characters per line in a box `width` px wide (1 px outline on each side)."""
    return max(1, (width - 2 + GAP * size) // ((W + GAP) * size))


def block_size(lines: Sequence[str], size: int) -> tuple[int, int]:
    w = max((len(l) for l in lines), default=0) * (W + GAP) * size - GAP * size
    return max(0, w), len(lines) * (H + LEADING) * size - LEADING * size


def layout(spec: dict, safe: tuple[int, int, int, int]) -> tuple[list[str], int, int, int]:
    """Wrapped lines, x, y and size for a caption, centred in the safe box (x0, y0, x1, y1)."""
    size = int(spec.get("size", 1))
    lines = wrap(spec["text"], max_chars(safe[2] - safe[0], size))
    bw, _ = block_size(lines, size)
    return lines, safe[0] + (safe[2] - safe[0] - bw) // 2, int(spec.get("y", safe[1] + 2)), size


@lru_cache(maxsize=64)
def render_text(lines: tuple[str, ...], size: int, color=WHITE, outline=INK) -> Image.Image:
    """The caption block on a transparent image, 1 px outline included (so 2 px larger)."""
    bw, bh = block_size(lines, size)
    im = Image.new("RGBA", (bw + 2, bh + 2))
    px: Any = im.load()
    for row, line in enumerate(lines):
        x0 = (bw - (len(line) * (W + GAP) * size - GAP * size)) // 2 + 1
        y0 = row * (H + LEADING) * size + 1
        for k, ch in enumerate(line):
            for gy, bits in enumerate(G.get(ch, G["?"])):
                for gx in range(W):
                    if bits & (1 << (W - 1 - gx)):
                        for dy in range(size):
                            for dx in range(size):
                                px[x0 + k * (W + GAP) * size + gx * size + dx, y0 + gy * size + dy] = tuple(color)
    if outline:
        alpha = im.getchannel("A")
        ring = ImageChops.subtract(alpha.filter(ImageFilter.MaxFilter(3)), alpha)
        base = Image.new("RGBA", im.size, tuple(outline))
        base.putalpha(ring)
        base.alpha_composite(im)
        im = base
    return im


def visible(spec: dict, local_t: float) -> bool:
    return spec.get("in_s", 0) <= local_t < spec.get("out_s", float("inf"))


def draw_caption(canvas: Image.Image, text, local_t: float, safe: tuple[int, int, int, int]) -> None:
    spec = spec_of(text)
    if not spec.get("text") or not visible(spec, local_t):
        return
    lines, x, y, size = layout(spec, safe)
    outline = spec.get("outline", INK)
    block = render_text(tuple(lines), size, tuple(spec.get("color", WHITE)), tuple(outline) if outline else None)
    canvas.alpha_composite(block, (max(0, x - 1), max(0, y - 1)))


def label_box(spec: dict, safe: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Native-pixel box of a caption or label, outline included."""
    lines, x, y, size = layout(spec, safe)
    bw, bh = block_size(lines, size)
    return x - 1, y - 1, x + bw + 1, y + bh + 1


def scaled(spec: dict, ratio: float) -> dict:
    """The label spec for a shot whose canvas has a different scale (ratio = scene scale / shot scale)."""
    if ratio == 1:
        return spec
    return {**spec, "y": round(spec["y"] * ratio), "size": max(1, round(int(spec.get("size", 1)) * ratio))}


def draw_label(canvas: Image.Image, spec: dict, safe: tuple[int, int, int, int]) -> None:
    if spec.get("text"):
        draw_caption(canvas, spec, 0.0, safe)
