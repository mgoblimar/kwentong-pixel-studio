"""New pixel art: a Modal GPU makes raw images, then a local cleanup turns them into
real pixel art (flat background removed, cropped, snapped to a small grid in the
Endesga 32 palette, lone pixels cleared, whole-number preview).

Runs land in [art] out (default art-out/) as <date>-<slug>/ with seedN_raw.png,
seedN_<width>px.png, seedN_<width>px_x<scale>.png and prompt.txt. Nothing goes into
assets/ by itself; `kpstudio art-copy` puts a cleaned draft into a short's art/ folder.

The GPU half (kpstudio.art_modal) needs the optional `modal` package and a one-time
`modal setup`. The cleanup runs locally, so `pixelize` redoes it for free. Two kinds, set by
[art] cleanup: "classic" (above, Pillow only) and "proper" (the proper-pixel-art package finds
the pixel grid, then props are locked to the [art] palette file; scenes only with lock_scene).
"""

from __future__ import annotations

import importlib.util
import io
import random
import re
import time
import tomllib
from collections import Counter, deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

# Prompt templates per model; also read by the GPU side (kpstudio.art_modal). A lora starting with
# /cache is a file in the [art] volume. pixel: the size in image pixels of one drawn pixel, when the
# model keeps to a grid; the "proper" cleanup then uses it instead of a chosen sprite width.
MODELS = {
    "kwentong": dict(      # the channel's own style, trained on shorts 01-11 (docs/art.md)
        base="black-forest-labs/FLUX.2-klein-4B",
        lora="/cache/lora/kwentong-v1.safetensors",
        steps=4, guidance=1.0, size=1024, lora_scale=1.0, pixel=8,
        sprite="kwpx, pixel art, {p}, centered, plain white background",
        scene="kwpx, pixel art, {p}",
        refs=True,
    ),
    "klein": dict(
        base="black-forest-labs/FLUX.2-klein-4B",
        lora="Limbicnation/pixel-art-lora",
        steps=4, guidance=1.0, size=512, lora_scale=1.0,
        sprite="pixel art sprite, {p}, chibi, game asset, transparent background",
        scene="pixel art, {p}, 16-bit pixel art, detailed background",
        refs=True,
    ),
    "klein-plain": dict(   # same model without the pixel LoRA
        base="black-forest-labs/FLUX.2-klein-4B",
        lora=None,
        steps=4, guidance=1.0, size=512, lora_scale=0.0,
        sprite="pixel art sprite, {p}, chibi, game asset, transparent background",
        scene="pixel art, {p}, 16-bit pixel art, detailed background",
        refs=True,
    ),
    "sdxl": dict(
        base="stabilityai/stable-diffusion-xl-base-1.0",
        lora="nerijs/pixel-art-xl",
        steps=8, guidance=1.5, size=1024, lora_scale=1.2,
        sprite="pixel art, {p}, cute chibi character, plain white background, full body, centered",
        scene="pixel art, {p}, detailed background",
    ),
}

DEFAULTS = {"out": "art-out", "model": "klein-plain", "count": 2, "grid": 48, "scale": 8,
            "gpu": "L4", "volume": "kwentong-pixel-weights", "cleanup": "classic", "palette": "",
            "cost_per_hour": 0.74}      # dollars for an L4 on Modal, December 2026
FIRST_S, NEXT_S = 49, 2             # measured on 2026-12-21: loading the model with the first image, then each image

ENDESGA32 = [
    "be4a2f", "d77643", "ead4aa", "e4a672", "b86f50", "733e39", "3e2731", "a22633",
    "e43b44", "f77622", "feae34", "fee761", "63c74d", "3e8948", "265c42", "193c3e",
    "124e89", "0099db", "2ce8f5", "ffffff", "c0cbdc", "8b9bb4", "5a6988", "3a4466",
    "262b44", "181425", "ff0044", "68386c", "b55088", "f6757a", "e8b796", "c28569",
]
PALETTE = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in ENDESGA32]

