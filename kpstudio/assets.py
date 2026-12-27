"""What is in assets/: its size, which shorts use it, its tags and source, and whether its name fits the format.

Use is worked out from the text of each short's scene.json, the backgrounds it names and
effects.py, which is parsed but never run. A file is "named" when a short spells out its path,
name or animation group, and "maybe" when only a pattern such as f"tikbalang_run_{i}" fits.
Neither means nobody looked it up in another way, so the page says "no use found", not "unused".

assets/catalog.toml is optional: [[asset]] tables with path, tags, source and credit. For an animation the entry of
its first frame speaks for all of them. set_entry() changes one entry and with_generated() adds one, with the prompt an image
was made from; both leave the rest as typed.
"""

from __future__ import annotations

import ast
import json
import os
import re
import tomllib
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

from kpstudio import assetformat, gitops, sprites
from kpstudio.gallery import size
from kpstudio.make import Report
from kpstudio.sprites import FRAME_RE

GROUPS = ("characters", "backgrounds", "props", "effects", "palettes", "brand", "audio", "other", "reference")
CATALOG = "catalog.toml"
SOURCES = ("drawn", "generated", "cs125", "other")
IMAGES, SOUNDS, PALETTES = (".png", ".gif"), (".wav",), (".hex", ".gpl")
TYPES = {".png": "image/png", ".gif": "image/gif", ".wav": "audio/wav"}


@dataclass(frozen=True)
class Asset:
    path: str                       # from the project root: "assets/props/car_bus.png"
    group: str
    folder: str                     # below the group: "tikbalang", or ""
    name: str
    kind: str                       # image, sound or palette
    size: tuple[int, int]
    bytes: int
    mtime: int
    colors: tuple[str, ...]         # palettes only
    named: tuple[str, ...]          # shorts (or kpstudio.toml) that name it
    maybe: tuple[str, ...]          # shorts with a pattern that fits it
    tags: tuple[str, ...] = ()
    source: str = ""                # one of SOURCES, else raw, generated or reference from its folder, else ""
    credit: str = ""
    added: date | None = None       # its first commit, or the file's own date before that
    problems: tuple[str, ...] = ()  # why it does not fit the format
    character: str = ""             # characters only: who it shows, by its name, else its folder

    @property
    def use(self) -> tuple[str, ...]:
        return self.named + self.maybe


def files_in(root: Path) -> list[Path]:
    found = []
    for folder, below, files in os.walk(root):
        below[:] = [b for b in below if not b.startswith(".")]
        found += [Path(folder) / f for f in files if not f.startswith(".") and Path(f).suffix.lower() in IMAGES + SOUNDS + PALETTES]
    return sorted(found)


def file(project, rel: str) -> Path | None:
    """An image or sound inside assets/, or None. Anything that resolves outside the folder is refused."""
    root = project.path("assets").resolve()
    if ":" in rel or "\\" in rel or "\0" in rel or any(part.startswith(".") for part in rel.split("/")):
        return None
    path = (root / rel).resolve()
    return path if path.is_relative_to(root) and path.suffix.lower() in TYPES and path.is_file() else None


def palette(path: Path) -> tuple[str, ...]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() == ".hex":
        return tuple(f"#{c}" for c in re.findall(r"^#?([0-9a-fA-F]{6})\s*$", text, re.M))
    return tuple("#" + "".join(f"{min(255, int(v)):02x}" for v in rgb) for rgb in re.findall(r"^\s*(\d+)\s+(\d+)\s+(\d+)", text, re.M))


