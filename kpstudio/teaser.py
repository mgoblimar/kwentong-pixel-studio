"""Teasers and trailers: creatures drawn as one dark shape, from the series data.

kpstudio.toml [creatures]: one entry per creature, keyed by its name in slug form
("White Lady" is white-lady): sprite (a sprite name or path) and sound (its signature
sound, an sfx name). [teaser]: length_s (1.75), background (a background name; none is a
black frame), color and rim of the silhouette (rim = false for none), y (native px where
the silhouette's feet sit; the line goes under it).

teaser <short>: appends the shot "teaser" to the part's scene.json, or replaces it: the next
part's first creature (on the last part, the series note's finale_creature) as a silhouette,
the follow line (or finale line) under it, and the creature's sound at its start.
trailer <series>: writes shorts/<series>/00-trailer/scene.json and the note
'<series folder>/Shorts/00 Trailer.md' (kind: trailer) from the series note's trailer beats
and every part's creature. Never overwrites either; --dry-run only shows them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from PIL import Image

from kpstudio import gitops, series, sprites, vault
from kpstudio.config import Project
from kpstudio.draw import SHADE
from kpstudio.make import Report, check, rel
from kpstudio.schema import SceneError, load_scene
from kpstudio.shorts import SCENE_LINE, Short, brief, compact_json, resolve, slugify

TEASER_ID = "teaser"
LENGTH_S = 1.75
RIM = (72, 64, 104)
FEET_Y = 128                 # native px: the silhouette's bottom edge
TOP_Y = 40                   # native px: a tall silhouette stops here, under the part label
LINE_GAP = 6
GUESS_SIZE = (48, 48)        # for a sprite not drawn yet
TRAILER_SLUG = "00-trailer"
TRAILER_TITLE = "00 Trailer"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DEFAULT_BEATS = [("Opening shot", 0.0, 3.0),
                 ("One cut per part: each creature's silhouette with its signature sound", 3.0, 14.0),
                 ("The screen goes dark", 14.0, 17.0),
                 ('Title card with "Part 1 on [day]"', 17.0, 20.0)]


@dataclass(frozen=True)
class Creature:
    name: str
    key: str
    sprite: str
    sound: str


def creature(project: Project, name: str) -> Creature | None:
    """The [creatures] entry for a creature name, or None."""
    key = slugify(name)
    entry = project.settings.get("creatures", {}).get(key)
    if not isinstance(entry, dict) or not entry.get("sprite"):
        return None
    return Creature(name=name, key=key, sprite=entry["sprite"], sound=entry.get("sound", ""))


def missing_creature(name: str) -> str:
    return f"no [creatures] entry for {name}: add {slugify(name)} = {{ sprite = \"...\", sound = \"...\" }} to kpstudio.toml"


def settings(project: Project) -> dict:
    cfg = project.settings.get("teaser", {})
    rim = cfg.get("rim", RIM)
    return {"length_s": float(cfg.get("length_s", LENGTH_S)), "background": cfg.get("background") or None,
            "color": [int(v) for v in cfg.get("color", SHADE)], "rim": [int(v) for v in rim] if rim else None,
            "feet": int(cfg.get("y", FEET_Y))}


def sprite_size(project: Project, sprite: str) -> tuple[int, int] | None:
    entry = sprites.load(project.root, project.settings).entry(sprite)
    if entry and "w" in entry:
        return entry["w"], entry["h"]
    path = project.root / sprites.now_at(project.root, entry["ref"] if entry else sprite)
    if (entry or "/" in sprite) and path.is_file():
        with Image.open(path) as im:
            return im.size
    return None


def silhouette_actor(project: Project, actor_id: str, sprite: str, cfg: dict) -> tuple[dict, bool]:
    """A centred silhouette actor standing on cfg['feet'], and whether its sprite is drawn yet
    (if not, it is placed as GUESS_SIZE)."""
    size = sprite_size(project, sprite)
    w, h = size or GUESS_SIZE
    canvas = project.canvas
    x0, _, x1, _ = project.safe_box(int(canvas["w"]), int(canvas["h"]))
    shade = {"color": cfg["color"], **({"rim": cfg["rim"]} if cfg["rim"] else {})}
    return {"id": actor_id, "sprite": sprite, "x": (x0 + x1 - w) // 2, "y": max(TOP_Y, cfg["feet"] - h),
            "silhouette": shade}, size is not None


def fill(line: str, part: int, parts: int) -> str:
    return line.replace("{next}", str(part + 1)).replace("{n}", str(part)).replace("{parts}", str(parts))


def shot_sprite(short: Short, teaser: str) -> str:
    """The first sprite in the shot a teaser value such as 's3' or '03-sigbin/s3' names, or ''."""
    if teaser in ("", "auto"):
        return ""
    try:
        shot = load_scene(short.scene).shot(teaser.rpartition("/")[2])
    except (SceneError, KeyError):
        return ""
    actors = sorted(shot.actors, key=lambda a: a.role != "character")
    return next((a.sprite for a in actors if a.sprite), "")


def add_teaser(project: Project, ref: str, commit: bool = True) -> Report:
    """Append (or replace) the teaser shot at the end of a part's scene.json, then validate and commit it."""
    short = resolve(project, ref)
    if not short.scene.is_file():
        return Report().fail(f"{short.ref} has no scene.json yet; run kpstudio new {short.slug} first")
    found = series.episode_for(project, short.series, short.slug)
    part = found[1].part if found else None
    if not found or part is None:
        return Report().fail(f"{short.ref} is not a numbered part of a series note (kind: series)")
    s, ep = found
    teaser = ep.meta.get("teaser", "")
    if teaser == "none":
        return Report().fail(f"{short.slug} says teaser: none; set teaser=auto first")
    finale = bool(s.parts) and part >= s.parts
    if finale:
        if not s.finale_creature:
            return Report().fail("the series note has no finale_creature (the season 2 creature, such as Kapre)")
        name, line, from_shot = s.finale_creature, s.finale_line, ""
    else:
        nxt = next((e for e in series.episodes(project, s) if e.part == part + 1), None)
        if not nxt:
            return Report().fail(f"part {part + 1} of {s.key} has no note")
        if not nxt.creature:
            return Report().fail(f"{nxt.short.slug} has no creature: field")
        name, line, from_shot = nxt.creature[0], s.follow_line, shot_sprite(nxt.short, teaser)
    c = creature(project, name)
    if c is None and not from_shot:
        return Report().fail(missing_creature(name))

    raw = json.loads(short.scene.read_text(encoding="utf-8"))
    shots = raw.setdefault("shots", [])
    at = [i for i, shot in enumerate(shots) if shot.get("id") == TEASER_ID]
    if at and at[0] != len(shots) - 1:
        return Report().fail(f"shot {TEASER_ID} is not the last shot of {short.slug}; move it to the end or remove it")
    start = float(shots.pop()["start_s"]) if at else float(raw["length_s"])
    cfg = settings(project)
    end = round(start + cfg["length_s"], 3)
    sprite = from_shot or (c.sprite if c else "")
    actor, drawn = silhouette_actor(project, "teaser_silhouette", sprite, cfg)
    size = sprite_size(project, sprite) or GUESS_SIZE
    line = fill(line, part, s.parts)
    what = "season 2" if finale else f"part {part + 1}"
    shots.append({"id": TEASER_ID, "start_s": round(start, 3), "end_s": end, "background": cfg["background"],
                  "camera": {}, "actors": [actor],
                  "text": {"text": line, "y": actor["y"] + size[1] + LINE_GAP} if line else "",
                  "note": f"teaser: {name} silhouette ({what}), written by kpstudio teaser"})
    audio = raw.setdefault("audio", {})
    sfx = [x for x in audio.get("sfx", []) if x.get("shot") != TEASER_ID]
    sound = c.sound if c else ""
    if sound:
        sfx.append({"name": sound, "at_s": round(start, 3), "shot": TEASER_ID})
    audio["sfx"] = sfx
    raw["length_s"] = end
    short.scene.write_text(compact_json(raw), encoding="utf-8")

    report = Report(lines=[f"{rel(project, short.scene)}: {'replaced' if at else 'added'} shot {TEASER_ID} "
                           f"{start:g}-{end:g}s: {name} silhouette ({sprite}), sound {sound or 'none'}, line '{line or '-'}'"])
    if not drawn:
        report.add(f"sprite {sprite} is not drawn yet; placed as {GUESS_SIZE[0]}x{GUESS_SIZE[1]}, run teaser again once it is")
    if not line:
        report.add(f"the series note has no {'finale_line' if finale else 'follow_line'}; the teaser has no line")
    report.lines += check(project, short.ref)[1].lines
    if commit and project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [short.scene], f"feat: {short.slug} teaser ({name})"))
    return report


