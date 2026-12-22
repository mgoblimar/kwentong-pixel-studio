"""The art runs as a gallery: one entry per image, filters, review marks, and settings to reuse.

Marks (keep, reject, fix) live in review.json inside each run folder, next to the images they
are about: {"seed123": "keep"}. A mark only labels an image; no image is changed or deleted.
What prompt.txt does not say is shown as "unknown", never guessed.
"""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image

from kpstudio import art

REVIEW_FILE = "review.json"
MARKS = ("keep", "fix", "reject")
KINDS = {"True": "scene", "False": "prop"}
UNKNOWN = "unknown"
NATIVE = re.compile(r"_(\d+)px\.png$")
_writing = threading.Lock()


@dataclass(frozen=True)
class Item:
    run: str
    stem: str                       # "seed123"
    raw: str                        # file names inside the run folder
    raw_size: tuple[int, int]
    cleaned: str                    # the sprite at its own size; "" when there is none yet
    cleaned_size: tuple[int, int]
    preview: str                    # the upscaled copy, for opening outside the page
    mark: str

    @property
    def id(self) -> str:
        return f"{self.run}/{self.stem}"

    @property
    def seed(self) -> str:
        return self.stem.removeprefix("seed")


@dataclass(frozen=True)
class Run:
    name: str
    label: str
    day: str                        # "2026-12-22", or "unknown" for a folder without a date
    model: str
    kind: str                       # scene, prop or unknown
    short: str                      # slug, or ""
    prompt: str
    strength: str
    width: str
    items: list[Item]


@lru_cache(maxsize=4096)
def _size(path: Path, mtime: float) -> tuple[int, int]:
    with Image.open(path) as im:    # reads the header only
        return im.size


def size(path: Path) -> tuple[int, int]:
    """(0, 0) for a file that is not a readable image, so one bad file does not hide the rest."""
    try:
        return _size(path, path.stat().st_mtime)
    except (OSError, ValueError, SyntaxError):
        return 0, 0


def read_marks(folder: Path) -> dict[str, str]:
    try:
        saved = json.loads((folder / REVIEW_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in saved.items() if v in MARKS} if isinstance(saved, dict) else {}


def _items(folder: Path) -> list[Item]:
    marks, names = read_marks(folder), sorted(p.name for p in folder.glob("*.png"))
    found = []
    for raw in (n for n in names if n.endswith("_raw.png")):
        stem = raw.removesuffix("_raw.png")
        own = [n for n in names if n.startswith(stem + "_")]
        cleaned = max((n for n in own if NATIVE.search(n)), key=lambda n: (folder / n).stat().st_mtime, default="")
        preview = next((n for n in own if n.startswith(cleaned.removesuffix(".png") + "_x")), "") if cleaned else ""
        found.append(Item(folder.name, stem, raw, size(folder / raw), cleaned, size(folder / cleaned) if cleaned else (0, 0),
                          preview, marks.get(stem, "")))
    return found


def runs(project, slugs: list[str]) -> list[Run]:
    """Every run with images, newest first. slugs: the known shorts, to link a run by its folder name."""
    root = art.out_dir(project)
    found = []
    for name in sorted(art.run_sizes(project), reverse=True):
        info = art.run_info(root / name)
        dated = re.match(r"(\d{4})(\d\d)(\d\d)-\d{6}-(.+)", name)
        found.append(Run(name=name, label=(dated.group(4) if dated else name).replace("-", " "),
                         day="-".join(dated.groups()[:3]) if dated else UNKNOWN, model=info.get("model") or UNKNOWN,
                         kind=KINDS.get(info.get("scene", ""), UNKNOWN), short=art.run_short(name, slugs),
                         prompt=info.get("prompt") or UNKNOWN, strength=info.get("strength") or UNKNOWN,
                         width=info.get("grid") or UNKNOWN, items=_items(root / name)))
    return found


def matches(run: Run, style: str = "", kind: str = "", short: str = "", day: str = "", q: str = "") -> bool:
    """short='none' means runs that are not linked to a short."""
    text = f"{run.prompt} {run.label}".lower()
    return ((not style or run.model == style) and (not kind or run.kind == kind) and (not day or run.day == day)
            and (not short or run.short == ("" if short == "none" else short)) and all(w in text for w in q.lower().split()))


def shown(item: Item, review: str) -> bool:
    """review: a mark, 'none' for not reviewed yet, 'all', or '' for everything not rejected."""
    if review in MARKS:
        return item.mark == review
    return {"none": not item.mark, "all": True}.get(review, item.mark != "reject")


def set_mark(project, run: str, stem: str, mark: str):
    """Save one image's mark ('' removes it). Written to a temp file first, so review.json is never half there."""
    from kpstudio.make import Report
    if mark and mark not in MARKS:
        raise art.ArtError(f"mark must be one of {', '.join(MARKS)}")
    if art.run_file(project, run, f"{stem}_raw.png") is None:
        raise art.ArtError(f"no image '{stem}' in '{run}'")
    path = art.out_dir(project) / run / REVIEW_FILE
    with _writing:
        try:
            saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError) as exc:
            raise art.ArtError(f"{run}/{REVIEW_FILE} cannot be read, so nothing was changed: {exc}") from exc
        if not isinstance(saved, dict):
            raise art.ArtError(f"{run}/{REVIEW_FILE} has an unexpected shape, so nothing was changed")
        saved.pop(stem, None)
        if mark:
            saved[stem] = mark
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(saved, indent=1) + "\n", encoding="utf-8")
        os.replace(temp, path)
    return Report(lines=[f"{run}/{stem}: {mark or 'no mark'}"])


