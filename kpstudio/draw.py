"""Drawing helpers shared by the engine and by each short's effects.py."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps

from kpstudio.sprites import now_at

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


SHADE = (14, 11, 24)          # silhouette fill


def silhouette(im: Image.Image, color=SHADE, rim=None) -> Image.Image:
    """The sprite as one flat shape: every visible pixel in `color`, fully opaque. With `rim`, a 1 px outline in that
    colour goes around it, so a dark shape still reads on a black frame; the image is then
    1 px larger on every side."""
    alpha = im.getchannel("A").point(lambda a: 255 if a else 0)
    if rim:
        alpha = ImageOps.expand(alpha, 1, 0)
    out = Image.new("RGBA", alpha.size, tuple(color)[:3] + (255,))
    out.putalpha(alpha)
    if rim:
        ring = ImageChops.subtract(alpha.filter(ImageFilter.MaxFilter(3)), alpha)
        base = Image.new("RGBA", alpha.size, tuple(rim)[:3] + (255,))
        base.putalpha(ring)
        base.alpha_composite(out)
        out = base
    return out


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
    'sheet.png#frame_name' crops a frame using the sheet's sibling .json.
    The caches belong to the instance: each render makes its own Assets, so a long-running
    server picks up files changed on disk since the last render."""

    def __init__(self, root: Path, short_dir: Path, index_loader=None):
        self.root = root
        self.short_dir = short_dir
        self._index_loader = index_loader
        self._index = None
        self._images: dict[tuple[str, bool], Image.Image] = {}
        self._shapes: dict[tuple, Image.Image] = {}
        self._sheets: dict[Path, dict[str, tuple[int, int, int, int]]] = {}
        self._backgrounds: dict[str, dict] = {}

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
        return self.root / now_at(self.root, ref)

    def exists(self, ref: str) -> bool:
        full = self.expand(ref)
        path = self.resolve(full)
        if not path.is_file():
            return False
        if "#" in full:
            return full.split("#", 1)[1] in self._sheet(path.with_suffix(".json"))
        return True

    def anim_refs(self, anim) -> list[str]:
        """Frame refs of an anim: a '{i}' pattern with count, or a group name from the index."""
        if "{i}" in anim.frames:
            return [anim.frames.format(i=i) for i in range(anim.count)]
        group = self.index.frames(anim.frames) if self.index else []
        return group[: anim.count] if anim.count else group

    def anim_frame(self, anim, t: float) -> str:
        refs = self.anim_refs(anim)
        return refs[int(t * anim.fps) % len(refs)]

    def img(self, ref: str, flip: bool = False) -> Image.Image:
        key = (ref, flip)
        if key not in self._images:
            self._images[key] = self._load(ref, flip)
        return self._images[key]

    def shape(self, ref: str, flip: bool = False, color=SHADE, rim=None) -> Image.Image:
        """img() drawn as a silhouette (see silhouette())."""
        key = (ref, flip, tuple(color), tuple(rim) if rim else None)
        if key not in self._shapes:
            self._shapes[key] = silhouette(self.img(ref, flip), color, rim)
        return self._shapes[key]

    def background(self, name: str) -> dict:
        """assets/backgrounds/<name>.json: fill color, scroll speed (px/s) and layers."""
        if name not in self._backgrounds:
            path = self.root / now_at(self.root, f"assets/backgrounds/{name}.json")
            self._backgrounds[name] = json.loads(path.read_text(encoding="utf-8"))
        return self._backgrounds[name]

    def _sheet(self, path: Path) -> dict[str, tuple[int, int, int, int]]:
        if path not in self._sheets:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._sheets[path] = {f["frame"]: (f["x"], f["y"], f["x"] + f["w"], f["y"] + f["h"]) for f in data["frames"]}
        return self._sheets[path]

    def _load(self, ref: str, flip: bool) -> Image.Image:
        full = self.expand(ref)
        path = self.resolve(full)
        im = Image.open(path).convert("RGBA")
        if "#" in full:
            frame, sheet = full.split("#", 1)[1], path.with_suffix(".json")
            box = self._sheet(sheet).get(frame)
            if box is None:
                raise KeyError(f"Frame '{frame}' not in {sheet.name}")
            im = im.crop(box)
        return ImageOps.mirror(im) if flip else im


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