def heading_section(text: str, prefix: str) -> list[str]:
    """Non-empty lines under the first '## <prefix>...' heading, up to the next heading."""
    lines = text.splitlines()
    start = next((i + 1 for i, l in enumerate(lines) if l.strip().lower().startswith(f"## {prefix}".lower())), None)
    if start is None:
        return []
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("#")), len(lines))
    return [l for l in lines[start:end] if l.strip()]


def trailer_plan(text: str) -> tuple[list[tuple[str, float, float]], str]:
    """Timed beats and the pinned comment from the series note's '## Trailer' section (defaults if it has none)."""
    lines = heading_section(text, "Trailer")
    beats = [(m.group(2), float(m.group(3)), float(m.group(4)))
             for m in (SCENE_LINE.match(l) for l in lines) if m and m.group(3)]
    pinned = next((m.group(1).strip() for m in (re.search(r"Pinned comment:\**\s*(.+)", l) for l in lines) if m), "")
    return beats or DEFAULT_BEATS, pinned


def short_day(day: date) -> str:
    return f"{series.DAYS[day.weekday()]} {MONTHS[day.month - 1]} {day.day}"


@dataclass
class TrailerDraft:
    series: series.Series
    note: Path
    scene_path: Path
    note_text: str
    scene: dict
    notes: list[str]


