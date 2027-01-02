"""Golden output for approved shorts: a short hash per native frame, one for the mix, the exported video and its sources.
After an engine change, compare frames and mix to prove approved shorts did not change. The video's hash says
which file was approved, and the sources' hash what it was made from, on any machine: git and copying change file times, not contents."""

from __future__ import annotations

import hashlib
import json
import wave
from functools import lru_cache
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


@lru_cache(maxsize=256)
def _file_hash(path: Path, changed: int, size: int) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()[:16]


def video_hash(path: Path) -> str:
    """Empty without a video. Read again only when the file's time or size changes."""
    if not path.is_file():
        return ""
    found = path.stat()
    return _file_hash(path, found.st_mtime_ns, found.st_size)


def sources_hash(paths: list[Path]) -> str:
    """One hash for the files a video is made from. Line ends do not count: git may change them per computer."""
    found = hashlib.sha256()
    for path in paths:
        if path.is_file():
            data = path.read_bytes().replace(b"\r\n", b"\n")
            found.update(f"{path.name}:{len(data)}:".encode() + data)
    return found.hexdigest()[:16]


def _saved(folder: Path, key: str) -> str | None:
    try:
        saved = json.loads((folder / GOLDEN_FILE).read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError, AttributeError):
        return None
    return saved if isinstance(saved, str) else None


def approved_video(folder: Path) -> str | None:
    """Hash of the video that was approved; None when golden.json does not say (saved before it was stored)."""
    return _saved(folder, "video")


def approved_sources(folder: Path) -> str | None:
    """Hash of what the approved video was made from; None when golden.json does not say."""
    return _saved(folder, "sources")


def snapshot(scene: Scene, frames_dir: Path, mix: Path) -> dict:
    return {"frames": [frame_hash(frames_dir / f"{i:04d}.png") for i in range(scene.frame_count)],
            "audio": audio_hash(mix)}


def save(scene: Scene, frames_dir: Path, mix: Path, video: Path, sources: str = "") -> Path:
    """sources: sources_hash of what the video was made from; empty when that is not certain."""
    path = scene.folder / GOLDEN_FILE
    saved = {**snapshot(scene, frames_dir, mix), "video": video_hash(video), **({"sources": sources} if sources else {})}
    path.write_text(json.dumps(saved, indent=0) + "\n", encoding="utf-8")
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
