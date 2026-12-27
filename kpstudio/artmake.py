"""What the Art tab's Make form offers and how it is read: kinds, looks, sizes, tips, examples and new batch files.

read() turns the form into the options of art.plan(). The live preview, Generate, Dry run and New batch all go through it,
so the prompt on the page is the prompt that is sent.

Examples come from two files of [[example]] tables: web/static/art-examples.toml ships with the studio, and the owner's own
art/examples.toml in the content project gets one more at its end with each Save as example. Keys: kind, model, size, and
either subject, details and setting, or prompt (sent as is); optional lock_scene and draft (the image it was saved from).
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from kpstudio import art, gallery, gitops, shorts, sprites
from kpstudio.art import PARTS, ArtError
from kpstudio.draw import Assets
from kpstudio.make import Report, rel

SCENE = "scene"                # the size that means the model's own pixels
SCENE_WIDTH = 128              # px, for a model without a pixel size of its own: as wide as a kwentong scene
SHIPPED = Path(__file__).parent / "web" / "static" / "art-examples.toml"
OWN = "art/examples.toml"
SIZES = (("32", "Small sprite"), ("48", "Sprite"), ("64", "Big sprite"), (SCENE, "Scene"))


@dataclass(frozen=True)
class Kind:
    label: str
    line: str
    size: str
    tips: tuple[str, ...]


KINDS = {
    "character": Kind("Character or creature", "Someone or something alive, cut out", "48", (
        "One character at a time, with one pose.", "White fur or clothes: write \"plain blue background\" as the setting, or the cut-out takes the white away too.")),
    "prop": Kind("Prop", "One object, cut out", "48", (
        "White things such as rice need a blue backdrop: write \"plain blue background\" as the setting.",
        "For hiding behind, ask for something big: \"wide enough to hide him\".")),
    "background": Kind("Background", "A whole place, nothing cut out", SCENE, (
        "No characters in a background. They are added as sprites.", "Pale ground keeps the Tikbalang readable.",
        "Leave Lock colours off at night: greys shift.")),
    "effect": Kind("Effect", "Dust, smoke, sparks, cut out", "32", (
        "White smoke or dust needs a blue backdrop: write \"plain blue background\" as the setting.",)),
}

# model -> name on its card and one line about it; in the order of the cards
LOOKS = {
    "kwentong": ("Kwentong style", "The channel's own style, trained on its first shorts."),
    "klein-plain": ("Plain", "The base model without a trained style. Follows long descriptions well."),
    "klein": ("Pixel LoRA", "The base model with a general pixel-art style."),
    "sdxl": ("SDXL", "An older backup model. Takes no reference images."),
}


def number(form: dict, key: str, default: int) -> int:
    value = form.get(key, "").strip()
    try:
        return int(value) if value else default
    except ValueError:
        raise ArtError(f"{key} must be a whole number") from None


def grid_of(cfg: dict, model: str, size: str) -> int:
    """The width to ask for; 0 is the model's own pixels."""
    if size == SCENE:
        return SCENE_WIDTH if art.default_grid(cfg, model) else 0
    if not size.isdigit():
        raise ArtError("choose a size, or type a width")
    return int(size)


def read(cfg: dict, form: dict) -> dict:
    """The form as options for art.plan(). Scene follows from the kind."""
    kind, model = form.get("kind", ""), form.get("model", "") or cfg["model"]
    if kind not in KINDS:
        raise ArtError("choose a kind first")
    raw = form.get("raw_prompt") == "on"
    parts: tuple[str, ...] = ()
    if not raw:
        parts = tuple(" ".join(form.get(p, "").split()) for p in PARTS)
        if not parts[0]:
            raise ArtError("write a subject first")
    size = form.get("grid", "").strip() if form.get("size") == "other" else form.get("size", "") or KINDS[kind].size
    scene = kind == "background"
    return {"prompt": form.get("prompt", "") if raw else ", ".join(p for p in parts if p), "raw_prompt": raw, "parts": parts, "kind": kind, "scene": scene,
            "model": model, "grid": grid_of(cfg, model, size), "strength": number(form, "strength", 0), "count": number(form, "count", 0),
            "seed": number(form, "seed", -1), "lock_scene": scene and form.get("lock_scene") == "on",
            "refs": tuple(r for r in form.get("refs", "").split("|") if r)}


