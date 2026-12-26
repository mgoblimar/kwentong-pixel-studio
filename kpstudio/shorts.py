"""Shorts as the vault sees them: list, show one, and scaffold scene.json from its note.

A short is known by its note ('<Series>/Shorts/NN Title.md'). Its slug is the note's
`slug:` field, or 'NN-title' made from the file name; its series is the `series:`
field (lowercase), or the folder name without ' Series'.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from kpstudio import gitops, hook, vault
from kpstudio.config import Project, ProjectError
from kpstudio.make import Report, check, rel
from kpstudio.schema import Scene, SceneError, load_scene

SCENE_LINE = re.compile(r"^\s*(\d+)\.\s+(.*?)\s*(?:\((\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*s\))?\s*$")
DEFAULT_LENGTH_S = 12.0


def slugify(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


@dataclass(frozen=True)
class Short:
    note: Path
    series: str
    number: str
    title: str
    slug: str
    status: str
    folder: Path

    @property
    def ref(self) -> str:
        return f"{self.series}/{self.slug}"

    @property
    def scene(self) -> Path:
        return self.folder / "scene.json"


def from_note(project: Project, note: Path) -> Short:
    meta = vault.fields(vault.read(note))
    folder_series = note.parent.parent.name.removesuffix(" Series") if note.parent.name == "Shorts" else note.parent.name
    series = slugify(meta.get("series") or folder_series)
    number = note.stem.split(" ", 1)[0]
    slug = meta.get("slug") or slugify(note.stem)
    return Short(note=note, series=series, number=number, title=note.stem, slug=slug,
                 status=meta.get("status", "") or "-", folder=project.path("shorts") / series / slug)


def all_shorts(project: Project) -> list[Short]:
    return [from_note(project, n) for n in vault.notes(project)]


def resolve(project: Project, ref: str) -> Short:
    """'series/NN-slug', 'NN-slug', or a note title such as '02 Lost in the mall'."""
    key = ref.strip().replace("\\", "/").removesuffix(".md")
    found = [s for s in all_shorts(project)
             if key in (s.ref, s.slug, s.title) or slugify(key) == s.slug]
    if len(found) == 1:
        return found[0]
    if not found:
        raise ProjectError(f"No vault note matches '{ref}'; try list_shorts")
    raise ProjectError(f"'{ref}' matches {len(found)} notes: {', '.join(s.ref for s in found)}")


def exports(project: Project, short: Short) -> Path:
    return project.path("exports") / short.series / short.slug


def list_shorts(project: Project, status: str = "", series: str = "") -> Report:
    report = Report()
    rows = [s for s in all_shorts(project)
            if (not status or s.status == status) and (not series or s.series == slugify(series))]
    for s in rows:
        out = exports(project, s)
        have = [n for n, ok in (("scene", s.scene.is_file()), ("mp4", (out / f"{s.slug}.mp4").is_file()),
                                ("post", (out / "post.md").is_file())) if ok]
        report.add(f"{s.ref:<34} {s.status:<9} {'+'.join(have) or '-'}")
    report.add(f"{len(rows)} short(s)")
    return report


def section(text: str, heading: str) -> list[str]:
    lines = text.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.strip().lower() == f"## {heading}".lower()) + 1
    except StopIteration:
        return []
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("#")), len(lines))
    return [l for l in lines[start:end] if l.strip()]


def bold_line(text: str, label: str) -> str:
    m = re.search(rf"\*\*{re.escape(label)}[^*]*:\*\*\s*(.+)", text)
    return m.group(1).strip() if m else ""


def brief(text: str) -> dict:
    """The parts of a note a scene needs: hook, scenes, catch, assets, sound."""
    return {"hook": bold_line(text, "Hook"),
            "catch": " ".join(section(text, "The catch")),
            "assets": " ".join(section(text, "Assets")),
            "sound": " ".join(section(text, "Sound"))}


MEDIA = ("contact", "mp4", "gif", "post")


def media(project: Project, short: Short) -> dict[str, Path]:
    """The files the web page may show for a short, whether or not they exist yet."""
    out = exports(project, short)
    return {"contact": short.folder / "render" / "contact.png", "mp4": out / f"{short.slug}.mp4",
            "gif": out / f"{short.slug}_preview.gif", "post": out / "post.md"}


@dataclass(frozen=True)
class Details:
    short: Short
    brief: dict
    scenes: list[str]
    scene: Scene | None    # None before new_short
    files: dict[str, Path]  # only the media that exist
    last_render: str
    scene_error: str = ""   # only from details_of(..., strict=False)
    meta: dict[str, str] = field(default_factory=dict)      # the note's frontmatter


def details(project: Project, ref: str) -> Details:
    """One short as data: note brief and scenes, scene.json, existing media, last render."""
    return details_of(project, resolve(project, ref))


def details_of(project: Project, s: Short, strict: bool = True) -> Details:
    """Not strict: a broken scene.json is reported in scene_error, so the web page can still show the short."""
    scene, error = None, ""
    try:
        scene = load_scene(s.scene) if s.scene.is_file() else None
    except SceneError as exc:
        if strict:
            raise
        error = str(exc)
    text = vault.read(s.note)
    log = section(text, vault.LOG_HEADING.removeprefix("## "))
    return Details(short=s, brief=brief(text), scenes=section(text, "Scenes"),
                   scene=scene, scene_error=error, meta=vault.fields(text),
                   files={k: p for k, p in media(project, s).items() if p.is_file()},
                   last_render=log[-1].removeprefix("- ") if log else "")


def shot_line(shot) -> str:
    text = shot.text if isinstance(shot.text, str) else (shot.text or {}).get("text")
    return (f"{shot.id} {shot.start_s:g}-{shot.end_s:g}s, {len(shot.actors)} actor(s)"
            + (f", text '{text}'" if text else ""))


def get_short(project: Project, ref: str) -> Report:
    d = details(project, ref)
    s = d.short
    report = Report(lines=[f"{s.ref}  status {s.status}  note {rel(project, s.note)}",
                           f"hook: {d.brief['hook'] or '-'}", *d.scenes, f"catch: {d.brief['catch'] or '-'}"])
    if d.scene:
        report.add(f"scene.json: {len(d.scene.shots)} shots, {d.scene.length_s:g}s")
        report.lines += [f"  {shot_line(shot)}" for shot in d.scene.shots]
    else:
        report.add(f"scene.json: none yet (new_short {s.slug})")
    files = [p.name for k, p in d.files.items() if k != "contact"]
    report.add(f"exports: {', '.join(files) or 'none'}")
    if d.last_render:
        report.add("last render: " + d.last_render)
    return report


def scene_shots(text: str) -> list[dict]:
    """Numbered '## Scenes' lines -> contiguous shots. Missing timings share the default length."""
    rows = [m for m in (SCENE_LINE.match(l) for l in section(text, "Scenes")) if m]
    if not rows:
        raise ProjectError("the note has no numbered lines under '## Scenes'")
    shots, t = [], 0.0
    even = DEFAULT_LENGTH_S / len(rows)
    for n, m in enumerate(rows, 1):
        end = float(m.group(4)) if m.group(4) else t + even
        if end <= t:
            raise ProjectError(f"scene {n} ends at {end:g}s, not after {t:g}s")
        shots.append({"id": f"s{n}", "start_s": round(t, 3), "end_s": round(end, 3),
                      "background": None, "camera": {}, "actors": [], "text": "", "note": m.group(2)})
        t = end   # the next shot starts where this one ends, so the timeline has no gaps
    return shots


def compact_json(scene: dict) -> str:
    """One line per top-level key and per shot, like Sabit's scene.json: short to read, easy to edit."""
    one = lambda v: json.dumps(v, ensure_ascii=False)
    rows = [f'  "{k}": {one(v)}' for k, v in scene.items() if k != "shots"]
    shots = ",\n".join(f"    {one(shot)}" for shot in scene["shots"])
    rows.insert(list(scene).index("shots"), f'  "shots": [\n{shots}\n  ]')
    return "{\n" + ",\n".join(rows) + "\n}\n"


