"""Sprite index: every PNG under the configured asset roots, by short name.

Built automatically and rebuilt when any image is newer than the index, so nobody
maintains it by hand. Names are the file stem (or the sheet frame name); a name used
twice gets its parent folder as a prefix. Names ending in _N form an animation group
(tikbalang_hang_0, tikbalang_hang_1 -> anim "tikbalang_hang").
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

INDEX_FILE = "sprite-index.json"
VERSION = 3
FRAME_RE = re.compile(r"^(.*)_(\d+)$")


@dataclass(frozen=True)
class SpriteIndex:
    sprites: dict          # name -> {"ref", "w", "h", "bbox"}
    anims: dict            # group -> [frame names in order]

    def ref(self, name: str) -> str | None:
        entry = self.sprites.get(name)
        return entry["ref"] if entry else None

    def suggest(self, name: str, n: int = 3) -> list[str]:
        return difflib.get_close_matches(name, list(self.sprites) + list(self.anims), n=n, cutoff=0.5)

    def search(self, query: str = "", limit: int = 40) -> list[str]:
        """Compact lines: name WxH (anim groups as 'name [N frames]')."""
        words = query.lower().split()
        hit = lambda s: all(w in s.lower() for w in words)
        lines = [f"{g} [{len(f)} frames]" for g, f in sorted(self.anims.items()) if hit(g)]
        lines += [f"{n} {e['w']}x{e['h']}" for n, e in sorted(self.sprites.items()) if hit(n + " " + e["ref"])]
        return lines[:limit] + ([f"... {len(lines) - limit} more; narrow the query"] if len(lines) > limit else [])


def roots(project_root: Path, settings: dict) -> list[Path]:
    names = settings.get("sprites", {}).get("roots", ["assets"])
    return [project_root / r for r in names]


def excluded(settings: dict) -> tuple[str, ...]:
    return tuple(settings.get("sprites", {}).get("exclude", ["assets/backgrounds", "assets/audio"]))


def scan_pngs(project_root: Path, settings: dict) -> list[Path]:
    skip = excluded(settings)
    found = []
    for root in roots(project_root, settings):
        for folder, _, files in os.walk(root):
            rel = Path(folder).relative_to(project_root).as_posix()
            if any(rel == s or rel.startswith(s + "/") for s in skip) or any(part.startswith(".") for part in Path(rel).parts):
                continue
            found += [Path(folder) / f for f in files if f.lower().endswith(".png")]
    return sorted(found)


def stamp(paths: list[Path]) -> list:
    """Newest mtime and file count: catches added, changed and deleted images."""
    times = [p.stat().st_mtime for p in paths]
    times += [p.with_suffix(".json").stat().st_mtime for p in paths if p.with_suffix(".json").is_file()]
    return [max(times, default=0.0), len(paths)]


def _entries(project_root: Path, png: Path) -> list[tuple[str, dict]]:
    rel = png.relative_to(project_root).as_posix()
    sheet = png.with_suffix(".json")
    im = Image.open(png).convert("RGBA")
    if sheet.is_file():
        data = json.loads(sheet.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("frames"), list):
            out = []
            for f in data["frames"]:
                crop = im.crop((f["x"], f["y"], f["x"] + f["w"], f["y"] + f["h"]))
                out.append((f["frame"], {"ref": f"{rel}#{f['frame']}", "w": f["w"], "h": f["h"],
                                         "bbox": list(crop.getbbox() or (0, 0, 0, 0)), "_px": _digest(crop)}))
            return out
    return [(png.stem, {"ref": rel, "w": im.width, "h": im.height, "bbox": list(im.getbbox() or (0, 0, 0, 0)),
                        "_px": _digest(im)})]


def _digest(im: Image.Image) -> str:
    return hashlib.sha1(f"{im.size}".encode() + im.tobytes()).hexdigest()


def _rank(entry: dict) -> tuple:
    """Prefer working assets over reference copies, then shorter paths."""
    path = entry["ref"].split("#")[0]
    return ("/reference/" in f"/{path}", path.count("/"), path)


def _dedupe(raw: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """Pixel-identical images are listed once, under the best-ranked copy."""
    best: dict[str, tuple[str, dict]] = {}
    for name, entry in sorted(raw, key=lambda e: _rank(e[1])):
        best.setdefault(entry["_px"], (name, entry))
    return [(n, {k: v for k, v in e.items() if k != "_px"}) for n, e in best.values()]


def _unique(raw: list[tuple[str, dict]]) -> dict:
    """Stem names. On a clash the best-ranked image keeps the plain name; the others get
    their parent folder as a prefix, or their full path if that clashes too."""
    out = {}
    for name, entry in sorted(raw, key=lambda e: _rank(e[1])):
        if name in out:
            parts = entry["ref"].split("#")[0].rsplit("/", 2)
            name = f"{parts[-2]}/{name}" if len(parts) > 1 else name
            if name in out:
                name = entry["ref"].rsplit(".", 1)[0]
        out[name] = entry
    return out


def _groups(names) -> dict:
    groups: dict[str, list[tuple[int, str]]] = {}
    for name in names:
        m = FRAME_RE.match(name)
        if m:
            groups.setdefault(m.group(1), []).append((int(m.group(2)), name))
    return {g: [n for _, n in sorted(v)] for g, v in groups.items() if len(v) > 1}


def build(project_root: Path, settings: dict) -> SpriteIndex:
    pngs = scan_pngs(project_root, settings)
    raw = _dedupe([e for png in pngs for e in _entries(project_root, png)])
    sprites = _unique(raw)
    index = SpriteIndex(sprites=sprites, anims=_groups(sprites))
    path = project_root / "assets" / INDEX_FILE
    path.write_text(json.dumps({"version": VERSION, "stamp": stamp(pngs), "sprites": sprites,
                                "anims": index.anims}, separators=(",", ":")), encoding="utf-8")
    return index


def load(project_root: Path, settings: dict) -> SpriteIndex:
    """The index, rebuilt first if an image changed since it was written."""
    path = project_root / "assets" / INDEX_FILE
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") == VERSION and data.get("stamp") == stamp(scan_pngs(project_root, settings)):
            return SpriteIndex(sprites=data["sprites"], anims=data["anims"])
    return build(project_root, settings)
