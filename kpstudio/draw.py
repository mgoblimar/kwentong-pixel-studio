"""Drawing helpers shared by the engine and by each short's effects.py."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

EASES = {
    "linear": lambda x: x,
    "out": lambda x: 1 - (1 - x) ** 3,
    "in": lambda x: x ** 3,
    "inout": lambda x: 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2,
}


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def lerp(a: float, b: float, x: float) -> float:
    return a + (b - a) * clamp01(x)


def ease(name: str, x: float) -> float:
    return EASES[name](clamp01(x))


def ease_out(x: float) -> float:
    return ease("out", x)


def paste(canvas: Image.Image, im: Image.Image, x: float, y: float) -> None:
    """alpha_composite that accepts positions partly off the canvas."""
    x, y = int(round(x)), int(round(y))
    left, top = max(0, -x), max(0, -y)
    right, bottom = min(im.width, canvas.width - x), min(im.height, canvas.height - y)
    if right > left and bottom > top:
        canvas.alpha_composite(im.crop((left, top, right, bottom)), (x + left, y + top))


def tile_x(canvas: Image.Image, layer: Image.Image, offset: float, y: int) -> None:
    """Draw a horizontally tiling layer scrolled left by offset pixels."""
    lw = layer.width
    x = -int(offset) % lw - lw
    while x < canvas.width:
        canvas.alpha_composite(layer, (x, y))
        x += lw


class Assets:
    """Cached image loading. A ref is a sprite name from the sprite index (no '/'),
    a path relative to the project root, or './...' relative to the short's folder.
    'sheet.png#frame_name' crops a frame using the sheet's sibling .json."""

    def __init__(self, root: Path, short_dir: Path, index_loader=None):
        self.root = root
        self.short_dir = short_dir
        self._index_loader = index_loader
        self._index = None

    @property
    def index(self):
        if self._index is None and self._index_loader:
            self._index = self._index_loader()
        return self._index

    def is_name(self, ref: str) -> bool:
        return "/" not in ref and not ref.lower().endswith(".png")

    def expand(self, ref: str) -> str:
        """Sprite name -> its path ref; paths pass through."""
        if self.is_name(ref) and self.index:
            return self.index.ref(ref) or ref
        return ref

    def resolve(self, ref: str) -> Path:
        ref = self.expand(ref).split("#", 1)[0]
        if ref.startswith("./"):
            return self.short_dir / ref[2:]
        return self.root / ref

    def exists(self, ref: str) -> bool:
        full = self.expand(ref)
        path = self.resolve(full)
        if not path.is_file():
            return False
        if "#" in full:
            return full.split("#", 1)[1] in _sheet_index(str(path.with_suffix(".json")))
        return True

    def anim_refs(self, anim) -> list[str]:
        """Frame refs of an anim: a '{i}' pattern with count, or a group name from the index."""
        if "{i}" in anim.frames:
            return [anim.frames.format(i=i) for i in range(anim.count)]
        group = self.index.anims.get(anim.frames, []) if self.index else []
        return group[: anim.count] if anim.count else group

    def anim_frame(self, anim, t: float) -> str:
        refs = self.anim_refs(anim)
        return refs[int(t * anim.fps) % len(refs)]

    def img(self, ref: str, flip: bool = False) -> Image.Image:
        full = self.expand(ref)
        return _load(str(self.resolve(full)), full.split("#", 1)[1] if "#" in full else "", flip)


@lru_cache(maxsize=None)
def _sheet_index(json_path: str) -> dict[str, tuple[int, int, int, int]]:
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    return {f["frame"]: (f["x"], f["y"], f["x"] + f["w"], f["y"] + f["h"]) for f in data["frames"]}


@lru_cache(maxsize=None)
def _load(path: str, frame: str, flip: bool) -> Image.Image:
    im = Image.open(path).convert("RGBA")
    if frame:
        box = _sheet_index(str(Path(path).with_suffix(".json"))).get(frame)
        if box is None:
            raise KeyError(f"Frame '{frame}' not in {Path(path).with_suffix('.json').name}")
        im = im.crop(box)
    return ImageOps.mirror(im) if flip else im


@lru_cache(maxsize=None)
def background_spec(root: str, name: str) -> dict:
    """assets/backgrounds/<name>.json: fill color, scroll speed (px/s) and layers."""
    path = Path(root) / "assets" / "backgrounds" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def draw_background(canvas: Image.Image, assets: Assets, spec: dict, t: float) -> None:
    """Fill, then each layer scrolled by speed * t * parallax. Tiled layers repeat."""
    dist = spec.get("speed", 0) * t
    if "fill" in spec:
        canvas.paste(tuple(spec["fill"]), (0, 0, canvas.width, canvas.height))
    for layer in spec.get("layers", ()):
        im = assets.img(layer["image"])
        shift = dist * layer.get("parallax", 1.0)
        if layer.get("tile"):
            tile_x(canvas, im, shift, layer.get("y", 0))
        else:
            paste(canvas, im, layer.get("x", 0) - shift, layer.get("y", 0))