def new_short(project: Project, ref: str, commit: bool = True) -> Report:
    """Write shorts/<series>/<NN-slug>/scene.json from the note's scenes, then set slug and number."""
    s = resolve(project, ref)
    if s.scene.is_file():
        return Report().fail(f"{rel(project, s.scene)} already exists; edit it instead")
    text = vault.read(s.note)
    shots = scene_shots(text)
    scene = {"id": s.slug, "series": s.series, "title": s.title, "canvas": project.canvas,
             "length_s": shots[-1]["end_s"], "brief": brief(text), "shots": shots,
             "audio": {"music": None, "sfx": []}}
    s.folder.mkdir(parents=True, exist_ok=True)
    s.scene.write_text(compact_json(scene), encoding="utf-8")
    number = str(int(s.number)) if s.number.isdigit() else s.number
    vault.set_fields(s.note, {"slug": s.slug, "number": number})
    _, checked = check(project, s.ref)
    report = Report(lines=[f"wrote {rel(project, s.scene)}: {len(shots)} shots, {scene['length_s']:g}s",
                           "next: fill actors, background, text and audio, then validate_scene"])
    report.lines += checked.lines
    if commit and project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [s.scene, s.note, s.folder / hook.HOOK_FILE], f"feat: scaffold {s.ref}"))
    return report
