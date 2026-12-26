"""ffmpeg: native frames + mix -> MP4 and GIF, encoded to a temp file and swapped into place."""

from __future__ import annotations

import json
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


def frame_input(frames_dir: Path, fps: int) -> list[str]:
    """Input arguments for the numbered frames. Frames may change size between shots. By default
    ffmpeg then rebuilds the whole filter graph and drops what is still queued in it (a few MP4
    frames, everything so far for the GIF palette). With the rebuild off, the scale filter
    adapts to each new size by itself, so it must be the first filter."""
    return ["-reinit_filter", "0", "-framerate", str(fps), "-i", str(frames_dir / "%04d.png")]


def encode_mp4(frames_dir: Path, audio: Path, out: Path, fps: int, size: tuple[int, int],
               overlay: Path | None = None, tags: dict[str, str] | None = None) -> Path:
    """Every frame is upscaled nearest-neighbor to the output size and encoded; the audio is
    cut to the length of the frames. overlay is a transparent PNG of that size (the watermark)."""
    w, h = size
    count = sum(1 for _ in frames_dir.glob("[0-9]*.png"))
    mark = ["-i", str(overlay)] if overlay else []
    chain = f"[0:v]scale={w}:{h}:flags=neighbor" + ("[v];[v][2:v]overlay=0:0" if overlay else "") + ",format=yuv420p[out]"
    meta = [arg for key, value in (tags or {}).items() for arg in ("-metadata", f"{key}={value}")]
    ffmpeg(*frame_input(frames_dir, fps), "-i", str(audio), *mark,
           "-filter_complex", chain, "-map", "[out]", "-map", "1:a", *meta,
           "-c:v", "libx264", "-preset", "slow", "-crf", "16",
           "-c:a", "aac", "-b:a", "192k", "-t", f"{count / fps:.6f}", "-movflags", "+faststart", str(out))
    return out


def without_sound(movie: Path, out: Path) -> Path:
    """A copy of the MP4 with the same picture and no audio track."""
    return copy_of(movie, out, "-i", str(movie), "-map", "0:v", "-c", "copy")


def with_stereo(movie: Path, out: Path, silent: bool) -> Path:
    """A copy with the same picture and 48 kHz stereo AAC, as Facebook asks: the MP4's own sound, or silence."""
    quiet = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"] if silent else []
    return copy_of(movie, out, "-i", str(movie), *quiet, "-map", "0:v", "-map", "1:a" if silent else "0:a", "-c:v", "copy",
                   "-c:a", "aac", "-profile:a", "aac_low", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest")


def probe(movie: Path) -> tuple[float, bool]:
    """(seconds of picture, whether there is a sound track)."""
    done = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(movie)],
                          capture_output=True, text=True, errors="replace")
    try:
        streams = json.loads(done.stdout)["streams"]
        return float(next(s for s in streams if s["codec_type"] == "video")["duration"]), any(s["codec_type"] == "audio" for s in streams)
    except (ValueError, KeyError, StopIteration):
        raise EncodeError(f"{movie.name} cannot be measured; make the video again") from None


def with_track(movie: Path, track: Path, out: Path) -> Path:
    """The MP4's picture, copied as it is, with another sound track. Both must be equally long: -shortest could drop frames."""
    ffmpeg("-i", str(movie), "-i", str(track), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-profile:a", "aac_low",
           "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out))
    return out


def copy_of(movie: Path, out: Path, *args: str) -> Path:
    """Runs ffmpeg once per MP4: the copy is kept until the MP4 changes, and dated like it, so an interrupted upload can go on."""
    made = movie.stat()
    if out.is_file() and int(out.stat().st_mtime) == int(made.st_mtime):
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f"{out.stem}.part.mp4")
    ffmpeg(*args, "-movflags", "+faststart", str(part))
    os.utime(part, ns=(made.st_atime_ns, made.st_mtime_ns))
    os.replace(part, out)
    return out


def encode_gif(frames_dir: Path, out: Path, fps: int, gif_fps: int, size: tuple[int, int],
               overlay: Path | None = None) -> Path:
    w, h = size
    mark = ["-i", str(overlay)] if overlay else []
    stamp = f"[v];[1:v]scale={w}:{h}:flags=neighbor[m];[v][m]overlay=0:0" if overlay else ""
    ffmpeg(*frame_input(frames_dir, fps), *mark,
           "-filter_complex", f"[0:v]scale={w}:{h}:flags=neighbor,fps={gif_fps}{stamp},split[a][b];"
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
