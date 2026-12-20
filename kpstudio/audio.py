"""Mix a scene's audio tracks into one 16-bit mono WAV with numpy.

Track fields: file (project-relative WAV, 16-bit mono), gain (number, or [[t, gain], ...]
keys: linear between keys, a repeated time makes a step), start_s, end_s, loop,
fade_out_s (linear fade just before end_s)."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from kpstudio.schema import Scene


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
    sig = read_wav(root / track["file"], rate)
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


def mix(scene: Scene, root: Path, out_path: Path) -> Path:
    """Sum the tracks, scale so the peak is at most `peak` (default 0.89), write WAV."""
    spec = scene.audio
    rate = int(spec.get("rate", 44100))
    out = np.zeros(int(scene.length_s * rate))
    for track in spec.get("tracks", ()):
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
