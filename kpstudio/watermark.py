"""Channel name, with an optional round logo beside it, over the finished video, plus owner tags in the MP4.

Settings: [watermark] in kpstudio.toml (no text = off); a scene.json may override any of them
with "watermark": {"x": 0.2, "y": 0.64} or turn it off with "watermark": false. x and y are the
center of the mark as fractions of the frame; scale is output pixels per font pixel.
logo is a small square image (path from the project root), shown as a circle left of the text at
logo_scale output pixels per image pixel and its own logo_opacity.
Added while encoding, so native frames and golden.json never change."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from kpstudio.config import Project
from kpstudio.schema import Scene
from kpstudio.text import normalize, render_text

DEFAULTS = {"text": "", "scale": 4, "opacity": 0.5, "x": 0.5, "y": 0.74, "owner": "",
            "logo": "", "logo_scale": 2, "logo_opacity": 0.35}
LOGO_GAP = 14


def options(project: Project, scene: Scene) -> dict:
    own = scene.watermark
    if own is False:
        return {**DEFAULTS}
    opts = {**DEFAULTS, **project.settings.get("watermark", {}), **(own if isinstance(own, dict) else {})}
    if opts["logo"]:
        opts["logo"] = str(project.root / opts["logo"])
    return opts


def faded(im: Image.Image, opacity: float) -> Image.Image:
    opacity = max(0.0, min(1.0, float(opacity)))
    im.putalpha(im.getchannel("A").point(lambda v: round(v * opacity)))  # pyright: ignore[reportArgumentType]
    return im


def round_logo(path: str, scale: int, opacity: float) -> Image.Image:
    """The image cut to a circle on its own pixel grid, then scaled by a whole number."""
    im = Image.open(path).convert("RGBA")
    circle = Image.new("L", im.size)
    ImageDraw.Draw(circle).ellipse((0, 0, im.width - 1, im.height - 1), fill=255)
    cut = Image.new("RGBA", im.size)
    cut.paste(im, (0, 0), circle)
    scale = max(1, int(scale))
    return faded(cut.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST), opacity)


def write_overlay(opts: dict, size: tuple[int, int], out: Path) -> Path | None:
    """A transparent PNG of the output size with the mark on it, or None when it is off."""
    w, h = size
    parts = []
    if opts["logo"]:
        parts.append(round_logo(opts["logo"], opts["logo_scale"], opts["logo_opacity"]))
    if opts["text"]:
        text = render_text((normalize(opts["text"]),), 1)
        room = w - (parts[0].width + LOGO_GAP if parts else 0)
        scale = max(1, min(int(opts["scale"]), room // text.width))
        parts.append(faded(text.resize((text.width * scale, text.height * scale), Image.Resampling.NEAREST), opts["opacity"]))
    if not parts:
        return None
    block = Image.new("RGBA", (sum(p.width for p in parts) + LOGO_GAP * (len(parts) - 1), max(p.height for p in parts)))
    left = 0
    for part in parts:
        block.paste(part, (left, (block.height - part.height) // 2))
        left += part.width + LOGO_GAP
    x = max(0, min(w - block.width, round(w * float(opts["x"]) - block.width / 2)))
    y = max(0, min(h - block.height, round(h * float(opts["y"]) - block.height / 2)))
    layer = Image.new("RGBA", (w, h))
    layer.paste(block, (x, y))
    out.parent.mkdir(parents=True, exist_ok=True)
    layer.save(out)
    return out


def tags(opts: dict) -> dict[str, str]:
    owner = opts["owner"]
    return {"artist": owner, "copyright": f"(c) {owner}. All rights reserved."} if owner else {}
