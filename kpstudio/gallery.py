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

from kpstudio import art, assetformat, sprites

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
    made: str = ""                  # character, prop, background or effect, from the Make form; "" in older runs
    parts: tuple[str, ...] = ()     # subject, details, setting; () when the prompt was not written in those boxes
    refs: tuple[str, ...] = ()
    lock_scene: str = ""            # "True" or "False"; "" in older runs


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


def read_run(folder: Path, slugs: list[str]) -> Run:
    name, info = folder.name, art.run_info(folder)
    dated = re.match(r"(\d{4})(\d\d)(\d\d)-\d{6}-(.+)", name)
    return Run(name=name, label=(dated.group(4) if dated else name).replace("-", " "),
               day="-".join(dated.groups()[:3]) if dated else UNKNOWN, model=info.get("model") or UNKNOWN,
               kind=KINDS.get(info.get("scene", ""), UNKNOWN), short=art.run_short(name, slugs),
               prompt=info.get("prompt") or UNKNOWN, strength=info.get("strength") or UNKNOWN,
               width=info.get("grid") or UNKNOWN, items=_items(folder), made=info.get("kind", ""),
               parts=tuple(info.get(p, "") for p in art.PARTS) if info.get("subject") else (),
               refs=tuple(r for r in info.get("refs", "").split(", ") if r), lock_scene=info.get("lock_scene", ""))


def runs(project, slugs: list[str]) -> list[Run]:
    """Every run with images, newest first. slugs: the known shorts, to link a run by its folder name."""
    root = art.out_dir(project)
    return [read_run(root / name, slugs) for name in sorted(art.run_sizes(project), reverse=True)]


def find(project, image: str) -> tuple[Run, Item]:
    """The run and the image of "<run folder>/<seedN>"."""
    name, _, stem = image.strip().replace("\\", "/").rpartition("/")
    if art.run_file(project, name, f"{stem}_raw.png") is None:
        raise art.ArtError(f"no image '{image}'; give <run folder>/<seedN>")
    run = read_run(art.out_dir(project) / name, [])
    return run, next(i for i in run.items if i.stem == stem)


GROUPS = {"character": "Characters and creatures", "prop": "Props", "background": "Backgrounds", "effect": "Effects",
          "sprite": "Cut out, kind not recorded", UNKNOWN: "Type unknown"}


def grouped(listed: list, by: str, titles: dict[str, str]) -> list[tuple[str, list]]:
    """(heading, runs) by short or by kind; one group without a heading otherwise. titles: slug -> title of a short."""
    if by not in ("short", "kind"):
        return [("", listed)] if listed else []
    found: dict[str, list] = {}
    for entry in listed:
        run = entry[0]
        key = run.short if by == "short" else run.made or {"scene": "background", "prop": "sprite"}.get(run.kind, UNKNOWN)
        found.setdefault(key, []).append(entry)
    if by == "kind":
        return [(title, found[key]) for key, title in GROUPS.items() if key in found]
    return [(titles.get(key, key), found[key]) for key in sorted(found, key=lambda k: not k) if key] + ([("Not linked to a short", found[""])] if "" in found else [])


def samples(listed: list[Run]) -> dict[str, tuple[Run, Item]]:
    """Model -> its newest kept draft that has a cleaned version."""
    found: dict[str, tuple[Run, Item]] = {}
    for run in listed:
        for item in run.items:
            if item.mark == "keep" and item.cleaned:
                found.setdefault(run.model, (run, item))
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


ASSET_KINDS = {"character": "characters", "prop": "props", "background": "backgrounds", "effect": "effects"}


def asset_path(project, kind: str, category: str, name: str) -> tuple[str, list[str]]:
    """Where a draft would go in assets/, and what is wrong with that. category: a prop's, or who a character is."""
    if kind not in ASSET_KINDS:
        return "", ["choose a kind"]
    area, name, category = ASSET_KINDS[kind], name.strip().removesuffix(".png"), category.strip()
    wanted = assetformat.categories(project.settings)
    folder = f"{area}/{category}" if kind in ("character", "prop") else area
    path = f"assets/{folder}/{name}.png"
    if not name:
        return "", ["type a name"]
    # looked at first: assetformat leaves reference/ and raw/ alone, and a slash could lead out of assets/
    bad = assetformat.name_problems(name)
    if kind == "character" and (not assetformat.NAME.fullmatch(category) or category in assetformat.UNTOUCHED):
        bad.append("who is it? only a-z, 0-9 and _")
    if kind == "prop" and category not in wanted:
        bad.append("choose a category")
    if bad or (bad := assetformat.check(path, wanted)):
        return path, bad
    if (project.root / path).exists():
        return path, ["this file already exists"]
    index = sprites.load(project.root, project.settings)
    if path in sprites.moved(project.root) or name in index.aliases:
        bad.append("an older short still uses this name")
    elif taken := index.sprites.get(name):
        bad.append(f"the name is taken by {taken['ref']}")
    return path, bad


def copy_to_assets(project, image: str, kind: str, category: str = "", name: str = ""):
    """Copy a cleaned draft into assets/ at its own size, note source and prompt in the catalog, and commit those two files."""
    from kpstudio import assets, gitops
    from kpstudio.make import Report
    run, item = find(project, image)
    if not item.cleaned:
        raise art.ArtError(f"{item.id} has no cleaned version yet")
    path, bad = asset_path(project, kind, category, name)
    if bad:
        raise art.ArtError(f"{path or 'no path'}: {'; '.join(bad)}")
    try:
        listed = assets.with_generated(project, path, "" if run.prompt == UNKNOWN else run.prompt)
    except assets.CatalogError as exc:
        raise art.ArtError(f"nothing was copied: {exc}") from exc
    out, catalog = project.root / path, project.path("assets") / assets.CATALOG
    out.parent.mkdir(parents=True, exist_ok=True)
    data = (art.out_dir(project) / run.name / item.cleaned).read_bytes()
    try:
        with out.open("xb") as f:
            f.write(data)
    except FileExistsError:
        raise art.ArtError(f"{path} already exists; choose another name") from None
    catalog.write_text(listed, encoding="utf-8", newline="\n")
    report = Report(lines=[f"copied to {path} ({item.cleaned_size[0]}x{item.cleaned_size[1]})"])
    if project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [out, catalog], f"feat: {out.stem} from a draft"))
    return report


def reuse(run: Run, seed: str) -> dict:
    """Form values that repeat an image. The model's own template is taken off the saved prompt,
    because the form adds it again; a prompt without it is sent as is."""
    values = {"prompt": "" if run.prompt == UNKNOWN else run.prompt, "model": run.model if run.model in art.MODELS else "",
              "seed": seed if seed.isdigit() else "", "count": 1, "grid": run.width if run.width.isdigit() else "",
              "strength": run.strength if run.strength.isdigit() else "", "scene": run.kind == "scene", "raw_prompt": False,
              "refs": "|".join(run.refs), "lock_scene": run.lock_scene == "True"}
    kinds = [run.kind.replace("prop", "sprite")] if run.kind != UNKNOWN else ["sprite", "scene"]
    for kind in kinds if values["model"] else []:
        before, after = art.MODELS[values["model"]][kind].split("{p}")
        if run.prompt.startswith(before) and run.prompt.endswith(after):
            text = run.prompt[len(before):len(run.prompt) - len(after)]
            parts = run.parts or (text, "", "")
            return {**values, "prompt": text, **dict(zip(art.PARTS, parts, strict=True)), "scene": kind == "scene"}
    return {**values, "raw_prompt": bool(values["prompt"])}
