"""Golden output for approved shorts: a short hash per native frame and one for the mix.
After an engine change, compare to prove approved shorts did not change."""

from __future__ import annotations

import hashlib
import json
import wave
from pathlib import Path

from PIL import Image

from kpstudio.schema import Scene

GOLDEN_FILE = "golden.json"


def frame_hash(path: Path) -> str:
    im = Image.open(path).convert("RGB")
    return hashlib.sha256(f"{im.width}x{im.height}".encode() + im.tobytes()).hexdigest()[:16]


def audio_hash(path: Path) -> str:
    with wave.open(str(path)) as w:
        return hashlib.sha256(w.readframes(w.getnframes())).hexdigest()[:16]


def snapshot(scene: Scene, frames_dir: Path, mix: Path) -> dict:
    return {"frames": [frame_hash(frames_dir / f"{i:04d}.png") for i in range(scene.frame_count)],
            "audio": audio_hash(mix)}


def save(scene: Scene, frames_dir: Path, mix: Path) -> Path:
    path = scene.folder / GOLDEN_FILE
    path.write_text(json.dumps(snapshot(scene, frames_dir, mix), indent=0) + "\n", encoding="utf-8")
    return path


def compare(scene: Scene, frames_dir: Path, mix: Path) -> list[str] | None:
    """None when the short has no golden.json; otherwise a list of differences (empty = match)."""
    path = scene.folder / GOLDEN_FILE
    if not path.is_file():
        return None
    gold, now = json.loads(path.read_text(encoding="utf-8")), snapshot(scene, frames_dir, mix)
    diffs = []
    if len(gold["frames"]) != len(now["frames"]):
        diffs.append(f"frame count {len(now['frames'])}, golden {len(gold['frames'])}")
    bad = [i for i, (a, b) in enumerate(zip(gold["frames"], now["frames"])) if a != b]
    if bad:
        fps = scene.canvas.fps
        shots = sorted({scene.shot_at(i / fps).id for i in bad})
        diffs.append(f"{len(bad)} frames differ (first {bad[0]}, shots: {', '.join(shots)})")
    if gold["audio"] != now["audio"]:
        diffs.append("audio mix differs")
    return diffs
