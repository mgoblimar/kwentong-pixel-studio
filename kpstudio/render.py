"""Compose native-size frames from a Scene, write them to disk, and build the contact sheet."""

from __future__ import annotations

import importlib.util
import random
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from types import ModuleType

import numpy as np
from PIL import Image, ImageDraw

from kpstudio import sprites
from kpstudio.config import Project

from kpstudio.draw import SHADE, Assets, draw_background, ease, paste
from kpstudio.text import draw_caption, draw_label, scaled, spec_of
from kpstudio.schema import Actor, Scene, Shot

EFFECTS_FILE = "effects.py"


@dataclass
class Context:
    """What an effect sees. `state` is cleared every frame; effects drawn earlier
    (lower z) can leave values there for later ones, such as a prop's position."""

    scene: Scene
    assets: Assets
    root: Path
    project: Project | None = None
    shot: Shot | None = None
    background: dict | None = None
    frame: int = 0
    state: dict = field(default_factory=dict)

    @property
    def params(self) -> dict:
        return self.scene.params

    def img(self, ref: str, flip: bool = False) -> Image.Image:
        return self.assets.img(ref, flip)


@dataclass(frozen=True)
class ActorState:
    """An actor at time t: position from x/y or its path, and progress p through the shot."""

    actor: Actor
    shot: Shot
    x: float | None
    y: float | None
    p: float

    @property
    def params(self) -> dict:
        return self.actor.params


