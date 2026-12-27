"""Mix a scene's audio into one 16-bit mono WAV with numpy, then (optionally) normalize
loudness for the MP4 with ffmpeg.

scene.json "audio" may use any of:
  "music": {"preset": "chase", "mood": "minor", "bpm": 120, "seed": 1, "gain": 0.5, "end_s": 10}
           or {"file": "assets/audio/music/x.wav", ...}; it loops and fades out at end_s.
  "sfx":   [{"name": "sigh_soft", "at_s": 12.4, "gain": 0.9}, ...]; a name is a WAV in
           assets/audio/sfx (any subfolder) or a generated effect (see synth.SFX_NAMES).
  "tracks": low-level tracks, below.
Track fields: file (project-relative WAV, 16-bit mono), gain (number, or [[t, gain], ...]
keys: linear between keys, a repeated time makes a step), start_s, end_s, loop,
fade_out_s (linear fade just before end_s)."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

import json
import re
import shutil
import subprocess

from kpstudio import synth
from kpstudio.config import Project
from kpstudio.schema import Scene
from kpstudio.sprites import moved, now_at

SFX_DIR = "assets/audio/sfx"
DEFAULT_FADE_S = 0.05
SILENCE_LUFS = -70.0      # the gate of the loudness standard
LIMIT_DB = -2.0           # AAC adds up to about 1 dB to the peaks
LEVEL_TRIES = 5


class AudioError(Exception):
    """A track's file is missing or not 16-bit mono at the mix rate."""


def read_wav(path: Path, rate: int) -> np.ndarray:
    try:
        with wave.open(str(path)) as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                raise AudioError(f"{path.name}: expected 16-bit mono")
            if w.getframerate() != rate:
                raise AudioError(f"{path.name}: {w.getframerate()} Hz, the mix runs at {rate} Hz")
            raw = w.readframes(w.getnframes())
    except FileNotFoundError as exc:
        raise AudioError(f"{path} does not exist") from exc
    return np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768


def gain_curve(gain, times: np.ndarray) -> np.ndarray | float:
    """A constant, or piecewise-linear keys; at a repeated time the later key wins."""
    if isinstance(gain, (int, float)):
        return float(gain)
    keys = sorted(((float(t), float(g)) for t, g in gain), key=lambda k: k[0])
    kt = np.array([k[0] for k in keys])
    kg = np.array([k[1] for k in keys])
    seg = np.clip(np.searchsorted(kt, times, side="right") - 1, 0, len(kt) - 1)
    nxt = np.minimum(seg + 1, len(kt) - 1)
    span = kt[nxt] - kt[seg]
    x = np.where(span > 0, (times - kt[seg]) / np.where(span > 0, span, 1), 0.0)
    return kg[seg] + (kg[nxt] - kg[seg]) * np.clip(x, 0.0, 1.0)


def place_track(out: np.ndarray, track: dict, root: Path, rate: int) -> None:
    sig = read_wav(root / now_at(root, track["file"]), rate)
    n = len(out)
    start = int(track.get("start_s", 0) * rate)
    end = min(n, int(track["end_s"] * rate)) if "end_s" in track else n
    if end <= start:
        return
    if track.get("loop"):
        sig = np.resize(sig, end - start)
    seg = sig[: end - start]
    idx = np.arange(start, start + len(seg))
    part = seg * gain_curve(track.get("gain", 1.0), idx / rate)
    fade_n = int(track.get("fade_out_s", 0) * rate)
    if fade_n and "end_s" in track:
        part = part * np.minimum(1.0, (end - idx) / fade_n)
    out[start:start + len(seg)] += part


def find_sfx(root: Path, name: str) -> Path | None:
    hits = sorted((root / SFX_DIR).rglob(f"{name}.wav")) if (root / SFX_DIR).is_dir() else []
    if hits:
        return hits[0]
    old = next((new for old, new in moved(root).items() if old.startswith(f"{SFX_DIR}/") and Path(old).stem == name), None)
    return root / old if old and (root / old).is_file() else None


def sfx_path(root: Path, item: dict) -> Path:
    if "file" in item:
        return root / item["file"]
    found = find_sfx(root, item["name"])
    if found:
        return found
    if item["name"] in synth.SFX_NAMES:
        return synth.sfx_file(root, item["name"], int(item.get("seed", 1)))
    raise AudioError(f"sound '{item['name']}' is not in {SFX_DIR} and is not a generated effect "
                     f"({', '.join(synth.SFX_NAMES)})")


def expand_tracks(scene: Scene, root: Path) -> list[dict]:
    """music and sfx entries turned into low-level tracks (files relative to root)."""
    spec, tracks = scene.audio, []
    music = spec.get("music")
    if music:
        if "file" in music:
            path = root / music["file"]
        else:
            try:
                path = synth.music_file(root, music["preset"], music.get("mood", "minor"), music.get("bpm"),
                                        scene.length_s, int(music.get("seed", 1)))
            except KeyError as exc:
                raise AudioError(str(exc)) from exc
        tracks.append({"file": path.relative_to(root).as_posix(), "loop": True, "gain": music.get("gain", 0.5),
                       "start_s": music.get("start_s", 0), "end_s": music.get("end_s", scene.length_s),
                       "fade_out_s": music.get("fade_out_s", DEFAULT_FADE_S)})
    for item in spec.get("sfx", ()):
        track = {k: v for k, v in item.items() if k in ("gain", "loop", "end_s", "fade_out_s")}
        track.update(file=sfx_path(root, item).relative_to(root).as_posix(), start_s=item.get("at_s", 0))
        tracks.append(track)
    return tracks + list(spec.get("tracks", ()))