def draft_trailer(project: Project, name: str) -> TrailerDraft:
    s = series.find_series(project, name)
    eps = series.episodes(project, s)
    t = series.trailer_of(project, s, eps)
    text = vault.read(s.note)
    beats, pinned = trailer_plan(text)
    day = short_day(t.part1) if t and t.part1 else "[day]"
    beats = [(b.replace("[day]", day), a, z) for b, a, z in beats]
    cuts_at = next((i for i, (b, _, _) in enumerate(beats) if "silhouette" in b.lower()), None)
    cast = [(e.part, e.creature[0]) for e in eps if e.creature and e.part is not None]
    cfg, notes = settings(project), []
    if cuts_at is None:
        notes.append("no trailer beat mentions a silhouette, so there are no creature cuts")
    if not cast:
        notes.append(f"no part of {s.key} has a creature: field, so there are no creature cuts")

    shots, sfx, cut_lines, undrawn = [], [], [], []
    for i, (beat, a, z) in enumerate(beats, 1):
        if i - 1 == cuts_at and cast:
            step = (z - a) / len(cast)
            for k, (part, who) in enumerate(cast):
                c0, c1 = round(a + k * step, 3), round(a + (k + 1) * step, 3)
                c = creature(project, who)
                shot = {"id": f"c{part}", "start_s": c0, "end_s": c1, "background": cfg["background"], "camera": {},
                        "actors": [], "text": "", "note": f"part {part}: {who} silhouette"}
                if c:
                    actor, drawn = silhouette_actor(project, f"silhouette_{c.key}", c.sprite, cfg)
                    shot["actors"].append(actor)
                    undrawn += [] if drawn else [c.sprite]
                    if c.sound:
                        sfx.append({"name": c.sound, "at_s": c0})
                else:
                    notes.append(missing_creature(who))
                shots.append(shot)
                cut_lines.append(f"- Part {part}: {who} · sprite {c.sprite if c else 'none'} · "
                                 f"sound {(c.sound if c else '') or 'none'} ({c0:g}-{c1:g} s)")
            continue
        last = i == len(beats)
        card = f"{s.title}\nPart 1 on {day}" if t and t.part1 else s.title
        shots.append({"id": f"s{i}", "start_s": a, "end_s": z, "background": None, "camera": {}, "actors": [],
                      "text": {"text": card, "y": 96} if last else "", "note": beat})

    if undrawn:
        notes.append(f"{len(undrawn)} sprite(s) not drawn yet, placed as {GUESS_SIZE[0]}x{GUESS_SIZE[1]} "
                     f"(adjust x and y in scene.json once drawn): {', '.join(undrawn)}")
    length = beats[-1][2]
    when = series.trailer_text(t, s).split(";")[0] if t else "not set (trailer: YYYY-MM-DD in the series note)"
    hook = beats[0][0].rstrip(".") + "."
    front = vault.fields(text)
    note_lines = ["---", "kind: trailer", f"series: {vault.scalar(front.get('series') or s.key)}", f"slug: {TRAILER_SLUG}",
                  "status: scripted", "pinned_youtube:", "pinned_tiktok:", "---", f"# {TRAILER_TITLE}", "",
                  f"**Title:** {s.title} (trailer)  ", f"**Length:** {length:g} s · **Posts:** {when}", "",
                  f"**Hook (first second):** {hook}", "", "## Scenes",
                  *[f"{i}. {b} ({a:g}-{z:g} s)" for i, (b, a, z) in enumerate(beats, 1)], ""]
    if cut_lines:
        note_lines += ["## Silhouettes", *cut_lines, ""]
    note_lines += ["## Sound", "Each creature's signature sound on its cut; music not chosen yet", "",
                   "## Community", f"- **Pinned comment:** {pinned}", "",
                   "## Checklist", "- [ ] Silhouette sprites and sounds ready", "- [ ] Opening and title card animated",
                   "- [ ] Reviewed on a phone", "- [ ] Posted on YouTube Shorts", "- [ ] Posted on TikTok",
                   "- [ ] Pinned comment posted", ""]
    note_text = "\n".join(note_lines)
    folder = project.path("shorts") / s.key / TRAILER_SLUG
    scene = {"id": TRAILER_SLUG, "series": s.key, "title": TRAILER_TITLE, "canvas": project.canvas,
             "length_s": length, "brief": brief(note_text), "shots": shots, "audio": {"music": None, "sfx": sfx}}
    return TrailerDraft(series=s, note=s.note.parent / "Shorts" / f"{TRAILER_TITLE}.md", scene_path=folder / "scene.json",
                        note_text=note_text, scene=scene, notes=notes)


