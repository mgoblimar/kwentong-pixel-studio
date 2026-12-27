"""kpstudio assets-tidy: which files break the format of assets/ (assetformat.py), what each should be called and who names it.

The plan writes nothing. A file moves only when its new path is certain and no code names it, because code is never
rewritten: an effects.py or a rig's .py that spells out a path, or builds one that fits, keeps the file where it is.
Files of the same name beside it (a sound's .txt note, a sheet's .json) move along, and the frames of one animation
move together or not at all.

write() is for after the owner's go. Open shorts get the new names. A short that is posted, approved or without a note
keeps its scene.json; what it names goes into assets/moved.toml, which sprites.py reads. Every short is validated and
everything it names is compared before and after; if anything changed, the moves are taken back.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from kpstudio import assetformat, assets, dance, dance_check, gitops, posting, shorts, sprites, vault
from kpstudio.audio import find_sfx
from kpstudio.config import CONFIG_NAME, Project
from kpstudio.golden import GOLDEN_FILE
from kpstudio.make import Report
from kpstudio.render import make_assets
from kpstudio.schema import load_scene
from kpstudio.validate import validate_scene

NAMED_BY = {"sprite": "image", "frames": "anim", "background": "background", "name": "sound", "sound": "sound"}      # key -> what its value names
MOST_FRAMES = 100
Refs = set[tuple[str, str]]             # ("path", "assets/props/a.png"), ("image", "a"), ("anim", "run"), ("sound", "thud")


@dataclass(frozen=True)
class Item:
    path: str
    problems: list[str]
    new: str = ""                       # "" while it needs a name from the owner, or stays
    note: str = ""                      # why it stays
    named: list[str] = field(default_factory=list)      # files that name it
    along: dict[str, str] = field(default_factory=dict)  # same-named files beside it -> their new path


@dataclass(frozen=True)
class Code:
    """What one short's effects.py, or one rig's .py, may load."""
    path: str
    exact: frozenset[str]
    strings: frozenset[str]             # the same and the patterns, as text
    patterns: tuple[re.Pattern, ...]    # with enough of the file's name in them to tell
    folders: tuple[re.Pattern, ...]     # a path whose whole name is a value: f"assets/props/{name}.png"
    words: frozenset[str]               # what the short's scene.json could hand it as that value


# ---------- who names what

def refs_in(value: Any, key: str = "") -> Iterator[tuple[str, str]]:
    """Every asset a JSON or TOML file names. A bare name counts only under a key that takes one."""
    if isinstance(value, str):
        if "/" in value:
            yield "path", value
        elif value and key in NAMED_BY:
            yield NAMED_BY[key], value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from refs_in(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from refs_in(v, key)


def data_files(project: Project) -> list[Path]:
    """Every settings-like file that can name an asset."""
    root, folder = project.root, project.path("assets")
    found = [*project.path("shorts").glob("*/*/scene.json"), *project.path("shorts").glob("**/*.toml"), root / CONFIG_NAME, folder / assets.CATALOG]
    found += [p for p in folder.rglob("*.json") if not assetformat.untouched(rel(project, p)) and p.name != sprites.INDEX_FILE]
    return sorted(p for p in found if p.is_file() and "ref" not in p.relative_to(root).parts)


def rel(project: Project, path: Path) -> str:
    return path.relative_to(project.root).as_posix()


def parsed(path: Path, text: str | None = None) -> Any:
    text = path.read_text(encoding="utf-8") if text is None else text
    return tomllib.loads(text) if path.suffix == ".toml" else json.loads(text)


def named_in(project: Project) -> dict[str, Refs]:
    found = {}
    for path in data_files(project):
        try:
            found[rel(project, path)] = set(refs_in(parsed(path)))
        except (OSError, ValueError):
            continue                    # validate reports a broken scene.json
    return found


def file_part(pattern: str) -> str:
    """The letters a pattern gives of the file's own name."""
    return re.sub(r"\{[^}]*\}", "", pattern.rsplit("/", 1)[-1].removesuffix(".png").removesuffix(".wav").removesuffix(".json"))


def regex(pattern: str) -> re.Pattern:
    return re.compile(".*".join(re.escape(part) for part in re.split(r"\{[^}]*\}", pattern)))