def preview(cfg: dict, form: dict) -> dict[str, str]:
    """The prompt as it will be sent, what is wrong with the form, and the estimate. queued: images already in a new batch."""
    try:
        images = number(form, "queued", 0) if "queued" in form else number(form, "count", cfg["count"])
        said = art.estimate(cfg, min(max(images, 0), 2000))
    except ArtError as exc:
        said = str(exc)
    try:
        return {"prompt": art.plan(cfg, **read(cfg, form)).prompt, "problem": "", "estimate": said}
    except ArtError as exc:
        return {"prompt": "", "problem": str(exc), "estimate": said}


def generate(project, form: dict) -> Report:
    dry = form.get("dry_run") == "on"
    report = art.gen_art(project, **read(art.settings(project), form), dry_run=dry)
    report.link = "" if dry else "/art?view=drafts"
    return report


def values_of(cfg: dict, run: gallery.Run | None = None, seed: str = "") -> dict:
    """What the form starts with: the defaults, or the settings of a draft."""
    if run is None:
        return {"kind": "character", "size": KINDS["character"].size, "model": cfg["model"], "count": cfg["count"]}
    values = gallery.reuse(run, seed)
    width, kind = SCENE if run.width == "own" else values["grid"], run.made or ("background" if values["scene"] else "prop")
    preset = width in dict(SIZES)
    return {**values, "kind": kind, "size": width if preset else "other" if width else KINDS[kind].size, "grid": "" if preset else width}


# ---------- reference images

def pictures(project, q: str = "", limit: int = 12) -> list[dict]:
    """Sprites and backgrounds whose name has every word of q, as the names art.load_refs() takes. A name with a folder in it
    would be read as a path there, so those go by their path. reference/ is other people's work and stays out."""
    index, root = sprites.load(project.root, project.settings), project.path("assets")
    found = []
    for name, e in sorted(index.sprites.items()):
        if "/reference/" not in f"/{e['ref']}" and not ("/" in name and "#" in e["ref"]):
            found.append({"name": e["ref"] if "/" in name else name, "file": e["ref"], "w": e["w"], "h": e["h"]})
    for path in sorted((root / "backgrounds").glob("*.png")):
        w, h = gallery.size(path)
        found.append({"name": rel(project, path), "file": rel(project, path), "w": w, "h": h})
    words = q.lower().split()
    return [f for f in found if f["w"] and all(w in f["name"].lower() for w in words)][:limit]


def picture(project, name: str):
    """The image behind a name of pictures(), or None. Slow, as it reads the index: for sheet frames and names from a draft."""
    if not (name in sprites.load(project.root, project.settings).sprites or re.fullmatch(r"assets/(?!.*\.\.)[^:\\]+\.png", name)):
        return None
    files = Assets(project.root, project.root, lambda: sprites.load(project.root, project.settings))
    return files.img(name) if files.exists(name) else None


# ---------- examples

def parse_examples(text: str) -> list[dict]:
    try:
        rows = tomllib.loads(text).get("example", [])
    except tomllib.TOMLDecodeError as exc:
        raise ArtError(f"examples: {exc}") from exc
    if not isinstance(rows, list):
        raise ArtError("examples: needs [[example]] tables")
    out = []
    for n, r in enumerate(rows, 1):
        texts = [r.get(k, "") for k in (*PARTS, "prompt", "draft")] if isinstance(r, dict) else [0]
        if not all(isinstance(t, str) for t in texts) or r.get("kind") not in KINDS or r.get("model") not in art.MODELS or not (r.get("subject") or r.get("prompt")):
            raise ArtError(f"examples: [[example]] {n} needs a kind, a model, and a subject or a prompt")
        size = str(r.get("size", KINDS[r["kind"]].size))
        if size != SCENE and not size.isdigit():
            raise ArtError(f"examples: [[example]] {n}: size is a width in pixels or \"{SCENE}\"")
        out.append({**{k: r.get(k, "") for k in (*PARTS, "prompt", "draft")}, "kind": r["kind"], "model": r["model"], "size": size, "lock_scene": r.get("lock_scene")})
    return out


def examples(project) -> tuple[list[dict], list[dict], str]:
    """(the owner's, the studio's, what is wrong with the owner's file)"""
    shipped, own = parse_examples(SHIPPED.read_text(encoding="utf-8")), project.root / OWN
    try:
        return parse_examples(own.read_text(encoding="utf-8")) if own.is_file() else [], shipped, ""
    except (ArtError, UnicodeDecodeError) as exc:
        return [], shipped, f"{OWN} cannot be read: {exc}"