def write_trailer(project: Project, name: str, dry_run: bool = False, commit: bool = True) -> Report:
    """The trailer note and scene.json from the series data. dry_run shows them and writes nothing."""
    d = draft_trailer(project, name)
    existing = series.trailer_short(project, d.series)
    taken = [p for p in (d.note, d.scene_path) if p.exists()] + ([existing.note] if existing else [])
    if taken and not dry_run:
        return Report().fail(f"the trailer already exists ({', '.join(sorted({rel(project, p) for p in taken}))}); "
                             "edit it instead")
    shots = d.scene["shots"]
    summary = (f"{rel(project, d.scene_path)}: {len(shots)} shots, {d.scene['length_s']:g}s, "
               f"{sum(bool(x['actors']) for x in shots)} silhouette(s), {len(d.scene['audio']['sfx'])} sound(s)")
    if dry_run:
        report = Report(lines=["dry run: nothing written", f"note {rel(project, d.note)}:", *d.note_text.splitlines(),
                               f"scene {summary}", *d.notes])
        if taken:
            report.add(f"already exists: {', '.join(sorted({rel(project, p) for p in taken}))}")
        return report
    d.note.parent.mkdir(parents=True, exist_ok=True)
    d.note.write_text(d.note_text, encoding="utf-8", newline="\n")
    d.scene_path.parent.mkdir(parents=True, exist_ok=True)
    d.scene_path.write_text(compact_json(d.scene), encoding="utf-8")
    report = Report(lines=[f"wrote {rel(project, d.note)}", f"wrote {summary}", *d.notes])
    if d.note not in vault.notes(project):
        report.add(f"{rel(project, d.note)} is outside [vault] notes, so it is not listed as a short")
    report.lines += check(project, f"{d.series.key}/{TRAILER_SLUG}")[1].lines
    if commit and project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [d.note, d.scene_path], f"feat: {d.series.key} trailer"))
    return report