def strings_in(value) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        value = list(value.values())
    return set().union(*map(strings_in, value)) if isinstance(value, list) else set()


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _text(node, names: dict[str, str]) -> str | None:
    """The string an expression makes, with {} for each part only known when it runs; None if it is not text."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.JoinedStr):
        return "".join("{}" if (part := _text(getattr(v, "value", v) if isinstance(v, ast.FormattedValue) else v, names)) is None else part
                       for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _text(node.left, names), _text(node.right, names)
        return None if left is None and right is None else (left or "{}") + (right or "{}")
    return None


def code_strings(path: Path) -> set[str]:
    """Every string a Python file spells out, with its module constants filled in: TIK = "a/b_" makes f"{TIK}{pose}.png" "a/b_{}.png"."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return set()
    names: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and (text := _text(node.value, names)) is not None:
            names[node.targets[0].id] = text
    pieces = {id(part) for n in ast.walk(tree) if isinstance(n, (ast.JoinedStr, ast.BinOp)) and _text(n, names) is not None
              for part in ast.iter_child_nodes(n)}
    return {text for n in ast.walk(tree) if id(n) not in pieces and not isinstance(n, ast.Name) and (text := _text(n, names)) is not None}


@lru_cache(maxsize=256)
def _mentions(folder: Path, backgrounds: Path, stamp: tuple) -> frozenset[str]:
    found = strings_in(_json(folder / "scene.json")) | code_strings(folder / "effects.py")
    for name in [s for s in found if re.fullmatch(r"[\w-]+", s)]:
        found |= strings_in(_json(backgrounds.parent.parent / sprites.now_at(backgrounds.parent.parent, f"assets/backgrounds/{name}.json")))
    return frozenset(s for s in found if len(s) < 200 and "\n" not in s)


def _uses(project) -> list[tuple[str, set[str], list[re.Pattern]]]:
    """(short, exact strings, patterns) for each short folder, then kpstudio.toml."""
    backgrounds = project.path("assets") / "backgrounds"
    mtime = lambda p: p.stat().st_mtime if p.exists() else 0
    newest = max((mtime(p) for p in backgrounds.glob("*.json")), default=0)
    sources = []
    for folder in sorted(p for p in project.path("shorts").glob("*/*") if p.is_dir()):
        stamp = (mtime(folder / "scene.json"), mtime(folder / "effects.py"), newest)
        sources.append((f"{folder.parent.name}/{folder.name}", _mentions(folder, backgrounds, stamp)))
    sources.append(("kpstudio.toml", strings_in(project.settings)))
    return [(name, {s for s in found if "{" not in s}, [p for s in found if "{" in s and (p := _pattern(s))]) for name, found in sources]


def _pattern(text: str) -> re.Pattern | None:
    """None when the name part starts with a value: f"assets/props/{name}.png" fits everything there."""
    if len(text.rsplit("/", 1)[-1].split("{")[0]) < 3:
        return None
    return re.compile(".*".join(re.escape(part) for part in re.split(r"\{[^}]*\}", text)))


def _aliases(rel: str, path: Path) -> set[str]:
    """The names a scene can use for a file: path, stem, folder/stem, sheet frames, and their animation groups."""
    sheet = _json(path.with_suffix(".json")) if path.suffix == ".png" and path.with_suffix(".json").is_file() else None
    frames = sheet.get("frames") if isinstance(sheet, dict) else None
    names = {path.stem, f"{path.parent.name}/{path.stem}"}
    names |= {str(f["frame"]) for f in frames if isinstance(f, dict) and "frame" in f} if isinstance(frames, list) else set()
    return names | {m.group(1) for n in names if (m := FRAME_RE.match(n))} | {rel}


# ---------- the catalog

@dataclass(frozen=True)
class Entry:
    tags: tuple[str, ...] = ()
    source: str = ""
    credit: str = ""


class CatalogError(ValueError):
    """catalog.toml cannot be read, or not be changed without touching something else in it."""


def _parse(text: str) -> list[dict]:
    try:
        rows = tomllib.loads(text).get("asset", [])
    except tomllib.TOMLDecodeError as exc:
        raise CatalogError(f"{CATALOG}: {exc}") from exc
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("path"), str) for r in rows):
        raise CatalogError(f"{CATALOG}: every [[asset]] needs a path")
    return rows


