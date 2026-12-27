"""validate_scene: catch problems before rendering. Returns a list of Issue; errors block make."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from kpstudio.draw import Assets
from kpstudio.config import Project
from kpstudio.render import actor_position, label_spec, load_effects, make_assets, make_context
from kpstudio import synth, text as captions
from kpstudio.audio import find_sfx
from kpstudio.schema import Actor, Canvas, Scene, Shot
from kpstudio.sprites import now_at

EPS = 1e-6
SAMPLE_STEP_S = 0.25


@dataclass(frozen=True)
class Issue:
    level: str      # "error" or "warning"
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.level.upper()} {self.where}: {self.message}"


def validate_scene(scene: Scene, project: Project) -> list[Issue]:
    root = project.root
    issues = check_canvas(scene, project.canvas)
    issues += check_timeline(scene)
    assets = make_assets(scene, project)
    effects = load_effects(scene)
    for shot in scene.shots:
        issues += check_shot(scene, shot, assets, effects, root)
        issues += check_safe_zone(scene, shot, assets, project)
        issues += check_text(scene, shot, project)
    issues += check_label(scene, project)
    issues += check_audio(scene, root)
    if not any(i.level == "error" for i in issues) and effects and hasattr(effects, "checks"):
        issues += [Issue("error", "effects.checks", msg) for msg in effects.checks(make_context(scene, project))]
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


def actor_refs(actor: Actor, assets: Assets) -> list[str]:
    if actor.anim:
        return assets.anim_refs(actor.anim) or [actor.anim.frames]
    return [actor.sprite] if actor.sprite else []


def check_shot(scene: Scene, shot: Shot, assets: Assets, effects, root: Path) -> list[Issue]:
    issues = []
    canvas = scene.canvas_for(shot)
    if shot.background and not (root / now_at(root, f"assets/backgrounds/{shot.background}.json")).is_file():
        issues.append(Issue("error", f"shot {shot.id}", f"background '{shot.background}' has no assets/backgrounds/{shot.background}.json"))
    for actor in shot.actors:
        where = f"shot {shot.id} actor {actor.id}"
        kinds = sum(bool(k) for k in (actor.sprite, actor.anim, actor.effect))
        if kinds != 1:
            issues.append(Issue("error", where, "needs exactly one of sprite, anim, effect"))
            continue
        if actor.effect and not (effects and callable(getattr(effects, actor.effect, None))):
            issues.append(Issue("error", where, f"effect '{actor.effect}' is not in effects.py"))
        missing = [r for r in actor_refs(actor, assets) if not assets.exists(r)]
        if missing:
            issues.append(Issue("error", where, missing_message(missing, assets)))
            continue
        issues += check_path(actor, shot, where)
        if not actor.effect and not actor.offscreen_ok:
            issues += check_in_frame(actor, shot, canvas, assets, where)
    issues += check_overlaps(shot, assets)
    return issues


def missing_message(missing: list[str], assets: Assets) -> str:
    """Name the missing images; for sprite names, suggest close matches from the index."""
    parts = []
    for ref in missing[:3]:
        hint = assets.index.suggest(ref) if assets.is_name(ref) and assets.index else []
        parts.append(ref + (f" (did you mean {', '.join(hint)}?)" if hint else ""))
    return "missing image(s): " + "; ".join(parts)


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
    ref: Any = assets.anim_frame(actor.anim, t) if actor.anim else actor.sprite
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
             and all(assets.exists(r) for r in actor_refs(a, assets))]
    for i, a in enumerate(chars):
        for b in chars[i + 1:]:
            for t in sample_times(shot):
                ax0, ay0, ax1, ay1 = actor_box(a, shot, assets, t)
                bx0, by0, bx1, by1 = actor_box(b, shot, assets, t)
                if overlaps((ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1)):
                    return [Issue("error", f"shot {shot.id}", f"{a.id} overlaps {b.id} at {t:.2f}s; "
                                  "move one or set overlap_ok")]
    return []


def overlaps(a: tuple, b: tuple) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def outside(box: tuple, safe: tuple) -> bool:
    return box[0] < safe[0] or box[1] < safe[1] or box[2] > safe[2] or box[3] > safe[3]


def check_safe_zone(scene: Scene, shot: Shot, assets: Assets, project: Project) -> list[Issue]:
    """Warn when a character sprite sits where Shorts/TikTok UI covers the frame."""
    canvas = scene.canvas_for(shot)
    safe = project.safe_box(canvas.w, canvas.h)
    for actor in shot.actors:
        if actor.role != "character" or actor.effect or actor.offscreen_ok:
            continue
        if not all(assets.exists(r) for r in actor_refs(actor, assets)):
            continue
        for t in sample_times(shot):
            box = actor_box(actor, shot, assets, t)
            if overlaps(box, (0, 0, canvas.w, canvas.h)) and outside(box, safe):
                return [Issue("warning", f"shot {shot.id} actor {actor.id}",
                              f"in the platform UI zone at {t:.2f}s (safe area {safe})")]
    return []


def check_text(scene: Scene, shot: Shot, project: Project) -> list[Issue]:
    if not shot.text:
        return []
    spec, where = captions.spec_of(shot.text), f"shot {shot.id} text"
    if not spec.get("text"):
        return [Issue("error", where, "text object needs a 'text' field")]
    issues = []
    bad = captions.unknown_chars(spec["text"])
    if bad:
        issues.append(Issue("warning", where, f"no glyph for {''.join(sorted(bad))}; shown as ?"))
    canvas = scene.canvas_for(shot)
    safe = project.safe_box(canvas.w, canvas.h)
    lines, x, y, size = captions.layout(spec, safe)
    bw, bh = captions.block_size(lines, size)
    if outside((x - 1, y - 1, x + bw + 1, y + bh + 1), safe):
        issues.append(Issue("warning", where, f"{len(lines)} line(s) reach outside the safe area {safe}"))
    if any(len(w) > captions.max_chars(safe[2] - safe[0], size) for w in captions.normalize(spec["text"]).split()):
        issues.append(Issue("warning", where, "a word is wider than the frame"))
    return issues


def check_label(scene: Scene, project: Project) -> list[Issue]:
    """The part label: inside the safe zone, in the [series] label_band, clear of captions,
    and the text the series note's label gives for this short's part."""
    from kpstudio import series   # series imports make, which imports this module
    from kpstudio.config import ProjectError
    try:
        found = series.episode_for(project, scene.series, scene.id)
    except (ProjectError, OSError):
        found = None
    issues, spec = [], label_spec(scene, project) if scene.label else {}
    if scene.label and not spec.get("text"):
        return [Issue("error", "label", "label object needs a 'text' field")]
    part = found[1].part if found else None
    if found and part is not None:
        s, e = found
        want = s.label_for(part)
        if not scene.label:
            issues.append(Issue("warning", "label", f"part {e.part} of {s.key} has no label; add \"label\": \"{want}\""))
        elif captions.normalize(spec["text"]) != captions.normalize(want):
            issues.append(Issue("error", "label", f"'{spec['text']}' does not match the note: part {e.part} of "
                                                  f"{s.parts or '?'} is '{want}'"))
    elif scene.label and not found:
        issues.append(Issue("warning", "label", f"no series note with 'kind: series' for {scene.series}, so the part is not checked"))
    if not scene.label:
        return issues
    bad = captions.unknown_chars(spec["text"])
    if bad:
        issues.append(Issue("warning", "label", f"no glyph for {''.join(sorted(bad))}; shown as ?"))
    safe = project.safe_box(scene.canvas.w, scene.canvas.h)
    box = captions.label_box(spec, safe)
    if outside(box, safe):
        issues.append(Issue("error", "label", f"box {box} reaches outside the safe area {safe}"))
    scale, (top, bottom) = scene.canvas.scale, series.label_settings(project)[1]
    if box[1] * scale < top or box[3] * scale > bottom:
        issues.append(Issue("warning", "label", f"sits at {box[1] * scale}-{box[3] * scale} px of the "
                                                f"{scene.canvas.output[1]} px frame, not within {top}-{bottom} px"))
    for shot in scene.shots:
        text = captions.spec_of(shot.text) if shot.text else {}
        if text.get("text") and scene.canvas_for(shot) == scene.canvas and overlaps(captions.label_box(text, safe), box):
            issues.append(Issue("warning", f"shot {shot.id} text", "overlaps the part label; give the caption a lower y"))
    return issues


def check_audio(scene: Scene, root: Path) -> list[Issue]:
    issues = []
    tracks = scene.audio.get("tracks", ())
    if not (tracks or scene.audio.get("music") or scene.audio.get("sfx")):
        issues.append(Issue("warning", "audio", "no tracks; the short will be silent"))
    music = scene.audio.get("music")
    if music and "file" not in music and (music.get("preset") not in synth.STYLES
                                          or music.get("mood", "minor") not in synth.MOODS):
        issues.append(Issue("error", "audio music", f"preset '{music.get('preset')}'/'{music.get('mood', 'minor')}': "
                            f"presets {', '.join(synth.STYLES)}; moods {', '.join(synth.MOODS)}"))
    for item in scene.audio.get("sfx", ()):
        name = item.get("file") or item.get("name")
        known = (root / now_at(root, item["file"])).is_file() if "file" in item else (
            item.get("name") in synth.SFX_NAMES or find_sfx(root, item.get("name", "")) is not None)
        if not known:
            issues.append(Issue("error", f"sfx {name}", "not in assets/audio/sfx and not a generated effect; see list_sounds"))
        elif item.get("at_s", 0) >= scene.length_s:
            issues.append(Issue("error", f"sfx {name}", "starts after the short ends"))
    for n, track in enumerate(tracks):
        where = f"audio track {n + 1}"
        if not (root / now_at(root, track.get("file", ""))).is_file():
            issues.append(Issue("error", where, f"missing file {track.get('file')}"))
        if track.get("start_s", 0) >= scene.length_s:
            issues.append(Issue("error", where, "starts after the short ends"))
    return issues
