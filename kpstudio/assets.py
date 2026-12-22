"""Browse assets/: what is there, its size, and which shorts use it. Read only.

Use is worked out from the text of each short's scene.json, the backgrounds it names and
effects.py, which is parsed but never run. A file is "named" when a short spells out its path,
name or animation group, and "maybe" when only a pattern such as f"tikbalang_run_{i}" fits.
Neither means nobody looked it up in another way, so the page says "no use found", not "unused".
"""

from __future__ import annotations

import ast
import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from kpstudio.gallery import size
from kpstudio.sprites import FRAME_RE

GROUPS = ("characters", "backgrounds", "props", "palettes", "brand", "audio", "other", "reference")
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


def _files(root: Path) -> list[Path]:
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
    return tuple("#%02x%02x%02x" % tuple(min(255, int(v)) for v in rgb) for rgb in re.findall(r"^\s*(\d+)\s+(\d+)\s+(\d+)", text, re.M))


# ---------- who uses it ----------

def _strings(value) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        value = list(value.values())
    return set().union(*map(_strings, value)) if isinstance(value, list) else set()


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


def _code(path: Path) -> set[str]:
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
    found = _strings(_json(folder / "scene.json")) | _code(folder / "effects.py")
    for name in [s for s in found if re.fullmatch(r"[\w-]+", s)]:
        found |= _strings(_json(backgrounds / f"{name}.json"))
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
    sources.append(("kpstudio.toml", _strings(project.settings)))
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


def listing(project) -> list[Asset]:
    root, uses = project.path("assets"), _uses(project)
    if not root.is_dir():
        return []
    paths = _files(root)
    group_of = lambda p: (p.relative_to(root).parts[0] if len(p.relative_to(root).parts) > 1 else "other")
    group_of_known = lambda p: g if (g := group_of(p)) in GROUPS else "other"
    working = {p.stem for p in paths if group_of(p) != "reference"}      # the sprite index gives these names to the working copy
    found = []
    for path in paths:
        rel, group, suffix = path.relative_to(project.root).as_posix(), group_of_known(path), path.suffix.lower()
        names = _aliases(rel, path)
        if group == "reference" and path.stem in working:
            names = {rel}
        named = tuple(who for who, exact, _ in uses if names & exact)
        maybe = tuple(who for who, _, patterns in uses if who not in named and any(p.fullmatch(n) for p in patterns for n in names))
        stat, kind = path.stat(), "image" if suffix in IMAGES else "sound" if suffix in SOUNDS else "palette"
        folder = path.parent.relative_to(root).as_posix()
        found.append(Asset(rel, group, "" if folder in (".", group) else folder.removeprefix(group + "/"), path.name, kind,
                           size(path) if kind == "image" else (0, 0), stat.st_size, int(stat.st_mtime),
                           palette(path) if kind == "palette" else (), named, maybe))
    return sorted(found, key=lambda a: (GROUPS.index(a.group), a.folder, a.name))


def matches(asset: Asset, q: str = "", group: str = "", used: str = "") -> bool:
    """group='' leaves out reference material; used is a short, 'none' (no use found) or ''."""
    return ((asset.group == group if group else asset.group != "reference")
            and all(w in asset.path.lower() for w in q.lower().split())
            and (not used or (not asset.named and not asset.maybe if used == "none" else used in asset.named + asset.maybe)))