def catalog(project) -> dict[str, Entry]:
    path = project.path("assets") / CATALOG
    if not path.is_file():
        return {}
    out = {}
    for row in _parse(path.read_text(encoding="utf-8")):
        tags = row.get("tags", [])
        out[row["path"]] = Entry(tuple(map(str, tags)) if isinstance(tags, list) else (), str(row.get("source", "")), str(row.get("credit", "")))
    return out


def frames_of(project, rel: str) -> list[str]:
    """The paths of an animation's frames in order, or just the file."""
    path = project.root / rel
    if not (m := FRAME_RE.match(path.stem)):
        return [rel]
    found = [(int(n.group(2)), p) for p in path.parent.glob(f"*{path.suffix}") if (n := FRAME_RE.match(p.stem)) and n.group(1) == m.group(1)]
    return [p.relative_to(project.root).as_posix() for _, p in sorted(found)]


def _changed(text: str, frames: list[str], entry: Entry) -> str:
    """The catalog's text with one entry for these frames, or none when the entry is empty."""
    blocks = re.split(r"(?m)^(?=[ \t]*\[)", text)
    lines = [f"path = {json.dumps(frames[0], ensure_ascii=False)}", f"tags = {json.dumps(list(entry.tags), ensure_ascii=False)}",
             *(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in (("source", entry.source), ("credit", entry.credit)) if v)]
    fresh = "[[asset]]\n" + "\n".join(lines) + "\n"
    out, placed = [], entry == Entry()
    for block in blocks:
        rows = _parse(block) if block.lstrip().startswith("[[asset]]") else []
        if not rows or rows[0]["path"] not in frames:
            out.append(block)
            continue
        rest = re.sub(r"(?m)^[ \t]*(\[\[asset\]\]|(path|tags|source|credit)[ \t]*=).*\n?", "", block)
        head = fresh if not placed else f"[[asset]]\npath = {json.dumps(rows[0]['path'], ensure_ascii=False)}\n" if tomllib.loads(rest) else ""
        out.append(head + rest.lstrip("\n") if rest.strip() else "" if placed else fresh + "\n")
        placed = True
    joined = "".join(out).rstrip("\n")
    return (joined + "\n\n" if joined else "") + (fresh if not placed else "") if not placed else joined + "\n" if joined else ""


def set_entry(project, rel: str, tags: str, source: str, credit: str) -> Report:
    """Tags (a, b), source and credit of one file or animation. Writes and commits only the catalog."""
    report, below = Report(), rel.removeprefix("assets/")
    path = project.path("assets") / below
    if not rel.startswith("assets/") or ".." in below.split("/") or "\\" in rel or ":" in rel or not path.is_file() or path.suffix.lower() not in IMAGES + SOUNDS + PALETTES:
        return report.fail(f"error: no asset {rel}")
    source, credit = source.strip(), " ".join(credit.split())
    if source and source not in SOURCES:
        return report.fail(f"error: source must be one of {', '.join(SOURCES)}")
    given = tuple(dict.fromkeys(t for t in (" ".join(w.split()).lower() for w in tags.split(",")) if t))
    frames, entry, file = frames_of(project, rel), Entry(given, source, credit), project.path("assets") / CATALOG
    text = file.read_text(encoding="utf-8") if file.is_file() else ""
    try:
        rows = _parse(text)
        new = _changed(text, frames, entry)
        others = [r for r in rows if r["path"] not in frames]
        if [r for r in _parse(new) if r["path"] not in frames] != others or {k: v for k, v in tomllib.loads(new).items() if k != "asset"} != {k: v for k, v in tomllib.loads(text).items() if k != "asset"}:
            raise CatalogError(f"{CATALOG} is written in a way this form cannot change; edit it by hand")
    except (CatalogError, tomllib.TOMLDecodeError) as exc:
        return report.fail(f"error: {exc}")
    if new == text:
        return Report(lines=[f"{frames[0]}: unchanged"])
    file.write_text(new, encoding="utf-8", newline="\n")
    report.add(f"{frames[0]}: {', '.join(given) or 'no tags'}" + (f"; {source}" if source else "") + (f"; {credit}" if credit else ""))
    if project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [file], f"chore: tags of {Path(frames[0]).stem}"))
    return report


