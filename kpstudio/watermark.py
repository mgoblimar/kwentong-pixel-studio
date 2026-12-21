"""Channel name over the finished video, plus owner tags in the MP4.

Settings: [watermark] in kpstudio.toml (no text = off); a scene.json may override any of them
with "watermark": {"x": 0.2, "y": 0.64} or turn it off with "watermark": false. x and y are the
center of the text as fractions of the frame; scale is output pixels per font pixel.
Added while encoding, so native frames and golden.json never change."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from kpstudio.config import Project
from kpstudio.schema import Scene
from kpstudio.text import normalize, render_text

DEFAULTS = {"text": "", "scale": 4, "opacity": 0.5, "x": 0.5, "y": 0.74, "owner": ""}


def options(project: Project, scene: Scene) -> dict:
    own = scene.watermark
    if own is False:
        return {**DEFAULTS}
    return {**DEFAULTS, **project.settings.get("watermark", {}), **(own or {})}


def write_overlay(opts: dict, size: tuple[int, int], out: Path) -> Path | None:
    """A transparent PNG of the output size with the text on it, or None when it is off."""
    if not opts["text"]:
        return None
    w, h = size
    block = render_text((normalize(opts["text"]),), 1)
    scale = max(1, min(int(opts["scale"]), w // block.width))
    block = block.resize((block.width * scale, block.height * scale), Image.NEAREST)
    opacity = max(0.0, min(1.0, float(opts["opacity"])))
    block.putalpha(block.getchannel("A").point(lambda v: round(v * opacity)))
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