def table(name: str, values: dict) -> str:
    """One TOML table. A JSON string, number, boolean or list of strings is written the same way in TOML."""
    return f"[[{name}]]\n" + "".join(f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in values.items())


def save_example(project, image: str, kind: str = "") -> Report:
    """Add a kept draft ("<run>/<seedN>") to the end of art/examples.toml, and commit that file alone."""
    run, item = gallery.find(project, image)
    if item.mark != "keep":
        raise ArtError("mark it Keep first; only a kept draft becomes an example")
    if kind not in KINDS:
        raise ArtError("choose a kind: character, prop, background or effect")
    if run.model not in art.MODELS:
        raise ArtError(f"the style of this draft is {run.model}, so an example cannot repeat it")
    if run.prompt == gallery.UNKNOWN:
        raise ArtError("this draft has no saved prompt")
    path, draft = project.root / OWN, rel(project, art.out_dir(project) / run.name / (item.cleaned or item.raw))
    before = path.read_bytes().decode("utf-8") if path.is_file() else ""      # bytes: line endings stay as they are
    if any(e["draft"] == draft for e in parse_examples(before)):
        raise ArtError("this draft is an example already")
    size = SCENE if run.width == "own" else int(run.width) if run.width.isdigit() else KINDS[kind].size
    lock = {"lock_scene": run.lock_scene == "True"} if kind == "background" and run.lock_scene else {}
    text = dict(zip(PARTS, run.parts, strict=True)) if run.parts else {"prompt": run.prompt}
    added = ("\n" if before and not before.endswith("\n") else "") + ("\n" if before else "# My examples for the Art tab's Make form. Save as example adds to the end.\n\n")
    added += table("example", {"kind": kind, **text, "model": run.model, "size": size, **lock, "draft": draft})
    parse_examples(before + added)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as f:
        f.write(added)
    report = Report(lines=[f"added to {OWN}"])
    if project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [path], f"feat: art example {run.label[:50]}"))
    return report


# ---------- a new batch file

def save_batch(project, form: dict) -> Report:
    """Write shorts/<series>/art-<from>-<to>.toml from the rows of the New batch form. Never overwrites; nothing is generated."""
    cfg, known = art.settings(project), shorts.all_shorts(project)
    try:
        rows = json.loads(form.get("rows", "") or "[]")
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and all(isinstance(v, str) for v in r.values()) for r in rows):
        raise ArtError("the rows of the batch cannot be read")
    if not rows:
        raise ArtError("add a prompt to the batch first")
    series, ends = form.get("series", ""), [form.get(k, "").strip() for k in ("from", "to")]
    if series not in {s.series for s in known}:
        raise ArtError("choose the series whose folder the file goes in")
    if not all(re.fullmatch(r"\d{1,3}", e) for e in ends) or int(ends[0]) > int(ends[1]):
        raise ArtError("from and to are part numbers, such as 06 and 10")
    model, strength, tables = form.get("model", "") or cfg["model"], number(form, "strength", 0), []
    for n, row in enumerate(rows, 1):
        if row.get("short") not in {s.slug for s in known}:
            raise ArtError(f"row {n}: choose a short")
        try:
            o = read(cfg, {**row, "model": model})
        except ArtError as exc:
            raise ArtError(f"row {n} ({row.get('name', '')}): {exc}") from exc
        kept = {k: o[k] for k in ("scene", "raw_prompt", "lock_scene", "grid") if o[k]}
        tables.append(table("art", {"short": row["short"], "name": row.get("name", "").strip(), "prompt": " ".join(o["prompt"].split()), **kept,
                                    "count": o["count"] or int(cfg["count"]), **({"seed": o["seed"]} if o["seed"] >= 0 else {}), **({"refs": list(o["refs"])} if o["refs"] else {})}))
    path = project.path("shorts") / series / f"art-{int(ends[0]):02d}-{int(ends[1]):02d}.toml"
    shown = rel(project, path)
    head = f"# From the Art tab's New batch form.\n# Check: kpstudio art-batch {shown} --dry-run\n\nmodel = {json.dumps(model)}\n" + (f"strength = {strength}\n" if strength else "")
    text = "\n".join([head, *tables])
    jobs = art.parse_batch(project, path.name, text)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except FileExistsError:
        raise ArtError(f"{shown} already exists; choose other numbers") from None
    report = Report(lines=[f"wrote {shown}: {len(jobs)} prompt(s), {sum(len(j.seeds) for j in jobs)} image(s)", "nothing generated and nothing committed yet"])
    report.link = "/art?view=batches&saved=1"
    return report