def copy_name(run: str, short: str) -> str:
    """A file name to suggest: the run's folder name without its date and short, "06-bayad-po-lola" -> "lola"."""
    label = run.split("-", 2)[-1]
    return re.sub(r"[^A-Za-z0-9]+", "_", label.removeprefix(short).strip("-") if short else label).strip("_")[:40] or "draft"


def copy_draft(project, image: str, short: str, name: str = ""):
    """Copy a cleaned draft ("<run>/<image>") into the short's art/ as <name>.png. Never overwrites; the draft stays."""
    from kpstudio import shorts
    from kpstudio.make import Report, rel
    run, _, stem = image.strip().replace("\\", "/").rpartition("/")
    if art.run_file(project, run, f"{stem}_raw.png") is None:
        raise art.ArtError(f"no image '{image}'; give <run folder>/<seedN>")
    folder = art.out_dir(project) / run
    item = next(i for i in _items(folder) if i.stem == stem)
    if not item.cleaned:
        raise art.ArtError(f"{item.id} has no cleaned version yet; run: kpstudio pixelize \"{rel(project, folder / item.raw)}\"")
    target = shorts.resolve(project, short)
    name = name.strip().removesuffix(".png") or copy_name(run, target.slug)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}", name):
        raise art.ArtError("name: letters, numbers, _ and - only, 60 at most")
    out = target.folder / "art" / f"{name}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    data = (folder / item.cleaned).read_bytes()
    try:
        with out.open("xb") as f:
            f.write(data)
    except FileExistsError:
        raise art.ArtError(f"{rel(project, out)} already exists; choose another name") from None
    width, height = item.cleaned_size
    return Report(lines=[f"copied to {rel(project, out)} ({width}x{height})", f'in scene.json: "sprite": "./art/{name}.png"'])


def reuse(run: Run, seed: str) -> dict:
    """Form values that repeat an image. The model's own template is taken off the saved prompt,
    because the form adds it again; a prompt without it is sent as is."""
    values = {"prompt": "" if run.prompt == UNKNOWN else run.prompt, "model": run.model if run.model in art.MODELS else "",
              "seed": seed if seed.isdigit() else "", "count": 1, "grid": run.width if run.width.isdigit() else "",
              "strength": run.strength if run.strength.isdigit() else "", "scene": run.kind == "scene", "raw_prompt": False}
    kinds = [run.kind.replace("prop", "sprite")] if run.kind != UNKNOWN else ["sprite", "scene"]
    for kind in kinds if values["model"] else []:
        before, after = art.MODELS[values["model"]][kind].split("{p}")
        if run.prompt.startswith(before) and run.prompt.endswith(after):
            return {**values, "prompt": run.prompt[len(before):len(run.prompt) - len(after)], "scene": kind == "scene"}
    return {**values, "raw_prompt": bool(values["prompt"])}