def mix(scene: Scene, project: Project, out_path: Path) -> Path:
    """Sum the tracks, scale so the peak is at most `peak` (default 0.89), write WAV.
    Quiet mixes are not boosted here; loudness() does that for the MP4."""
    root = project.root
    spec = scene.audio
    rate = int(spec.get("rate", 44100))
    out = np.zeros(int(scene.length_s * rate))
    for track in expand_tracks(scene, root):
        place_track(out, track, root, rate)
    peak = float(np.max(np.abs(out))) if len(out) else 0.0
    scale = min(1.0, float(spec.get("peak", 0.89)) / (peak or 1.0))
    pcm = (out * scale * 32767).astype("<i2")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return out_path


def loudness(src: Path, dst: Path, target_lufs: float, true_peak: float = -1.5) -> tuple[float, float]:
    """Two-pass ffmpeg loudnorm to target_lufs (integrated). Returns (input, output) LUFS."""
    if not shutil.which("ffmpeg"):
        raise AudioError("ffmpeg is not on PATH")
    base = f"loudnorm=I={target_lufs}:TP={true_peak}:LRA=11"
    first = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(src), "-af", base + ":print_format=json",
                            "-f", "null", "-"], capture_output=True, text=True)
    found = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", first.stderr)
    if first.returncode != 0 or not found:
        raise AudioError(f"loudness measure failed: {first.stderr.strip()[-400:]}")
    m = json.loads(found.group(0))
    second = (f"{base}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
              f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true:print_format=json")
    run = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-i", str(src), "-af", second, "-ar", "44100",
                          "-c:a", "pcm_s16le", str(dst)], capture_output=True, text=True)
    out = re.search(r"\{[^{}]*\"output_i\"[^{}]*\}", run.stderr)
    if run.returncode != 0 or not out:
        raise AudioError(f"loudness pass failed: {run.stderr.strip()[-400:]}")
    return float(m["input_i"]), float(json.loads(out.group(0))["output_i"])


def level(path: Path) -> float | None:
    """Integrated loudness in LUFS of a WAV or of a video's sound; None is silence."""
    run = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "loudnorm=print_format=json",
                          "-f", "null", "-"], capture_output=True, text=True, errors="replace")
    found = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", run.stderr)
    if run.returncode != 0 or not found:
        raise AudioError(f"loudness measure failed: {run.stderr.strip()[-400:]}")
    lufs = float(json.loads(found.group(0))["input_i"])
    return lufs if lufs > SILENCE_LUFS else None


def match_level(src: Path, dst: Path, target_lufs: float, seconds: float) -> None:
    """src at target_lufs as a 48 kHz stereo WAV of exactly that many seconds. loudness() stops short of the target when the
    peaks are in the way; this turns the sound up and limits the peaks, and measures until it fits."""
    now = level(src)
    if now is None:
        raise AudioError(f"{src.name} is silent")
    gain = 0.0
    for _ in range(LEVEL_TRIES):
        gain += target_lufs - now
        # stereo first: turning mono into stereo lowers each side by 3 dB. 192 kHz: the limiter also sees the peaks between samples
        chain = (f"aformat=channel_layouts=stereo,volume={gain:.3f}dB,aresample=192000,alimiter=limit={10 ** (LIMIT_DB / 20):.4f}:attack=5:release=60:level=false,"
                 f"aresample=48000,apad,atrim=end={seconds:.6f}")
        run = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-af", chain, "-c:a", "pcm_s16le", str(dst)],
                             capture_output=True, text=True, errors="replace")
        if run.returncode != 0:
            raise AudioError(f"level pass failed: {run.stderr.strip()[-400:]}")
        now = level(dst)
        if now is None:
            raise AudioError(f"{src.name} came out silent")
        if abs(now - target_lufs) <= 0.1:
            return


def library(root: Path, query: str = "") -> list[str]:
    """Compact lines: sound files (name, seconds, folder) and the generated presets."""
    lines = []
    for folder in ("assets/audio/music", SFX_DIR):
        for wav in sorted((root / folder).rglob("*.wav")) if (root / folder).is_dir() else []:
            if "generated" in wav.parts or query.lower() not in wav.stem.lower():
                continue
            with wave.open(str(wav)) as w:
                secs = w.getnframes() / w.getframerate()
            lines.append(f"{wav.stem} {secs:.1f}s ({wav.parent.relative_to(root).as_posix()})")
    lines.append("generated sfx: " + ", ".join(synth.SFX_NAMES))
    lines.append("music presets: " + ", ".join(synth.STYLES) + "; moods: " + ", ".join(synth.MOODS))
    return lines
