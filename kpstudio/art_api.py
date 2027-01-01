"""The art endpoint for agents outside this computer: request checks, the prompt and the previews.

GET /refs lists the style references; POST /generate makes 1 to 4 images from them. This file has no Modal in it,
so the tests run it with a fake GPU; kpstudio.art_api_modal deploys it. The model and the prompt wording are the ones
that won the reference test of 2026-12-24 (klein-plain with the channel's own sprites), not the project's [art] model.

The references live in a Modal Volume, put there by scripts/art_refs.py:
sprite/<name>.png and scene/<name>.png, already enlarged on white by art.load_refs, and palette.hex.
"""

from __future__ import annotations

import base64
import io
import logging
import random
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from kpstudio import art

MODEL = "klein-plain"
MODES = ("sprite", "scene")
PALETTE_FILE = "palette.hex"
MAX_COUNT = 4
SCALE = 8
GRID = {"sprite": 48, "scene": 240}     # as in the content repo's batches with references
NUMBERS = {1: "one reference image", 2: "two reference images", 3: "three reference images", 4: "four reference images"}
PROMPT = {
    "sprite": "A new pixel art sprite in exactly the same style as the {refs}: same pixel size, dark outline, limited palette and "
              "shading. Only the style comes from them, not their subjects. Draw {p}. Centered, plain white background, no text, no logo.",
    "scene": "A new pixel art game background in exactly the same style as the {refs}: same pixel size, dark outline, limited palette "
             "and shading. Only the style comes from them, not their layout. Draw {p}. No letters, no numbers, no text.",
}

# (prompt, seeds, reference PNGs) -> raw PNG bytes, one per seed
Generate = Callable[[str, list[int], list[bytes]], list[bytes]]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    refs: list[str] = Field(min_length=1, max_length=art.MAX_REFS)
    count: int = Field(default=2, ge=1, le=MAX_COUNT)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    mode: Literal["sprite", "scene"] = "sprite"


def find_refs(root: Path) -> dict[str, dict[str, Path]]:
    return {mode: {p.stem: p for p in sorted((root / mode).glob("*.png"))} for mode in MODES}


def full_prompt(prompt: str, mode: str, refs: int) -> str:
    return PROMPT[mode].format(refs=NUMBERS[refs], p=" ".join(prompt.split()).rstrip("."))


def read_palette(root: Path) -> list[tuple[int, ...]]:
    return [tuple(bytes.fromhex(line.lstrip("#"))) for line in (root / PALETTE_FILE).read_text(encoding="utf-8").split()]


def b64(png: bytes) -> str:
    return base64.b64encode(png).decode("ascii")


def make_preview(raw: bytes, mode: str, palette) -> dict:
    small = art.proper_pixelize(Image.open(io.BytesIO(raw)), GRID[mode], mode == "scene", palette)
    buf = io.BytesIO()
    art.upscale(small, SCALE).save(buf, format="PNG")
    return {"preview_png": b64(buf.getvalue()), "width": small.width, "height": small.height}


def create_api(root: Path, generate: Generate) -> FastAPI:
    api = FastAPI(title="kp-art-api", docs_url=None, redoc_url=None, openapi_url=None)
    gpu = threading.Lock()      # one request at a time, so a burst never starts a second GPU container

    @api.get("/refs")
    def refs() -> dict[str, list[str]]:
        return {mode: list(found) for mode, found in find_refs(root).items()}

    @api.post("/generate")
    def make(req: Request) -> dict:
        found = find_refs(root)
        known = found["sprite"] | found["scene"]
        if missing := [r for r in req.refs if r not in known]:
            raise HTTPException(400, f"unknown refs: {', '.join(missing)}. GET /refs lists the names")
        try:
            palette = read_palette(root)
        except (OSError, ValueError) as exc:
            raise HTTPException(500, f"{PALETTE_FILE} is missing or broken in the refs volume") from exc
        pngs = [known[r].read_bytes() for r in req.refs]
        prompt = full_prompt(req.prompt, req.mode, len(pngs))
        first = random.randint(0, 2**31 - 1) if req.seed is None else req.seed
        seeds = [first + i for i in range(req.count)]
        try:
            with gpu:
                raws = generate(prompt, seeds, pngs)
        except Exception as exc:
            logging.exception("generation failed")
            raise HTTPException(502, f"generation failed: {type(exc).__name__}") from exc

        images = []
        for seed, raw in zip(seeds, raws, strict=True):
            try:
                preview = make_preview(raw, req.mode, palette)
            except Exception:       # the raw image is already paid for, so it is still returned
                logging.exception("preview failed for seed %s", seed)
                preview = {"preview_png": None, "width": None, "height": None}
            images.append({"seed": seed, "raw_png": b64(raw), **preview})
        return {"model": MODEL, "mode": req.mode, "prompt": prompt, "refs": req.refs, "seeds": seeds,
                "preview_scale": SCALE, "images": images}

    return api
