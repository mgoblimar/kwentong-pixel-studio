"""New pixel art: a Modal GPU makes raw images, then a local cleanup turns them into
real pixel art (flat background removed, cropped, snapped to a small grid in the
Endesga 32 palette, lone pixels cleared, whole-number preview).

Runs land in [art] out (default art-out/) as <date>-<slug>/ with seedN_raw.png,
seedN_<grid>px.png, seedN_<grid>px_x<scale>.png and prompt.txt. Nothing goes into
assets/: pick a result and copy it there by hand.

The GPU half (kpstudio.art_modal) needs the optional `modal` package and a one-time
`modal setup`. The cleanup needs only Pillow, so `pixelize` redoes it for free.
"""

from __future__ import annotations

import io
import random
import re
import time
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image

# Prompt templates per model; also read by the GPU side (kpstudio.art_modal).
MODELS = {
    "klein": dict(
        base="black-forest-labs/FLUX.2-klein-4B",
        lora="Limbicnation/pixel-art-lora",
        steps=4, guidance=1.0, size=512, lora_scale=1.0,
        sprite="pixel art sprite, {p}, chibi, game asset, transparent background",
        scene="pixel art, {p}, 16-bit pixel art, detailed background",
    ),
    "klein-plain": dict(   # same model without the pixel LoRA
        base="black-forest-labs/FLUX.2-klein-4B",
        lora=None,
        steps=4, guidance=1.0, size=512, lora_scale=0.0,
        sprite="pixel art sprite, {p}, chibi, game asset, transparent background",
        scene="pixel art, {p}, 16-bit pixel art, detailed background",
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
            "gpu": "L4", "volume": "kwentong-pixel-weights"}

ENDESGA32 = [
    "be4a2f", "d77643", "ead4aa", "e4a672", "b86f50", "733e39", "3e2731", "a22633",
    "e43b44", "f77622", "feae34", "fee761", "63c74d", "3e8948", "265c42", "193c3e",
    "124e89", "0099db", "2ce8f5", "ffffff", "c0cbdc", "8b9bb4", "5a6988", "3a4466",
    "262b44", "181425", "ff0044", "68386c", "b55088", "f6757a", "e8b796", "c28569",
]
PALETTE = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in ENDESGA32]

# (prompt, seeds, model, gpu, volume) -> raw PNG bytes, one per seed
Generator = Callable[[str, list[int], str, str, str], list[bytes]]


class ArtError(Exception):
    """Bad art options, or Modal is missing or not signed in."""


# ---------- cleanup (Pillow only) ----------

def remove_background(img: Image.Image, tol: int = 40) -> Image.Image:
    """Make the flat background transparent: flood fill from the edges over
    pixels close to the most common border colour."""
    img = img.convert("RGBA")
    w, h = img.size
    px = img.load()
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
    box = img.getchannel("A").point(lambda a: 255 if a >= 128 else 0).getbbox()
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
    px = img.load()
    cache = {}
    out = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    opx = out.load()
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
                        rs.append(r); gs.append(g); bs.append(b)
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
    src = img.load()
    out = img.copy()
    dst = out.load()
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


# ---------- settings and runs ----------

def settings(project) -> dict:
    return {**DEFAULTS, **project.settings.get("art", {})}


def out_dir(project) -> Path:
    return project.root / settings(project)["out"]


def check_options(count: int, grid: int, scale: int, model: str) -> None:
    if model not in MODELS:
        raise ArtError(f"model must be one of {', '.join(MODELS)}")
    if not 1 <= count <= 8:
        raise ArtError("count must be 1 to 8")
    if not 8 <= grid <= 256:
        raise ArtError("grid must be 8 to 256")
    if not 1 <= scale <= 32:
        raise ArtError("scale must be 1 to 32")


def modal_generate(prompt: str, seeds: list[int], model: str, gpu: str, volume: str) -> list[bytes]:
    try:
        from kpstudio import art_modal
    except ImportError as exc:
        raise ArtError('modal is not installed: run .venv\\Scripts\\python -m pip install -e ".[art]"') from exc
    import modal.exception

    try:
        return art_modal.generate(prompt, seeds, model, gpu, volume)
    except modal.exception.AuthError as exc:
        raise ArtError("Modal is not signed in: run `modal setup` once") from exc
    except modal.exception.Error as exc:
        raise ArtError(f"Modal: {type(exc).__name__}: {exc}") from exc


