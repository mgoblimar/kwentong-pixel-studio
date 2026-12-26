"""Studio sound: a copy of a short's exported MP4 with its music and sound effects at the loudness target, for YouTube and Facebook.

exports/<series>/<slug>/<slug>_studio.mp4 has the export's own picture, stream for stream, and 48 kHz stereo sound. The export
itself is never changed. The sound is the export's own track; a silent export gets the mix of scene.json's "audio" instead
(music presets and sound effects). The copy is kept until the export, that mix or the target changes. A short that needs a
song (a dance, or a post.md that says the export is silent) has no studio sound.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from kpstudio import audio, dance, encode, post, shorts
from kpstudio.config import Project
from kpstudio.make import rel
from kpstudio.upload import UploadError

NEEDS_SONG = "this short needs a song, so it has no studio sound; choose Silent"
TARGET_LUFS = -14.0
SLACK = 0.5                            # LUFS the finished copy may be off
METHOD = 1                             # raise it when the sound is made differently, so old copies are made again


def needs_song(d: shorts.Details) -> bool:
    """A dance, or a short whose post.md says that the export is silent."""
    text = d.files["post"].read_text(encoding="utf-8", errors="replace") if "post" in d.files else ""
    return bool(dance.files(d.short.folder)) or "the export is silent" in post.parts(text).get("Audio", "")


def target_of(project: Project) -> float:
    """[audio] loudness_lufs. A project that turned it off for its exports still gets a levelled copy."""
    found = project.settings.get("audio", {}).get("loudness_lufs", TARGET_LUFS)
    return TARGET_LUFS if found is None or found is False else float(found)


def mixed(project: Project, d: shorts.Details, seconds: float, out: Path) -> Path:
    """The mix of scene.json, for an export without sound."""
    if d.scene is None or not any(d.scene.audio.get(k) for k in ("music", "sfx", "tracks")):
        raise UploadError("the video is silent and scene.json has no music or sound effects; add them, or choose Silent")
    if abs(d.scene.length_s - seconds) > 0.1:
        raise UploadError(f"scene.json is {d.scene.length_s:g} s but the video is {seconds:.1f} s; make the video again")
    return audio.mix(d.scene, project, out)


def studio_copy(project: Project, d: shorts.Details) -> tuple[Path, str]:
    """The copy, made if needed, and a line about it."""
    if needs_song(d):
        raise UploadError(NEEDS_SONG)
    source, target, work = d.files["mp4"], target_of(project), d.short.folder / "render"
    out, state = source.with_name(f"{d.short.slug}_studio.mp4"), work / f"{d.short.slug}_studio.json"
    mix, track, part = (work / f"{d.short.slug}_studio{end}" for end in ("_mix.wav", "_level.wav", ".part.mp4"))
    work.mkdir(parents=True, exist_ok=True)
    try:
        seconds, has_sound = encode.probe(source)
        voice = source if has_sound and audio.level(source) is not None else mixed(project, d, seconds, mix)
        made = source.stat()
        parts = [METHOD, made.st_size, made.st_mtime_ns, target, hashlib.sha256(mix.read_bytes()).hexdigest() if voice == mix else ""]
        key = hashlib.sha256(json.dumps(parts).encode()).hexdigest()
        kept = read_state(state)
        if out.is_file() and kept.get("key") == key and kept.get("copy") == stamp(out):
            return out, kept["line"]
        audio.match_level(voice, track, target, seconds)
        encode.with_track(source, track, part)
        got = audio.level(part)
        if got is None or abs(got - target) > SLACK:
            raise UploadError(f"the sound came out at {'silence' if got is None else f'{got:.1f} LUFS'}, not {target:g}; check the mix in scene.json")
        if not encode.swap_into(part, out):
            raise UploadError(f"{out.name} is open in another program; close it and try again")
        line = f"studio sound: {rel(project, out)}, {got:.1f} LUFS"
        state.write_text(json.dumps({"key": key, "copy": stamp(out), "line": line}), encoding="utf-8")
        return out, line
    except (audio.AudioError, encode.EncodeError) as exc:
        raise UploadError(f"studio sound: {exc}") from exc
    finally:
        for path in (mix, track, part):
            path.unlink(missing_ok=True)


def stamp(path: Path) -> list[int]:
    return [path.stat().st_size, path.stat().st_mtime_ns]


def read_state(path: Path) -> dict:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}
