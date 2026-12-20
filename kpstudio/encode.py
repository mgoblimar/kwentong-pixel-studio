"""ffmpeg: native frames + mix -> MP4 and GIF, encoded to a temp file and swapped into place."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

SWAP_TRIES = 3


class EncodeError(Exception):
    """ffmpeg is missing or failed."""


def ffmpeg(*args: str) -> None:
    if not shutil.which("ffmpeg"):
        raise EncodeError("ffmpeg is not on PATH")
    result = subprocess.run(["ffmpeg", "-y", "-v", "error", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise EncodeError(f"ffmpeg failed: {result.stderr.strip()[-800:]}")


def encode_mp4(frames_dir: Path, audio: Path, out: Path, fps: int, size: tuple[int, int]) -> Path:
    """Frames may change size between shots; the scale filter re-initialises on each change
    and upscales nearest-neighbor, so every shot lands on the same output size."""
    w, h = size
    ffmpeg("-framerate", str(fps), "-i", str(frames_dir / "%04d.png"), "-i", str(audio),
           "-vf", f"scale={w}:{h}:flags=neighbor,format=yuv420p",
           "-c:v", "libx264", "-preset", "slow", "-crf", "16",
           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out))
    return out


def encode_gif(frames_dir: Path, out: Path, fps: int, gif_fps: int, size: tuple[int, int]) -> Path:
    w, h = size
    ffmpeg("-framerate", str(fps), "-i", str(frames_dir / "%04d.png"),
           "-vf", f"fps={gif_fps},scale={w}:{h}:flags=neighbor,split[a][b];"
                  "[a]palettegen=max_colors=64[p];[b][p]paletteuse=dither=none",
           "-loop", "0", str(out))
    return out


def swap_into(src: Path, dest: Path) -> bool:
    """Atomically replace dest with src. False if dest stays locked (open in a player);
    src is then left where it is so nothing is lost."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(SWAP_TRIES):
        try:
            os.replace(src, dest)
            return True
        except PermissionError:
            if attempt < SWAP_TRIES - 1:
                time.sleep(1)
    return False