# (prompt, seeds, model, gpu, volume, strength) -> raw PNG bytes, one per seed
Generator = Callable[[str, list[int], str, str, str, int], list[bytes]]
# ([(prompt, seeds)], model, gpu, volume, strength) -> the same per job, in order
BatchGenerator = Callable[[list[tuple[str, list[int]]], str, str, str, int], Iterator[list[bytes]]]


class ArtError(Exception):
    """Bad art options, or Modal is missing or not signed in."""


def remove_background(img: Image.Image, tol: int = 40) -> Image.Image:
    """Make the flat background transparent: flood fill from the edges over
    pixels close to the most common border colour."""
    img = img.convert("RGBA")
    w, h = img.size
    px: Any = img.load()
    border = [(x, y) for x in range(w) for y in (0, h - 1)] + \
             [(x, y) for y in range(h) for x in (0, w - 1)]
    bg = Counter(tuple(c // 8 * 8 for c in px[p][:3]) for p in border).most_common(1)[0][0]

    def close(c):
        return abs(c[0] - bg[0]) + abs(c[1] - bg[1]) + abs(c[2] - bg[2]) <= tol * 3 // 2

    seen = bytearray(w * h)
    q = deque()
    for x, y in border:
        if not seen[y * w + x] and close(px[x, y]):
            seen[y * w + x] = 1
            q.append((x, y))
    while q:
        x, y = q.popleft()
        r, g, b, _ = px[x, y]
        px[x, y] = (r, g, b, 0)
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny * w + nx] and close(px[nx, ny]):
                seen[ny * w + nx] = 1
                q.append((nx, ny))
    return img


def crop_to_square(img: Image.Image, margin: float = 0.06) -> Image.Image:
    """Crop to the visible sprite and centre it on a transparent square."""
    img = img.convert("RGBA")
    box = img.getchannel("A").point(lambda a: 255 if a >= 128 else 0).getbbox()  # pyright: ignore[reportOperatorIssue]
    if not box:
        return img
    img = img.crop(box)
    side = int(max(img.size) * (1 + 2 * margin))
    out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    out.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    return out


def nearest(c, palette=PALETTE):
    """Palette colour closest to c (weighted RGB distance, closer to how eyes see)."""
    r, g, b = c
    return min(palette, key=lambda p: 2 * (p[0] - r) ** 2 + 4 * (p[1] - g) ** 2 + 3 * (p[2] - b) ** 2)


def snap_to_grid(img: Image.Image, grid: int, palette=PALETTE) -> Image.Image:
    """Shrink to `grid` pixels wide. Each block takes the median colour of its
    visible pixels, snapped to the palette; a mostly transparent block stays clear."""
    img = img.convert("RGBA")
    w, h = img.size
    gw, gh = grid, max(1, round(h * grid / w))
    px: Any = img.load()
    cache = {}
    out = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    opx: Any = out.load()
    for gy in range(gh):
        y0, y1 = gy * h // gh, max(gy * h // gh + 1, (gy + 1) * h // gh)
        for gx in range(gw):
            x0, x1 = gx * w // gw, max(gx * w // gw + 1, (gx + 1) * w // gw)
            rs, gs, bs = [], [], []
            total = 0
            for y in range(y0, y1):
                for x in range(x0, x1):
                    total += 1
                    r, g, b, a = px[x, y]
                    if a >= 128:
                        rs.append(r)
                        gs.append(g)
                        bs.append(b)
            if rs and len(rs) * 2 >= total:
                m = len(rs) // 2
                med = (sorted(rs)[m], sorted(gs)[m], sorted(bs)[m])
                if med not in cache:
                    cache[med] = nearest(med, palette)
                opx[gx, gy] = (*cache[med], 255)
    return out


def despeckle(img: Image.Image) -> Image.Image:
    """A pixel that matches at most one of its 8 neighbours, while 5+ neighbours
    share one colour, takes that colour. Single-pixel highlights may go (clean=False keeps them)."""
    w, h = img.size
    src: Any = img.load()
    out = img.copy()
    dst: Any = out.load()
    for y in range(h):
        for x in range(w):
            c = src[x, y]
            if c[3] == 0:
                continue
            votes = Counter()
            same = 0
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx or dy:
                        n = src[x + dx, y + dy] if 0 <= x + dx < w and 0 <= y + dy < h else (0, 0, 0, 0)
                        votes[n] += 1
                        same += n == c
            top, k = votes.most_common(1)[0]
            if same <= 1 and k >= 5 and top[3] != 0:
                dst[x, y] = top
    return out


def upscale(img: Image.Image, scale: int) -> Image.Image:
    return img.resize((img.width * scale, img.height * scale), Image.Resampling.NEAREST)


def pixelize(img: Image.Image, grid: int = 48, remove_bg: bool = True, crop: bool = True,
             bg_tol: int = 40, clean: bool = True) -> Image.Image:
    if remove_bg:
        img = remove_background(img, bg_tol)
        if crop:
            img = crop_to_square(img)
    art = snap_to_grid(img, grid)
    return despeckle(art) if clean else art


def oklab(rgb, hue: float = 2.0) -> np.ndarray:
    """OKLab, where distance is close to what the eye sees; hue counts double so teal stays teal."""
    c = np.asarray(rgb, float) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    lms = np.cbrt(c @ np.array([[.4122214708, .2119034982, .0883024619],
                                [.5363325363, .6806995451, .2817188376],
                                [.0514459929, .1073969566, .6299787005]]))
    return lms @ np.array([[.2104542553, 1.9779984951, .0259040371],
                           [.7936177850, -2.4285922050, .7827717662],
                           [-.0040720468, .4505937099, -.8086757660]]) * (1, hue, hue)


def lock_palette(img: Image.Image, palette) -> Image.Image:
    """Every visible pixel becomes its nearest palette colour."""
    a = np.asarray(img.convert("RGBA"))
    colours, inverse = np.unique(a[..., :3].reshape(-1, 3), axis=0, return_inverse=True)
    pal, pal_lab = np.asarray(palette, np.uint8), oklab(palette)
    near = np.concatenate([((oklab(part)[:, None] - pal_lab[None]) ** 2).sum(-1).argmin(1)
                           for part in np.array_split(colours, max(1, len(colours) // 4096))])
    out = a.copy()
    out[..., :3] = pal[near][inverse.reshape(-1)].reshape(a.shape[:2] + (3,))
    out[out[..., 3] == 0] = 0
    return Image.fromarray(out)


def load_palette(project) -> list[tuple[int, ...]]:
    """The [art] palette file, one RRGGBB per line; Endesga 32 when none is set."""
    name = settings(project)["palette"]
    if not name:
        return PALETTE
    try:
        colours = [tuple(bytes.fromhex(line.lstrip("#"))) for line in (project.root / name).read_text(encoding="utf-8").split()]
    except (OSError, ValueError) as exc:
        raise ArtError(f"[art] palette: cannot read {name}: {exc}") from exc
    if not colours or any(len(c) != 3 for c in colours):
        raise ArtError(f"[art] palette: {name} needs one RRGGBB colour per line")
    return colours


def object_width(cut: Image.Image) -> int:
    """Width of the object on a cut-out image; near-empty columns are leftover background specks."""
    alpha = np.asarray(cut.getchannel("A")) >= 128
    columns = np.flatnonzero(alpha.sum(0) > cut.height * 0.04)
    return int(columns[-1] - columns[0] + 1) if len(columns) else cut.width


def proper_pixelize(img: Image.Image, grid: int = 0, scene: bool = False, palette=PALETTE, lock_scene: bool = False,
                    bg_tol: int = 40, pixel: int = 0) -> Image.Image:
    """One output pixel per drawn pixel. Its size in the raw image is `grid` sprite pixels across the
    object (or the whole scene) when grid is set, else the model's own `pixel` size."""
    from proper_pixel_art import PixelateConfig, pixelate

    img = img.convert("RGB") if scene else img.convert("RGBA")
    if not scene and img.getchannel("A").getextrema()[0] == 255:   # not cut out yet
        img = remove_background(img, bg_tol)
    if grid:
        pixel = max(1, round((img.width if scene else object_width(img)) / grid))
    art = pixelate(img, PixelateConfig.from_dict({"pixel_width": pixel})).image.convert("RGBA")
    if not scene:
        art = art.crop(art.getchannel("A").getbbox())
    return art if scene and not lock_scene else lock_palette(art, palette)


def settings(project) -> dict:
    return {**DEFAULTS, **project.settings.get("art", {})}


def out_dir(project) -> Path:
    return project.root / settings(project)["out"]


def check_cleanup(project) -> None:
    """Fail on a bad [art] cleanup or palette before a GPU starts."""
    kind = settings(project)["cleanup"]
    if kind not in ("classic", "proper"):
        raise ArtError('[art] cleanup must be "classic" or "proper"')
    if kind == "proper":
        load_palette(project)
        if importlib.util.find_spec("proper_pixel_art") is None:
            raise ArtError('proper-pixel-art is not installed: run python -m pip install -e ".[art]" with the studio\'s .venv active')


def default_grid(cfg: dict, model: str) -> int:
    """0 means the model's own pixel size, which only the "proper" cleanup can use."""
    return 0 if cfg["cleanup"] == "proper" and MODELS.get(model, {}).get("pixel") else int(cfg["grid"])


def check_options(count: int, grid: int, scale: int, model: str, strength: int = 0) -> None:
    if model not in MODELS:
        raise ArtError(f"model must be one of {', '.join(MODELS)}")
    if strength and not MODELS[model]["lora"]:
        raise ArtError(f"{model} has no trained style, so strength does nothing; leave it empty")
    if strength and not 10 <= strength <= 150:
        raise ArtError("strength must be 10 to 150 (percent)")
    if not 1 <= count <= 8:
        raise ArtError("count must be 1 to 8")
    if grid and not 8 <= grid <= 256:
        raise ArtError("grid must be 8 to 256")
    if not 1 <= scale <= 32:
        raise ArtError("scale must be 1 to 32")


def modal_generate_many(jobs: list[tuple[str, list[int]]], model: str, gpu: str, volume: str,
                        strength: int = 0, refs: list[list[bytes]] | None = None) -> Iterator[list[bytes]]:
    try:
        from kpstudio import art_modal
    except ImportError as exc:
        raise ArtError('modal is not installed: run python -m pip install -e ".[art]" with the studio\'s .venv active') from exc
    import modal.exception

    try:
        yield from art_modal.generate_many(jobs, model, gpu, volume, strength, refs=refs)
    except modal.exception.AuthError as exc:
        raise ArtError("Modal is not signed in: run `modal setup` once") from exc
    except modal.exception.Error as exc:
        raise ArtError(f"Modal: {type(exc).__name__}: {exc}") from exc


def modal_generate(prompt: str, seeds: list[int], model: str, gpu: str, volume: str, strength: int = 0,
                   refs: list[bytes] | None = None) -> list[bytes]:
    return list(modal_generate_many([(prompt, seeds)], model, gpu, volume, strength, [refs] if refs else None))[0]


def estimate(cfg: dict, images: int) -> str:
    """A guess for the page and the dry run, from one measured run; a cold start takes longer."""
    try:
        rate = float(cfg["cost_per_hour"])
    except (TypeError, ValueError):
        raise ArtError("[art] cost_per_hour must be a number of dollars") from None
    seconds = FIRST_S + NEXT_S * (images - 1) if images else 0
    return f"Estimate: about {seconds} s and ${seconds * rate / 3600:.2f} for {images} image(s), at ${rate:.2f} an hour"


def save_set(project, raw: Image.Image, folder: Path, stem: str, grid: int, scale: int, scene: bool, model: str,
             lock_scene: bool = False, clean: bool = True, bg_tol: int = 40) -> tuple[Path, Image.Image]:
    if settings(project)["cleanup"] == "proper":
        art = proper_pixelize(raw, grid, scene, load_palette(project), lock_scene, bg_tol,
                              MODELS.get(model, {}).get("pixel", 0))
    else:
        art = pixelize(raw, grid=grid, remove_bg=not scene, crop=not scene, bg_tol=bg_tol, clean=clean)
    path = folder / f"{stem}_{art.width}px.png"
    art.save(path)
    upscale(art, scale).save(folder / f"{stem}_{art.width}px_x{scale}.png")
    return path, art


@dataclass(frozen=True)
class Job:
    """One prompt with its options checked and its seeds chosen."""
    label: str      # names the run folder
    prompt: str     # as sent to the model
    seeds: list[int]
    grid: int       # 0: the model's own pixel size
    scale: int
    scene: bool
    model: str
    strength: int = 0           # percent of the trained style; 0: the model's default
    lock_scene: bool = False
    refs: tuple[str, ...] = ()  # reference images: sprite names or paths in the project
    kind: str = ""              # what the Make form was asked for; only noted in prompt.txt
    parts: tuple[str, ...] = ()  # subject, details, setting, when the prompt was written in those boxes


def plan(cfg: dict, prompt: str, count: int = 0, seed: int = -1, grid: int = 0, scene: bool = False,
         model: str = "", raw_prompt: bool = False, label: str = "", strength: int = 0,
         lock_scene: bool = False, refs: tuple[str, ...] | list[str] = (), kind: str = "", parts: tuple[str, ...] = ()) -> Job:
    prompt = " ".join(prompt.split())
    if not prompt:
        raise ArtError("prompt is empty")
    model = model or cfg["model"]
    count, grid, scale = int(count or cfg["count"]), int(grid or default_grid(cfg, model)), int(cfg["scale"])
    check_options(count, grid, scale, model, strength)
    if refs and not MODELS[model].get("refs"):
        raise ArtError(f"{model} takes no reference images; use a klein model")
    if len(refs) > MAX_REFS:
        raise ArtError(f"at most {MAX_REFS} reference images")
    first = seed if seed >= 0 else random.randint(0, 2**31 - 1)
    full = prompt if raw_prompt else MODELS[model]["scene" if scene else "sprite"].format(p=prompt)
    return Job(label or slug(prompt)[:40] or "art", full, [first + i for i in range(count)], grid, scale, scene, model,
               strength, lock_scene, tuple(refs), kind, tuple(parts))


MAX_REFS = 4
PARTS = ("subject", "details", "setting")
REF_SIZE = 512   # longest side a reference is enlarged to, by whole-number nearest-neighbour steps


def load_refs(project, refs) -> list[bytes]:
    """Reference images as PNG bytes for the model: a sprite name from the index (sheet frames work) or an image path
    in the project. Small pixel art is enlarged by a whole number with no smoothing and set on white, like the
    sprites the model is asked for."""
    from kpstudio import sprites
    from kpstudio.draw import Assets

    assets = Assets(project.root, project.root, lambda: sprites.load(project.root, project.settings))
    out = []
    for ref in refs:
        path = (project.root / ref).resolve()
        if "/" in ref or ref.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            if not path.is_relative_to(project.root.resolve()) or not path.is_file():
                raise ArtError(f"reference '{ref}' is not an image in the project")
            img = Image.open(path).convert("RGBA")
        elif assets.exists(ref):
            img = assets.img(ref).convert("RGBA")
        else:
            raise ArtError(f"reference '{ref}' is not a sprite name or an image in the project")
        bbox = img.getchannel("A").getbbox()
        img = img.crop(bbox) if bbox else img
        k = max(1, REF_SIZE // max(img.size))
        img = img.resize((img.width * k, img.height * k), Image.Resampling.NEAREST)
        flat = Image.new("RGB", img.size, (255, 255, 255))
        flat.paste(img, mask=img.getchannel("A"))
        buf = io.BytesIO()
        flat.save(buf, format="PNG")
        out.append(buf.getvalue())
    return out


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def save_raws(project, job: Job, pngs: list[bytes]) -> Path:
    """The run folder with prompt.txt and the raw images; quick, so it can run while the GPU waits."""
    run = out_dir(project) / f"{time.strftime('%Y%m%d-%H%M%S')}-{job.label}"
    run.mkdir(parents=True, exist_ok=True)
    (run / "prompt.txt").write_text(f"model: {job.model}\nstrength: {job.strength or 'default'}\nseeds: {job.seeds}\n"
                                    f"grid: {job.grid or 'own'}\nscene: {job.scene}\nlock_scene: {job.lock_scene}\n"
                                    + (f"kind: {job.kind}\n" if job.kind else "")
                                    + "".join(f"{k}: {v}\n" for k, v in zip(PARTS, job.parts) if v)
                                    + (f"refs: {', '.join(job.refs)}\n" if job.refs else "")
                                    + f"prompt: {job.prompt}\n", encoding="utf-8")
    for s, png in zip(job.seeds, pngs):
        Image.open(io.BytesIO(png)).save(run / f"seed{s}_raw.png")
    return run


def clean_run(project, job: Job, run: Path, report) -> None:
    from kpstudio.make import rel
    for s in job.seeds:
        path, art = save_set(project, Image.open(run / f"seed{s}_raw.png"), run, f"seed{s}", job.grid, job.scale,
                             job.scene, job.model, job.lock_scene)
        report.add(f"seed {s}: {rel(project, path)} ({art.width}x{art.height})")


def gen_art(project, prompt: str, count: int = 0, seed: int = -1, grid: int = 0, scene: bool = False,
            model: str = "", raw_prompt: bool = False, strength: int = 0, lock_scene: bool = False,
            refs: tuple[str, ...] | list[str] = (), kind: str = "", parts: tuple[str, ...] = (), dry_run: bool = False,
            generate: Generator | None = None):
    """Make `count` images on Modal, clean each one up and save the run folder. dry_run checks everything and stops there."""
    from kpstudio.make import Report, rel

    cfg = settings(project)
    check_cleanup(project)
    job = plan(cfg, prompt, count, seed, grid, scene, model, raw_prompt, strength=strength, lock_scene=lock_scene,
               refs=refs, kind=kind, parts=parts)
    extra = {"refs": load_refs(project, job.refs)} if job.refs else {}
    if dry_run:
        return Report(lines=[f"{len(job.seeds)} image(s), {job.model} on {cfg['gpu']}; nothing generated",
                             f"{job.grid or 'own '}px{' scene' if job.scene else ''}{f' refs {len(job.refs)}' if job.refs else ''}",
                             f"prompt: {job.prompt}", estimate(cfg, len(job.seeds))])
    started = time.time()
    pngs = (generate or modal_generate)(job.prompt, job.seeds, job.model, cfg["gpu"], cfg["volume"], job.strength, **extra)
    report = Report(lines=[f"{job.model} on {cfg['gpu']}: {len(pngs)} image(s) in {time.time() - started:.0f}s",
                           f"prompt: {job.prompt}"])
    run = save_raws(project, job, pngs)
    clean_run(project, job, run, report)
    report.add(f"saved to {rel(project, run)}; pick keepers on the Art tab")
    return report


BATCH_KEYS = {"short": str, "name": str, "prompt": str, "count": int, "seed": int, "grid": int,
              "scene": bool, "raw_prompt": bool, "lock_scene": bool, "refs": list}


def load_batch(project, file: str | Path) -> list[Job]:
    """The jobs of a batch file in the project."""
    path = (project.root / file).resolve()
    if not str(file).strip() or path.suffix != ".toml" or not path.is_relative_to(project.root.resolve()):
        raise ArtError("the batch must be a .toml file inside the project")
    if not path.is_file():
        raise ArtError(f"no batch file at {file}")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ArtError(f"{path.name} is not valid TOML: {exc}") from exc
    return parse_batch(project, path.name, text)


def parse_batch(project, name: str, text: str) -> list[Job]:
    """Optional `model` and `strength`, then one [[art]] table per prompt. Everything is checked here, before a
    GPU starts or a new batch file is written."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ArtError(f"{name} is not valid TOML: {exc}") from exc
    rows = data.get("art")
    if set(data) - {"model", "strength", "art"} or not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ArtError(f"{name} needs [[art]] tables, and only 'model' and 'strength' above them")
    if type(data.get("strength", 0)) is not int or type(data.get("model", "")) is not str:
        raise ArtError(f"{name}: strength must be a whole number and model a name in quotes")
    check_cleanup(project)
    cfg, jobs = settings(project), []
    for n, row in enumerate(rows, 1):
        where = f"[[art]] {n} ({row.get('name', '?')})"
        bad = [k for k, v in row.items() if k not in BATCH_KEYS or type(v) is not BATCH_KEYS[k]
               or (k == "refs" and not all(isinstance(r, str) and r.strip() for r in v))]
        if bad:
            raise ArtError(f"{where}: unknown key or wrong type: {', '.join(bad)}")
        label = slug(f"{row.get('short', '')} {row.get('name', '')}")
        if not slug(row.get("short", "")) or not slug(row.get("name", "")):
            raise ArtError(f"{where}: short and name are required")
        if label in [j.label for j in jobs]:
            raise ArtError(f"{where}: '{label}' is used twice")
        options = {k: v for k, v in row.items() if k not in ("short", "name", "prompt")}
        try:
            jobs.append(plan(cfg, row.get("prompt", ""), model=data.get("model", ""), label=label,
                             strength=data.get("strength", 0), **options))
            load_refs(project, jobs[-1].refs)   # every reference must exist before a GPU starts
        except ArtError as exc:
            raise ArtError(f"{where}: {exc}") from exc
    return jobs


def gen_batch(project, file: str | Path, dry_run: bool = False, generate: BatchGenerator | None = None):
    """Many prompts, for any number of shorts, in one Modal app so the model loads once. Raw images
    are saved as each prompt finishes; the cleanup waits until the GPU is released."""
    from kpstudio.make import Report, rel

    cfg, jobs = settings(project), load_batch(project, file)
    images, model = sum(len(j.seeds) for j in jobs), jobs[0].model
    if dry_run:
        return Report(lines=[f"{len(jobs)} prompt(s), {images} image(s), {model} on {cfg['gpu']}; nothing generated",
                             *[f"{j.label}: {len(j.seeds)} x {j.grid or 'own '}px{' scene' if j.scene else ''}"
                               f"{f' refs {len(j.refs)}' if j.refs else ''} - {j.prompt}" for j in jobs], estimate(cfg, images)])
    done: list[tuple[Job, Path, float]] = []
    report, error = Report(), None
    started = last = time.time()
    extra = {"refs": [load_refs(project, j.refs) for j in jobs]} if any(j.refs for j in jobs) else {}
    results = (generate or modal_generate_many)([(j.prompt, j.seeds) for j in jobs], model, cfg["gpu"], cfg["volume"],
                                                jobs[0].strength, **extra)
    try:
        for job, pngs in zip(jobs, results):
            done.append((job, save_raws(project, job, pngs), time.time() - last))
            last = time.time()
    except ArtError as exc:
        error = exc
    finally:
        if close := getattr(results, "close", None):
            close()   # stops the Modal app before the cleanup
    report.add(f"{model} on {cfg['gpu']}: {len(done)} of {len(jobs)} prompt(s), "
               f"{sum(len(j.seeds) for j, _, _ in done)} image(s) in {time.time() - started:.0f}s")
    for job, run, took in done:
        clean_run(project, job, run, Report())
        report.add(f"{job.label}: {len(job.seeds)} image(s) in {took:.0f}s, {rel(project, run)}")
    if error:
        left = ", ".join(j.label for j in jobs[len(done):])
        return report.fail(f"stopped: {error}. Not made: {left}")
    report.add("pick keepers on the Art tab")
    return report


def pixelize_file(project, path: str | Path, grid: int = 0, scene: bool = False, clean: bool = True,
                  bg_tol: int = 40, lock_scene: bool = False):
    """Redo the cleanup of a raw image (no GPU); writes next to it."""
    from kpstudio.make import Report, rel

    cfg = settings(project)
    src = Path(path)
    if not src.is_absolute() and not src.is_file():
        src = project.root / src
    if not src.is_file():
        raise ArtError(f"no image at {path}")
    check_cleanup(project)
    model = run_info(src.parent).get("model", "")
    grid, scale = int(grid or default_grid(cfg, model)), int(cfg["scale"])
    check_options(1, grid, scale, cfg["model"])
    out, art = save_set(project, Image.open(src), src.parent, src.stem.removesuffix("_raw"), grid, scale, scene, model,
                        lock_scene, clean, bg_tol)
    shown = rel(project, out) if out.is_relative_to(project.root) else str(out)
    return Report(lines=[f"{src.name} -> {shown} ({art.width}x{art.height})"])


@dataclass(frozen=True)
class Run:
    name: str
    prompt: str
    model: str
    pairs: list[tuple[str, list[str]]]   # per seed: the raw image and its upscaled previews


def run_info(folder: Path) -> dict[str, str]:
    """prompt.txt as {"model": ..., "prompt": ...}; empty when there is none."""
    info = folder / "prompt.txt"
    lines = info.read_text(encoding="utf-8", errors="replace").splitlines() if info.is_file() else []
    return dict(line.split(": ", 1) for line in lines if ": " in line)


def runs(project, limit: int = 24) -> list[Run]:
    """Newest art runs first, for the web page."""
    root = out_dir(project)
    if not root.is_dir():
        return []
    found = []
    folders = sorted((p for p in root.iterdir() if p.is_dir() and any(p.glob("*_raw.png"))), reverse=True)
    for folder in folders[:limit]:
        info = run_info(folder)
        pairs = [(raw.name, sorted(p.name for p in folder.glob(f"{raw.stem.removesuffix('_raw')}_*px_x*.png")))
                 for raw in sorted(folder.glob("*_raw.png"))]
        found.append(Run(folder.name, info.get("prompt", ""), info.get("model", ""), pairs))
    return found


def run_sizes(project) -> dict[str, int]:
    """Run folder name -> how many raw images it holds; names only, no file is opened."""
    root = out_dir(project)
    if not root.is_dir():
        return {}
    sizes = {p.name: len(list(p.glob("*_raw.png"))) for p in root.iterdir() if p.is_dir()}
    return {name: n for name, n in sizes.items() if n}


def run_short(run: str, slugs: list[str]) -> str:
    """The short a run was made for: batches name their folder <date>-<time>-<short>-<name>. '' when it does not say."""
    label = run.split("-", 2)[-1]
    return max((s for s in slugs if label == s or label.startswith(s + "-")), key=len, default="")


def run_file(project, run: str, name: str) -> Path | None:
    """A PNG inside one run folder, or None; names come from the folder listing, never joined blindly."""
    root = out_dir(project)
    if not root.is_dir():
        return None
    folder = next((p for p in root.iterdir() if p.is_dir() and p.name == run), None)
    if folder is None:
        return None
    return next((p for p in folder.glob("*.png") if p.name == name), None)