def code_of(project: Project, path: Path) -> Code:
    strings = {s for s in assets.code_strings(path) if len(s) < 200 and "\n" not in s}
    made = {s for s in strings if "{" in s}
    scene = path.with_name("scene.json")
    try:
        words = assets.strings_in(parsed(scene)) if scene.is_file() else set()
    except (OSError, ValueError):
        words = set()
    return Code(rel(project, path), frozenset(strings - made), frozenset(strings), tuple(regex(s) for s in made if len(file_part(s)) >= 3),
                tuple(regex(s) for s in made if len(file_part(s)) < 3 and s.startswith("assets/") and re.search(r"\.\w+$", s)), frozenset(words))


def codes(project: Project) -> list[Code]:
    """Code that draws a short. The Python in a short's ref/ or in reference/ does not."""
    found = [p for p in project.path("shorts").glob("**/*.py") if "ref" not in p.relative_to(project.root).parts]
    found += (project.path("assets") / "rigs").glob("*.py")
    return [code_of(project, p) for p in sorted(found)]


def tools(project: Project) -> list[Code]:
    """The project's other scripts. They made or read assets once; they are named in the table, and are no reason to stay."""
    listed = gitops.run(project.root, "ls-files", "--", "*.py").stdout.splitlines()
    own = [project.root / p for p in listed if not p.startswith(("assets/", "shorts/"))]
    return [code_of(project, p) for p in own if p.is_file()]


def code_names(code: Code, path: str) -> str:
    """'' or 'names it', or 'may name it' when it picks any file of the folder."""
    file = Path(path)
    names = {path, file.name, *([file.stem] if file.suffix == ".png" else [])}
    if group := sprites.FRAME_RE.match(file.stem):
        names.add(group.group(1))
    if names & code.exact or file.stem in code.words and any(p.fullmatch(path) for p in code.folders):
        return "names it"
    if any(p.fullmatch(n) for p in code.patterns for n in (path, file.stem)):
        return "names it"
    # f"{folder}_clap_0.png" says nothing about the folder, so the code has to mention that somewhere
    if any(p.fullmatch(file.name) for p in code.patterns) and any(file.parent.name in s for s in (*code.strings, *code.words)):
        return "names it"
    return "may name it" if any(p.fullmatch(path) for p in code.folders) else ""


def refs_to(path: str) -> Refs:
    """Every way a scene, a background, a rig or a setting can name this file."""
    file, found = Path(path), {("path", path)}
    if path.startswith("assets/backgrounds/") and file.suffix == ".json":
        found.add(("background", file.stem))
    if path.startswith("assets/audio/sfx/") and file.suffix == ".wav":
        found.add(("sound", file.stem))
    if file.suffix == ".png":
        found |= {("image", file.stem), ("image", f"{file.parent.name}/{file.stem}"), ("path", f"{file.parent.name}/{file.stem}")}
        if m := sprites.FRAME_RE.match(file.stem):
            found |= {("anim", m.group(1)), ("anim", f"{m.group(1)}_{{i}}"), ("path", f"{file.parent.as_posix()}/{m.group(1)}_{{i}}.png")}
    return found


def names_file(refs: Refs, path: str) -> bool:
    return bool(refs & refs_to(path)) or any(kind == "path" and value.startswith(f"{path}#") for kind, value in refs)


# ---------- the plan

def listed(project: Project) -> list[str]:
    """The files the format is about: images, sounds and palettes, and the .json and .py of backgrounds and rigs."""
    folder = project.path("assets")
    found = assets.files_in(folder)
    found += [p for sub in ("backgrounds", "rigs") for p in (folder / sub).glob("*") if p.suffix in (".json", ".py")]
    return sorted({rel(project, p) for p in found})


def beside(project: Project, path: str) -> list[str]:
    """Files with the same name and another ending: a sound's .txt, a sheet's .json, a drawing's .aseprite."""
    file = project.root / path
    return sorted(rel(project, p) for p in file.parent.iterdir() if p.is_file() and p.stem == file.stem and p != file)


def picture_of(project: Project, path: str) -> str:
    """The one picture a background's .json shows, or ''."""
    try:
        layers = parsed(project.root / path).get("layers", [])
        images = {str(layer["image"]) for layer in layers}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ""
    return images.pop() if len(images) == 1 else ""