def load_effects(scene: Scene) -> ModuleType | None:
    path = scene.folder / EFFECTS_FILE
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(f"kp_effects_{scene.id.replace('-', '_')}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def actor_position(actor: Actor, shot: Shot, t: float) -> tuple[float | None, float | None]:
    """x, y from the actor's path keys (seconds into the shot) or its fixed x/y."""
    x, y = actor.x, actor.y
    keys = actor.path
    if not keys:
        return x, y
    local = t - shot.start_s
    k0, k1 = keys[0], keys[-1]
    for a, b in zip(keys, keys[1:]):
        if local < b[0]:
            k0, k1 = a, b
            break
    span = k1[0] - k0[0]
    p = ease(actor.ease, (local - k0[0]) / span) if span else 1.0
    x = k0[1] + (k1[1] - k0[1]) * p
    if len(k0) > 2 and len(k1) > 2:
        y = k0[2] + (k1[2] - k0[2]) * p
    return x, y


def draw_actor(ctx: Context, canvas: Image.Image, effects: ModuleType | None, state: ActorState, t: float) -> None:
    actor = state.actor
    if actor.effect:
        getattr(effects, actor.effect)(ctx, canvas, t, state)
        return
    ref: Any = ctx.assets.anim_frame(actor.anim, t) if actor.anim else actor.sprite
    shade = actor.silhouette
    if shade is None:
        paste(canvas, ctx.img(ref, actor.flip), state.x or 0, state.y or 0)
        return
    rim = shade.get("rim")
    im = ctx.assets.shape(ref, actor.flip, shade.get("color", SHADE), rim)
    paste(canvas, im, (state.x or 0) - (1 if rim else 0), (state.y or 0) - (1 if rim else 0))


def apply_camera(world: Image.Image, camera: dict, frame: int) -> Image.Image:
    """Shake: offset the view by up to `shake` px, held for `hold` frames. The edge the
    shake exposes repeats the outermost pixels ("edge": "repeat", the default), or
    stays black ("edge": "black", how 01 Sabit was approved)."""
    shake = int(camera.get("shake", 0))
    if not shake:
        return world
    margin = shake + 1
    w, h = world.size
    if camera.get("edge", "repeat") == "repeat":
        canvas = Image.fromarray(np.pad(np.asarray(world), ((margin, margin), (margin, margin), (0, 0)), mode="edge"))
    else:
        canvas = Image.new("RGBA", (w + margin * 2, h + margin * 2))
        canvas.alpha_composite(world, (margin, margin))
    rng = random.Random(frame // int(camera.get("hold", 2)))
    dx, dy = rng.randint(-shake, shake), rng.randint(-shake, shake)
    return canvas.crop((margin + dx, margin + dy, margin + dx + w, margin + dy + h))


def render_frame(ctx: Context, effects: ModuleType | None, index: int) -> Image.Image:
    scene = ctx.scene
    t = index / scene.canvas.fps
    shot = scene.shot_at(t)
    canvas_spec = scene.canvas_for(shot)
    ctx.shot, ctx.frame, ctx.state = shot, int(t * canvas_spec.fps), {}
    ctx.background = ctx.assets.background(shot.background) if shot.background else None
    world = Image.new("RGBA", (canvas_spec.w, canvas_spec.h))
    if ctx.background:
        draw_background(world, ctx.assets, ctx.background, t)
    for actor in sorted(shot.actors, key=lambda a: a.z):
        x, y = actor_position(actor, shot, t)
        p = (t - shot.start_s) / shot.length_s
        draw_actor(ctx, world, effects, ActorState(actor, shot, x, y, p), t)
    frame = apply_camera(world, shot.camera, ctx.frame)
    safe = ctx.project.safe_box(canvas_spec.w, canvas_spec.h) if ctx.project else (2, 2, canvas_spec.w - 2, canvas_spec.h - 2)
    if shot.text:
        draw_caption(frame, shot.text, t - shot.start_s, safe)
    if scene.label:
        draw_label(frame, scaled(label_spec(scene, ctx.project), scene.canvas.scale / canvas_spec.scale), safe)
    return frame.convert("RGB")


def label_spec(scene: Scene, project: Project | None) -> dict:
    """The scene's part label with its y filled in (native pixels of the scene canvas)."""
    from kpstudio.series import LABEL_Y, label_settings   # series imports make, which imports this module
    spec = spec_of(scene.label)
    spec.setdefault("y", label_settings(project)[0] if project else LABEL_Y)
    return spec


def make_assets(scene: Scene, project: Project) -> Assets:
    return Assets(project.root, scene.folder, lambda: sprites.load(project.root, project.settings))


def make_context(scene: Scene, project: Project) -> Context:
    return Context(scene=scene, assets=make_assets(scene, project), root=project.root, project=project)


def render_frames(scene: Scene, project: Project, out_dir: Path) -> int:
    """Write every native-size frame as out_dir/NNNN.png. Returns the frame count."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    ctx, effects = make_context(scene, project), load_effects(scene)
    for i in range(scene.frame_count):
        render_frame(ctx, effects, i).save(out_dir / f"{i:04d}.png", compress_level=1)
    return scene.frame_count


def contact_times(scene: Scene, step_s: float) -> list[int]:
    """Frame indexes: every step_s, each shot's first frame, and the last frame."""
    fps, last = scene.canvas.fps, scene.frame_count - 1
    picks = {min(last, int(round(k * step_s * fps))) for k in range(int(scene.length_s / step_s) + 1)}
    picks |= {int(round(s.start_s * fps)) for s in scene.shots} | {last}
    return sorted(picks)


def contact_sheet(scene: Scene, frames_dir: Path, out: Path, step_s: float = 1.0, columns: int = 6) -> Path:
    """One PNG grid of frames scaled to a quarter of the output size, labelled with time and shot."""
    tw, th = scene.canvas.output[0] // 4, scene.canvas.output[1] // 4
    picks = contact_times(scene, step_s)
    label_h, gap = 12, 4
    rows = -(-len(picks) // columns)
    sheet = Image.new("RGB", (columns * (tw + gap) + gap, rows * (th + label_h + gap) + gap), (40, 40, 48))
    draw = ImageDraw.Draw(sheet)
    fps = scene.canvas.fps
    for n, i in enumerate(picks):
        im = Image.open(frames_dir / f"{i:04d}.png")
        thumb = im.resize((tw, th), Image.Resampling.NEAREST)
        x, y = gap + (n % columns) * (tw + gap), gap + (n // columns) * (th + label_h + gap)
        sheet.paste(thumb, (x, y + label_h))
        draw.text((x, y), f"{i / fps:5.2f}s  {scene.shot_at(i / fps).id}", fill=(230, 230, 230))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out