def with_generated(project, rel: str, prompt: str) -> str:
    """The catalog's text with a new entry at the end for an image a model made. Nothing is written here."""
    file = project.path("assets") / CATALOG
    text = file.read_text(encoding="utf-8") if file.is_file() else ""
    if any(r["path"] == rel for r in _parse(text)):
        raise CatalogError(f"{CATALOG} already has an entry for {rel}")
    lines = [f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in (("path", rel), ("source", "generated"), ("prompt", prompt))]
    new = (text.rstrip("\n") + "\n\n" if text.strip() else text) + "[[asset]]\n" + "\n".join(lines) + "\n"
    _parse(new)
    return new


@lru_cache(maxsize=4)
def _added(root: Path, head: str) -> dict[str, date]:
    """Path -> the day its first commit was made, a rename included."""
    log = gitops.run(root, "-c", "core.quotepath=off", "log", "--reverse", "--diff-filter=AR", "--find-renames", "--name-status", "--format=@%ct", "--", "assets").stdout
    out: dict[str, date] = {}
    day = date.today()
    for line in log.splitlines():
        if line.startswith("@"):
            day = date.fromtimestamp(int(line[1:]))
        elif line:
            kind, *names = line.split("\t")
            out[names[-1]] = out.get(names[0], day) if kind[0] == "R" else day
    return out


def listing(project, tagged: bool = True) -> list[Asset]:
    root, uses = project.path("assets"), _uses(project)
    if not root.is_dir():
        return []
    paths = files_in(root)
    group_of = lambda p: (p.relative_to(root).parts[0] if len(p.relative_to(root).parts) > 1 else "other")
    group_of_known = lambda p: g if (g := group_of(p)) in GROUPS else "other"
    working = {p.stem for p in paths if group_of(p) != "reference"}      # the sprite index gives these names to the working copy
    known, wanted = catalog(project) if tagged else {}, assetformat.categories(project.settings)
    added = _added(project.root, gitops.run(project.root, "rev-parse", "HEAD").stdout.strip())
    rigs = {p.stem for p in (root / "rigs").glob("*.json")}
    before: dict[str, list[str]] = {}
    for old, new in sprites.moved(project.root).items():
        before.setdefault(new, []).append(old)
    found = []
    for path in paths:
        rel, group, suffix = path.relative_to(project.root).as_posix(), group_of_known(path), path.suffix.lower()
        names = _aliases(rel, path).union(*({old, Path(old).stem} for old in before.get(rel, ())))
        if group == "reference" and path.stem in working:
            names = {rel}
        named = tuple(who for who, exact, _ in uses if names & exact)
        maybe = tuple(who for who, _, patterns in uses if who not in named and any(p.fullmatch(n) for p in patterns for n in names))
        entry = known.get(rel, Entry())
        stat, kind = path.stat(), "image" if suffix in IMAGES else "sound" if suffix in SOUNDS else "palette"
        folder = path.parent.relative_to(root).as_posix()
        found.append(Asset(rel, group, "" if folder in (".", group) else folder.removeprefix(group + "/"), path.name, kind,
                           size(path) if kind == "image" else (0, 0), stat.st_size, int(stat.st_mtime),
                           palette(path) if kind == "palette" else (), named, maybe,
                           entry.tags, entry.source or next((f for f in assetformat.UNTOUCHED if f in path.relative_to(root).parts[:-1]), ""), entry.credit,
                           added.get(rel) or date.fromtimestamp(stat.st_mtime), tuple(assetformat.check(rel, wanted)),
                           (assetformat.who(path.parent.name, path.stem, rigs) or path.parent.name) if group == "characters" else ""))
    return sorted(found, key=lambda a: (GROUPS.index(a.group), a.folder, a.name))