def plan(project: Project, only: str = "") -> list[Item]:
    """Every file that breaks the format. only: a folder, with or without assets/ in front."""
    wanted, every = assetformat.categories(project.settings), listed(project)
    rigs = {Path(p).stem for p in every if p.startswith("assets/rigs/") and p.endswith(".json")}
    named, scripts, others = named_in(project), codes(project), tools(project)
    items: dict[str, Item] = {}
    for path in every:
        problems = assetformat.check(path, wanted)
        if not problems:
            continue
        using = [f for f, refs in named.items() if names_file(refs, path) and f != path]
        by_code = {c.path: how for c in scripts if (how := code_names(c, path))}
        new = assetformat.suggest(path, wanted, rigs)
        items[path] = Item(path, problems, new, f"code {'names' if 'names it' in by_code.values() else 'may name'} it" if by_code else "",
                           [*using, *by_code, *(c.path for c in others if code_names(c, path) == "names it")])
    for path, item in items.items():                    # a background's .json goes by its picture's name
        if path.startswith("assets/backgrounds/") and path.endswith(".json") and (picture := picture_of(project, path)):
            shown = items.get(picture)
            new = shown.new if shown else picture if not assetformat.check(picture, wanted) else ""
            items[path] = replace(item, new=str(Path(new).with_suffix(".json").as_posix()) if new else "",
                                  note=item.note or (f"stays beside {Path(picture).name}" if shown and shown.note and new else ""))
    items = {p: replace(i, along={b: Path(i.new).with_suffix(Path(b).suffix).as_posix() for b in beside(project, p) if b not in items}) if i.new else i
             for p, i in items.items()}
    items = together(items)
    folder = f"assets/{only.strip('/').removeprefix('assets').strip('/')}".rstrip("/")
    return [i for p, i in sorted(clashes(project, items, set(every)).items()) if p.startswith(f"{folder}/")]


def together(items: dict[str, Item]) -> dict[str, Item]:
    """The frames of an animation: when one cannot move, none does."""
    groups: dict[str, list[str]] = {}
    for path in items:
        if m := sprites.FRAME_RE.match(str(Path(path).with_suffix(""))):
            groups.setdefault(m.group(1).replace("\\", "/"), []).append(path)
    out = dict(items)
    for paths in groups.values():
        if any(items[p].note for p in paths):
            out |= {p: replace(items[p], note=items[p].note or "another frame of it stays") for p in paths}
    return out


def clashes(project: Project, items: dict[str, Item], every: set[str]) -> dict[str, Item]:
    """No two files may get one path, and none may take the place or the sprite name of a file that is there."""
    there = {p.lower() for p in every}
    taken: dict[str, int] = {}
    for i in items.values():
        for new in (i.new, *i.along.values()):
            taken[new.lower()] = taken.get(new.lower(), 0) + 1
    images = {Path(p).stem for p in every if p.endswith(".png") and p not in items}
    out = {}
    for path, item in items.items():
        moves = [item.new, *item.along.values()]
        renamed = Path(item.new).stem != Path(path).stem
        clash = item.new and (any(taken[m.lower()] > 1 or m.lower() in there or (project.root / m).exists() for m in moves)
                              or renamed and item.new.endswith(".png") and Path(item.new).stem in images)
        out[path] = replace(item, new="", along={}, problems=[*item.problems, f"{item.new.removeprefix('assets/')} is taken"]) if clash else item
    return out


def movable(items: Iterable[Item]) -> list[Item]:
    return [i for i in items if i.new and not i.note]


def table(items: list[Item]) -> list[str]:
    """One line per file and one for who names it, in three groups."""
    def lines(some: list[Item], title: str) -> list[str]:
        out = ["", f"{title}: {len(some)}"] if some else []
        for i in some:
            to = f" -> {i.new}" if i.new else ""
            out.append(f"  {i.path}{to}  ({'; '.join([*i.problems, *([i.note] if i.note else [])])})")
            out += [f"      with {', '.join(Path(b).name for b in i.along)}"] if i.along else []
            out += [f"      named in {', '.join(i.named)}"] if i.named else []
        return out
    move, stay = movable(items), [i for i in items if i.note]
    return [f"{len(items)} file(s) break the format", *lines(move, "To move"), *lines(stay, "Stays, code names it"),
            *lines([i for i in items if not i.new and not i.note], "Needs a name from me")]


def tidy(project: Project, only: str = "", write: bool = False) -> Report:
    items = plan(project, only)
    if write:
        return apply(project, movable(items))
    return Report(lines=[*table(items), "", "nothing was written; --write does the moves"])


