"""validate_scene: catch problems before rendering. Returns a list of Issue; errors block make."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from kpstudio.draw import Assets
from kpstudio.render import actor_position, load_effects, make_context
from kpstudio.schema import Actor, Canvas, Scene, Shot

EPS = 1e-6
SAMPLE_STEP_S = 0.25


@dataclass(frozen=True)
class Issue:
    level: str      # "error" or "warning"
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.level.upper()} {self.where}: {self.message}"


def validate_scene(scene: Scene, root: Path, default_canvas: dict) -> list[Issue]:
    issues = check_canvas(scene, default_canvas)
    issues += check_timeline(scene)
    assets = Assets(root, scene.folder)
    effects = load_effects(scene)
    for shot in scene.shots:
        issues += check_shot(scene, shot, assets, effects, root)
    issues += check_audio(scene, root)
    if not any(i.level == "error" for i in issues) and effects and hasattr(effects, "checks"):
        issues += [Issue("error", "effects.checks", msg) for msg in effects.checks(make_context(scene, root))]
    return issues


def check_canvas(scene: Scene, default: dict) -> list[Issue]:
    issues = []
    want = Canvas(int(default["w"]), int(default["h"]), int(default["scale"]), int(default["fps"]))
    if scene.canvas != want:
        issues.append(Issue("error", "canvas", f"{scene.canvas} differs from the project default {want}"))
    for shot in scene.shots:
        c = shot.canvas
        if c is None:
            continue
        if c.output != scene.canvas.output:
            issues.append(Issue("error", f"shot {shot.id}", f"canvas {c.w}x{c.h} at {c.scale}x gives "
                                f"{c.output}, not {scene.canvas.output}"))
        if c.fps != scene.canvas.fps:
            issues.append(Issue("error", f"shot {shot.id}", f"fps {c.fps} differs from {scene.canvas.fps}"))
        if not shot.note:
            issues.append(Issue("warning", f"shot {shot.id}", "overrides the canvas; say why in its note"))
    return issues


def check_timeline(scene: Scene) -> list[Issue]:
    issues, cursor = [], 0.0
    ids = [s.id for s in scene.shots]
    if len(set(ids)) != len(ids):
        issues.append(Issue("error", "shots", "shot ids repeat"))
    for shot in scene.shots:
        if shot.end_s <= shot.start_s:
            issues.append(Issue("error", f"shot {shot.id}", "ends before it starts"))
        if abs(shot.start_s - cursor) > EPS:
            kind = "gap" if shot.start_s > cursor else "overlap"
            issues.append(Issue("error", f"shot {shot.id}", f"{kind} at {cursor:g}s (starts {shot.start_s:g}s)"))
        cursor = shot.end_s
    if abs(cursor - scene.length_s) > EPS:
        issues.append(Issue("error", "shots", f"end at {cursor:g}s, length_s is {scene.length_s:g}s"))
    return issues


def actor_refs(actor: Actor) -> list[str]:
    if actor.anim:
        return [actor.anim.frames.format(i=i) for i in range(actor.anim.count)]
    return [actor.sprite] if actor.sprite else []


def check_shot(scene: Scene, shot: Shot, assets: Assets, effects, root: Path) -> list[Issue]:
    issues = []
    canvas = scene.canvas_for(shot)
    if shot.background and not (root / "assets" / "backgrounds" / f"{shot.background}.json").is_file():
        issues.append(Issue("error", f"shot {shot.id}", f"background '{shot.background}' has no assets/backgrounds/{shot.background}.json"))
    if shot.text:
        issues.append(Issue("warning", f"shot {shot.id}", "text is not drawn yet; it is kept as a note"))
    for actor in shot.actors:
        where = f"shot {shot.id} actor {actor.id}"
        kinds = sum(bool(k) for k in (actor.sprite, actor.anim, actor.effect))
        if kinds != 1:
            issues.append(Issue("error", where, "needs exactly one of sprite, anim, effect"))
            continue
        if actor.effect and not (effects and callable(getattr(effects, actor.effect, None))):
            issues.append(Issue("error", where, f"effect '{actor.effect}' is not in effects.py"))
        missing = [r for r in actor_refs(actor) if not assets.exists(r)]
        if missing:
            issues.append(Issue("error", where, f"missing image(s): {', '.join(missing[:3])}"))
            continue
        issues += check_path(actor, shot, where)
        if not actor.effect and not actor.offscreen_ok:
            issues += check_in_frame(actor, shot, canvas, assets, where)
    issues += check_overlaps(shot, assets)
    return issues


def check_path(actor: Actor, shot: Shot, where: str) -> list[Issue]:
    times = [k[0] for k in actor.path]
    if any(len(k) < 2 for k in actor.path):
        return [Issue("error", where, "path keys are [t, x] or [t, x, y]")]
    if times != sorted(times) or any(t < -EPS or t > shot.length_s + EPS for t in times):
        return [Issue("error", where, f"path times must rise within 0..{shot.length_s:g}s of the shot")]
    return []


def sample_times(shot: Shot) -> list[float]:
    n = max(1, int(shot.length_s / SAMPLE_STEP_S))
    return [shot.start_s + shot.length_s * k / n for k in range(n)] + [shot.end_s - EPS]


def actor_box(actor: Actor, shot: Shot, assets: Assets, t: float) -> tuple[int, int, int, int]:
    ref = actor.anim.frame(t) if actor.anim else actor.sprite
    im: Image.Image = assets.img(ref, actor.flip)
    x, y = actor_position(actor, shot, t)
    x, y = int(round(x or 0)), int(round(y or 0))
    bbox = im.getbbox() or (0, 0, 0, 0)
    return x + bbox[0], y + bbox[1], x + bbox[2], y + bbox[3]


def check_in_frame(actor: Actor, shot: Shot, canvas: Canvas, assets: Assets, where: str) -> list[Issue]:
    for t in sample_times(shot):
        x0, y0, x1, y1 = actor_box(actor, shot, assets, t)
        if x0 < 0 or y0 < 0 or x1 > canvas.w or y1 > canvas.h:
            return [Issue("error", where, f"out of frame at {t:.2f}s (box {x0},{y0}-{x1},{y1}); "
                                          "set offscreen_ok for entrances and exits")]
    return []


def check_overlaps(shot: Shot, assets: Assets) -> list[Issue]:
    """Bounding boxes of character sprites must not touch, unless overlap_ok on either."""
    chars = [a for a in shot.actors if a.role == "character" and not a.effect and not a.overlap_ok
             and all(assets.exists(r) for r in actor_refs(a))]
    for i, a in enumerate(chars):
        for b in chars[i + 1:]:
            for t in sample_times(shot):
                ax0, ay0, ax1, ay1 = actor_box(a, shot, assets, t)
                bx0, by0, bx1, by1 = actor_box(b, shot, assets, t)
                if ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1:
                    return [Issue("error", f"shot {shot.id}", f"{a.id} overlaps {b.id} at {t:.2f}s; "
                                  "move one or set overlap_ok")]
    return []


def check_audio(scene: Scene, root: Path) -> list[Issue]:
    issues = []
    tracks = scene.audio.get("tracks", ())
    if not tracks:
        issues.append(Issue("warning", "audio", "no tracks; the short will be silent"))
    for n, track in enumerate(tracks):
        where = f"audio track {n + 1}"
        if not (root / track.get("file", "")).is_file():
            issues.append(Issue("error", where, f"missing file {track.get('file')}"))
        if track.get("start_s", 0) >= scene.length_s:
            issues.append(Issue("error", where, "starts after the short ends"))
    return issues
