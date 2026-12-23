"""scene.json: load it into frozen dataclasses. Structural errors raise SceneError;
content checks (gaps, files, frame bounds) live in validate.py."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


class SceneError(Exception):
    """scene.json is missing a field or has the wrong shape."""


@dataclass(frozen=True)
class Canvas:
    w: int
    h: int
    scale: int
    fps: int

    @property
    def output(self) -> tuple[int, int]:
        return self.w * self.scale, self.h * self.scale


@dataclass(frozen=True)
class Anim:
    frames: str          # sprite-index group name, or a path pattern with {i}
    count: int           # frames to use; 0 = the whole group
    fps: float


@dataclass(frozen=True)
class Actor:
    id: str
    z: int = 0
    sprite: str | None = None
    anim: Anim | None = None
    effect: str | None = None
    x: float | None = None
    y: float | None = None
    path: tuple[tuple[float, ...], ...] = ()   # (t_in_shot, x[, y]) keys
    ease: str = "linear"
    role: str = "prop"                         # "character" joins the overlap check
    offscreen_ok: bool = False
    overlap_ok: bool = False
    flip: bool = False
    params: dict = field(default_factory=dict)
    silhouette: dict | None = None             # {"color": [r,g,b], "rim": [r,g,b]}: one dark shape (draw.silhouette)


@dataclass(frozen=True)
class Shot:
    id: str
    start_s: float
    end_s: float
    background: str | None = None
    camera: dict = field(default_factory=dict)
    canvas: Canvas | None = None
    actors: tuple[Actor, ...] = ()
    text: str | dict = ""
    note: str = ""

    @property
    def length_s(self) -> float:
        return self.end_s - self.start_s


@dataclass(frozen=True)
class Scene:
    id: str
    series: str
    title: str
    canvas: Canvas
    length_s: float
    shots: tuple[Shot, ...]
    audio: dict
    params: dict
    source: Path
    watermark: dict | bool | None = None       # overrides [watermark]; False = off
    label: str | dict = ""                     # series part label, on every frame (see text.draw_label)

    @property
    def folder(self) -> Path:
        return self.source.parent

    @property
    def frame_count(self) -> int:
        return int(round(self.length_s * self.canvas.fps))

    def shot_at(self, t: float) -> Shot:
        for shot in self.shots:
            if shot.start_s <= t < shot.end_s:
                return shot
        return self.shots[-1]

    def shot(self, shot_id: str) -> Shot:
        for shot in self.shots:
            if shot.id == shot_id:
                return shot
        raise KeyError(f"No shot '{shot_id}' in {self.id}")

    def canvas_for(self, shot: Shot) -> Canvas:
        return shot.canvas or self.canvas


def load_scene(path: Path) -> Scene:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SceneError(f"{path} does not exist") from exc
    except json.JSONDecodeError as exc:
        raise SceneError(f"{path} is not valid JSON: {exc}") from exc
    try:
        return _scene(raw, path)
    except (KeyError, TypeError, ValueError) as exc:
        raise SceneError(f"{path.name}: {type(exc).__name__}: {exc}") from exc


def _canvas(raw: dict) -> Canvas:
    return Canvas(int(raw["w"]), int(raw["h"]), int(raw["scale"]), int(raw["fps"]))


def _actor(raw: dict, index: int) -> Actor:
    anim = raw.get("anim")
    return Actor(
        id=raw.get("id", raw.get("effect") or f"actor{index}"),
        z=int(raw.get("z", 0)),
        sprite=raw.get("sprite"),
        anim=Anim(anim.get("sprite") or anim["frames"], int(anim.get("count", 0)), float(anim["fps"])) if anim else None,
        effect=raw.get("effect"),
        x=raw.get("x"),
        y=raw.get("y"),
        path=tuple(tuple(float(v) for v in key) for key in raw.get("path", ())),
        ease=raw.get("ease", "linear"),
        role=raw.get("role", "prop"),
        offscreen_ok=bool(raw.get("offscreen_ok", False)),
        overlap_ok=bool(raw.get("overlap_ok", False)),
        flip=bool(raw.get("flip", False)),
        params=raw.get("params", {}),
        silhouette=_silhouette(raw.get("silhouette")),
    )


def _silhouette(raw) -> dict | None:
    """true, a colour [r, g, b], or {"color", "rim"}; false or missing is None."""
    if not raw:
        return None
    if raw is True:
        return {}
    if isinstance(raw, list):
        return {"color": [int(v) for v in raw]}
    if not isinstance(raw, dict):
        raise ValueError(f"silhouette is true, [r, g, b] or {{color, rim}}, not {raw!r}")
    return {k: [int(v) for v in raw[k]] for k in ("color", "rim") if raw.get(k)}


def _shot(raw: dict) -> Shot:
    return Shot(
        id=raw["id"],
        start_s=float(raw["start_s"]),
        end_s=float(raw["end_s"]),
        background=raw.get("background"),
        camera=raw.get("camera", {}),
        canvas=_canvas(raw["canvas"]) if "canvas" in raw else None,
        actors=tuple(_actor(a, i) for i, a in enumerate(raw.get("actors", ()))),
        text=raw.get("text", ""),
        note=raw.get("note", ""),
    )


def _scene(raw: dict, path: Path) -> Scene:
    return Scene(
        id=raw["id"],
        series=raw["series"],
        title=raw.get("title", raw["id"]),
        canvas=_canvas(raw["canvas"]),
        length_s=float(raw["length_s"]),
        shots=tuple(_shot(s) for s in raw["shots"]),
        audio=raw.get("audio", {}),
        params=raw.get("params", {}),
        source=path.resolve(),
        watermark=raw.get("watermark"),
        label=raw.get("label", ""),
    )