# ---------- the moves

def closed(project: Project) -> set[Path]:
    """Short folders whose files stay as they are: posted, approved, or without a note to tell."""
    notes = {s.folder: s for s in shorts.all_shorts(project)}
    out = set()
    for folder in {p.parent for p in project.path("shorts").glob("*/*/scene.json")}:
        short = notes.get(folder)
        meta = vault.fields(vault.read(short.note)) if short else {}
        if (not short or short.status == "posted" or posting.started(project, meta) or (folder / GOLDEN_FILE).is_file()
                or any(dance_check.approved(dance_check.read(p)) for p in dance.files(folder))):
            out.add(folder)
    return out


def replaced(ref: tuple[str, str], moves: dict[str, str]) -> str:
    """What a reference says after the moves; itself when nothing it names moves."""
    kind, value = ref
    path, _, frame = value.partition("#")
    if kind == "path" and path in moves:
        return moves[path] + (f"#{frame}" if frame else "")
    for old, new in moves.items():
        if ref not in refs_to(old):
            continue
        before, after = Path(old), Path(new)
        if kind in ("background", "sound"):
            return after.stem
        ends = [sprites.FRAME_RE.sub(r"\1", p.stem) for p in (before, after)]
        if "{i}" in value:
            return f"{after.parent.as_posix()}/{ends[1]}_{{i}}.png" if "/" in value else f"{ends[1]}_{{i}}"
        if kind == "anim":
            return ends[1]
        return f"{after.parent.name}/{after.stem}" if "/" in value else after.stem
    return value


def swap(value: Any, moves: dict[str, str], key: str = "") -> Any:
    if isinstance(value, dict):
        return {k: swap(v, moves, k) for k, v in value.items()}
    if isinstance(value, list):
        return [swap(v, moves, key) for v in value]
    ref = next(refs_in(value, key), None)
    return replaced(ref, moves) if ref else value


def rewritten(path: Path, moves: dict[str, str]) -> str | None:
    """The file's text with the new names, its layout and comments kept; None when nothing changes."""
    text = path.read_text(encoding="utf-8")
    data = parsed(path, text)
    want = swap(data, moves)
    if want == data:
        return None
    for ref in sorted(set(refs_in(data))):
        new = replaced(ref, moves)
        if new == ref[1]:
            continue
        old = re.escape(ref[1])
        if ref[0] == "path":
            text = re.sub(rf'(["\']){old}\1', lambda m, new=new: f"{m[1]}{new}{m[1]}", text)
        else:
            keys = "|".join(k for k, kind in NAMED_BY.items() if kind == ref[0])
            text = re.sub(rf'(["\']?\b(?:{keys})["\']?\s*[:=]\s*)(["\']){old}\2', lambda m, new=new: f"{m[1]}{m[2]}{new}{m[2]}", text)
    if parsed(path, text) != want:
        raise ValueError(f"{path.name}: a name is written in a way that cannot be changed safely")
    return text


def moved_text(known: dict[str, str]) -> str:
    rows = "\n".join(f"{json.dumps(old, ensure_ascii=False)} = {json.dumps(new, ensure_ascii=False)}" for old, new in sorted(known.items()))
    return ("# Written by kpstudio assets-tidy --write: files that posted or approved shorts still name by their old path.\n"
            f"# The studio finds them through this list, so keep it.\n\n[moved]\n{rows}\n")


def state_of(project: Project, folder: Path) -> tuple[set[str], dict[str, str]]:
    """(validate's errors, everything the scene names with a hash of what it leads to) for one short."""
    scene = load_scene(folder / "scene.json")
    found, loaded = {}, make_assets(scene, project)
    for kind, value in refs_in(json.loads((folder / "scene.json").read_text(encoding="utf-8"))):
        if "{i}" in value:
            files = [loaded.resolve(value.replace("{i}", str(i))) for i in range(MOST_FRAMES)]
        elif kind == "background":
            files = [project.root / layer["image"] for layer in loaded.background(value).get("layers", ())]
            files = [loaded.resolve(rel(project, f)) for f in files]
        elif kind == "anim":
            files = [loaded.resolve(r) for r in (loaded.index.frames(value) if loaded.index else [])]
        elif kind == "sound":
            files = [f] if (f := find_sfx(project.root, value)) else []
        else:
            files = [loaded.resolve(value)]
        found[f"{kind} {value}"] = hashlib.sha256(b"".join(f.read_bytes() for f in files if f.is_file())).hexdigest()
    return {str(i) for i in validate_scene(scene, project) if i.level == "error"}, found