def save_set(raw: Image.Image, folder: Path, stem: str, grid: int, scale: int, scene: bool,
             clean: bool = True, bg_tol: int = 40) -> tuple[Path, Image.Image]:
    art = pixelize(raw, grid=grid, remove_bg=not scene, crop=not scene, bg_tol=bg_tol, clean=clean)
    art.save(folder / f"{stem}_{grid}px.png")
    upscale(art, scale).save(folder / f"{stem}_{grid}px_x{scale}.png")
    return folder / f"{stem}_{grid}px.png", art


def gen_art(project, prompt: str, count: int = 0, seed: int = -1, grid: int = 0, scene: bool = False,
            model: str = "", raw_prompt: bool = False, generate: Generator | None = None):
    """Make `count` images on Modal, clean each one up and save the run folder."""
    from kpstudio.make import Report, rel

    cfg = settings(project)
    prompt = " ".join(prompt.split())
    if not prompt:
        raise ArtError("prompt is empty")
    count, grid, scale, model = int(count or cfg["count"]), int(grid or cfg["grid"]), int(cfg["scale"]), model or cfg["model"]
    check_options(count, grid, scale, model)
    first = seed if seed >= 0 else random.randint(0, 2**31 - 1)
    seeds = [first + i for i in range(count)]
    full = prompt if raw_prompt else MODELS[model]["scene" if scene else "sprite"].format(p=prompt)

    started = time.time()
    pngs = (generate or modal_generate)(full, seeds, model, cfg["gpu"], cfg["volume"])
    took = time.time() - started

    slug = re.sub(r"[^a-z0-9]+", "-", prompt.lower()).strip("-")[:40] or "art"
    run = out_dir(project) / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}"
    run.mkdir(parents=True, exist_ok=True)
    (run / "prompt.txt").write_text(
        f"model: {model}\nseeds: {seeds}\ngrid: {grid}\nscene: {scene}\nprompt: {full}\n", encoding="utf-8")
    report = Report(lines=[f"{model} on {cfg['gpu']}: {len(pngs)} image(s) in {took:.0f}s", f"prompt: {full}"])
    for s, png in zip(seeds, pngs):
        raw = Image.open(io.BytesIO(png))
        raw.save(run / f"seed{s}_raw.png")
        path, art = save_set(raw, run, f"seed{s}", grid, scale, scene)
        report.add(f"seed {s}: {rel(project, path)} ({art.width}x{art.height})")
    report.add(f"saved to {rel(project, run)}; copy a keeper into assets/ by hand")
    return report


def pixelize_file(project, path: str | Path, grid: int = 0, scene: bool = False, clean: bool = True,
                  bg_tol: int = 40):
    """Redo the cleanup of a raw image (no GPU); writes next to it."""
    from kpstudio.make import Report, rel

    cfg = settings(project)
    src = Path(path)
    if not src.is_absolute() and not src.is_file():
        src = project.root / src
    if not src.is_file():
        raise ArtError(f"no image at {path}")
    grid, scale = int(grid or cfg["grid"]), int(cfg["scale"])
    check_options(1, grid, scale, cfg["model"])
    out, art = save_set(Image.open(src), src.parent, src.stem.removesuffix("_raw"), grid, scale, scene, clean, bg_tol)
    shown = rel(project, out) if out.is_relative_to(project.root) else str(out)
    return Report(lines=[f"{src.name} -> {shown} ({art.width}x{art.height})"])


@dataclass(frozen=True)
class Run:
    name: str
    prompt: str
    previews: list[str]   # file names of the upscaled previews


def runs(project, limit: int = 12) -> list[Run]:
    """Newest art runs first, for the web page."""
    root = out_dir(project)
    if not root.is_dir():
        return []
    found = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), reverse=True)[:limit]:
        info = folder / "prompt.txt"
        text = info.read_text(encoding="utf-8", errors="replace") if info.is_file() else ""
        prompt = next((line[8:] for line in text.splitlines() if line.startswith("prompt: ")), "")
        previews = sorted(p.name for p in folder.glob("*_x*.png"))
        found.append(Run(folder.name, prompt, previews))
    return found


def run_file(project, run: str, name: str) -> Path | None:
    """A PNG inside one run folder, or None; names come from the folder listing, never joined blindly."""
    root = out_dir(project)
    if not root.is_dir():
        return None
    folder = next((p for p in root.iterdir() if p.is_dir() and p.name == run), None)
    if folder is None:
        return None
    return next((p for p in folder.glob("*.png") if p.name == name), None)