def apply(project: Project, items: list[Item]) -> Report:
    """git mv, the new names in open files, moved.toml, validate on every short, one commit."""
    root, report = project.root, Report()
    moves = {old: new for i in items for old, new in ((i.path, i.new), *i.along.items())}
    if not moves:
        return Report(lines=["nothing to move"])
    keep = closed(project)
    folders = sorted({p.parent for p in project.path("shorts").glob("*/*/scene.json")})
    try:
        texts = {p: text for p in data_files(project) if p.parent not in keep and (text := rewritten(p, moves)) is not None}
        still = {ref for f in keep for ref in refs_in(parsed(f / "scene.json"))}
    except (OSError, ValueError) as exc:
        return report.fail(f"error: {exc}; nothing was moved")
    list_file = project.path("assets") / sprites.MOVED_FILE
    known = {old: moves.get(new, new) for old, new in sprites.moved(root).items()}
    known |= {old: new for old, new in moves.items() if names_file(still, old)}
    if known != sprites.moved(root):
        texts[list_file] = moved_text(known)
    tracked = set(gitops.run(root, "-c", "core.quotepath=off", "ls-files", "--", "assets").stdout.splitlines())
    if loose := [old for old in moves if old not in tracked]:
        return report.fail(f"error: not in git yet, commit first: {', '.join(loose[:5])}; nothing was moved")
    open_changes = gitops.run(root, "diff", "--cached", "--name-only").stdout.splitlines()       # staged anywhere: git mv stages too
    open_changes += gitops.run(root, "status", "--porcelain", "--", *(rel(project, p) for p in texts), *{Path(old).parent.as_posix() for old in moves}).stdout.splitlines()
    if open_changes:
        return report.fail("error: commit or undo these changes first, so that this commit holds only the moves; nothing was moved\n" + "\n".join(open_changes[:10]))

    before = {f: state_of(project, f) for f in folders}
    originals = {p: p.read_bytes() if p.is_file() else None for p in texts}
    done: list[tuple[str, str]] = []

    def undo() -> None:
        for old, new in reversed(done):
            (root / old).parent.mkdir(parents=True, exist_ok=True)
            gitops.run(root, "mv", "--", new, old)
        for path, data in originals.items():
            path.unlink(missing_ok=True) if data is None else path.write_bytes(data)

    try:
        for old, new in moves.items():
            (root / new).parent.mkdir(parents=True, exist_ok=True)
            result = gitops.run(root, "mv", "--", old, new)
            if result.returncode:
                raise ValueError(f"git mv {old}: {result.stderr.strip()[-200:]}")
            done.append((old, new))
        here = {moves.get(rel(project, p), rel(project, p)): text for p, text in texts.items()}     # a background's .json moved itself
        for name, text in here.items():
            path = root / name
            newline = "\r\n" if path.is_file() and b"\r\n" in path.read_bytes() else "\n"
            path.write_text(text, encoding="utf-8", newline=newline)
        fresh = Project(root, tomllib.loads((root / CONFIG_NAME).read_text(encoding="utf-8")))
        wrong = []
        for folder in folders:
            errors, shows = state_of(fresh, folder)
            wrong += [f"{folder.name}: {e}" for e in sorted(errors - before[folder][0])]
            if folder in keep:
                wrong += [f"{folder.name}: {k} leads to another file" for k, v in before[folder][1].items() if shows.get(k) != v]
        if wrong:
            raise ValueError("a short changed:\n" + "\n".join(wrong[:20]))
    except Exception as exc:
        undo()
        if not isinstance(exc, (ValueError, OSError, KeyError)):
            raise
        return report.fail(f"error: {exc}\nthe moves were taken back")
    report.add(f"{len(moves)} file(s) moved, {len(here)} file(s) changed, {len(known)} old name(s) in {sprites.MOVED_FILE}")
    report.add(f"{len(folders)} short(s) validated, none has a new error; {len(keep)} posted or approved scene.json left as they were")
    if project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_moves(root, moves, list(here), "chore: rename assets to the studio's format"))
    return report
