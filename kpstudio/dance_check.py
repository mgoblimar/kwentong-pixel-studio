"""Looking at a dance before it is used: the side-by-side preview with a click on every beat, the things to
watch for, and the owner's approval. The approval is a fingerprint of the movement kept in dance.json, so any
change to the dance asks for a new one; changing only the credit does not."""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from kpstudio import dance, rigs
from kpstudio.config import Project
from kpstudio.synth import RATE, write_wav

FPS, HIGH, ZOOM = 30, 480, 3                     # preview frames a second, height, and output pixels per character pixel
LONGEST_S = 24                                   # a looping dance plays twice when that fits
BACK, INK, GOLD = (150, 196, 214), (20, 20, 40), (243, 180, 63)


def end_of(name: str) -> str:
    return f"-{name}" if name else ""


def approved(data: dict) -> bool:
    return bool(data.get("approved")) and data["approved"] == dance.fingerprint(data)


def read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise dance.DanceError(f"{path.name} cannot be read: {exc}") from exc
    if not isinstance(data, dict) or data.get("format") != dance.FORMAT:
        raise dance.DanceError(f"{path.name} is not a dance made by kpstudio dance")
    return data


def unapproved(folder: Path) -> list[str]:
    """Names of dance files nobody approved; files of the older tool are not asked about."""
    out = []
    for path in dance.files(folder):
        try:
            if not approved(read(path)):
                out.append(path.name)
        except dance.DanceError:
            continue
    return out


# ---------- what to watch for ----------

@lru_cache(maxsize=32)
def _rig_notes(root: Path, path: Path, name: str, changed: tuple) -> tuple[str, ...]:
    data = read(path)
    rig = rigs.load(root, name)
    if rig["type"] == "sprite":                  # no hands or feet to go wrong
        return ()
    poses, did = rigs.arrange(data, rig)
    per, out = data["per_beat"], []
    beats = lambda hits: ", ".join(str(b) for b in sorted({min(i // per, data["beats"] - 1) + 1 for i in hits}))
    if did["faces"]:
        out.append(f"{name}: a hand was kept out of the face on beats {', '.join(map(str, did['faces']))}")
    touch = [i for i, p in enumerate(poses) if math.dist(p["near"], p["far"]) < 0.7 * rig["hands_gap"]]
    if touch:
        out.append(f"{name}: the hands cover each other on beats {beats(touch)}")
    floor, step = rig["at"][1], 0.15 * rig["leg"]
    slide = [i for i, (a, b) in enumerate(zip(poses, poses[1:])) for f in ("nfoot", "ffoot")
             if a[f][1] >= floor and b[f][1] >= floor and abs(a[f][0] - b[f][0]) > step]
    if slide:
        out.append(f"{name}: a foot slides along the floor on beats {beats(slide)}")
    if max(math.dist(poses[0][k], poses[-1][k]) for k in ("near", "far", "hip")) > 0.3 * rig["arm"]:
        out.append(f"{name}: jumps when the dance starts over")
    return tuple(out)


def notes(project: Project, path: Path, data: dict) -> list[str]:
    out = []
    if not data.get("tracking", {}).get("ok", True):
        out.append(f"Tracking looks weak: {data['tracking']['text']}")
    if not data["confirmed"]:
        out.append("The tempo or beat 1 is a guess")
    post, ref = data.get("post_bpm"), data["ref_bpm"]
    if not post:
        out.append("No posting tempo yet, so the preview plays at the video's own tempo")
    elif abs(post / ref - 1) > dance.settings(project)["tempo_warn"]:
        out.append(f"The posting tempo is {post / ref - 1:+.0%} against the video")
    for name in shown(project, data):
        try:
            out += _rig_notes(project.root, path, name, (path.stat().st_mtime_ns, *rigs.stamps(project.root, name)))
        except dance.DanceError as exc:
            out.append(str(exc))
    if not (data["source"].get("dancer") or data["source"].get("handle")):
        out.append("The dancer is not credited yet")
    return out


def shown(project: Project, data: dict) -> list[str]:
    return data.get("rigs") or dance.settings(project)["rigs"]


# ---------- the preview ----------

def click_track(beats: int, bpm: float, seconds: float) -> np.ndarray:
    """A click on every beat, a higher one on the first of each eight."""
    out = np.zeros(round(seconds * RATE))
    t = np.arange(round(0.05 * RATE)) / RATE
    for b in range(beats):
        at = round(b * 60 / bpm * RATE)
        hit = 0.6 * np.sin(2 * np.pi * (1760 if b % 8 == 0 else 1100) * t) * np.exp(-t * 90)
        part = hit[:max(0, len(out) - at)]
        out[at:at + len(part)] += part
    return out


def preview(project: Project, short: Path, name: str = "") -> Path:
    """ref/preview.mp4: the reference with the tracked bones, retimed to the posting tempo, beside each character."""
    path, ref = short / f"dance{end_of(name)}.json", short / "ref"
    data = read(path)
    clip = dance.find_video(ref, data.get("video", ""))
    movie = dance.steady(clip, ref)
    try:
        track = json.loads(dance.track_file(ref, data).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise dance.DanceError("the tracking is gone; run the dance again") from exc
    arr, _ = dance.filled(track, data["loop"])
    fps, count, (vw, vh) = track["fps"], len(arr), track["size"]
    bpm, beats = data.get("post_bpm") or data["ref_bpm"], data["beats"]
    rounds = 2 if data["loop"] and 2 * beats * 60 / bpm <= LONGEST_S else 1
    total = max(1, round(rounds * beats * 60 / bpm * FPS))
    known = [rigs.load(project.root, r) for r in shown(project, data)]
    ctx = rigs.lone_context(project, short)
    k = HIGH / vh
    wide = round(vw * k)
    panels = [rig["size"][0] * ZOOM for rig in known]
    size = (wide + sum(panels) + 1) // 2 * 2, HIGH
    out, part = ref / f"preview{end_of(name)}.mp4", ref / f"preview{end_of(name)}.part.mp4"
    with tempfile.TemporaryDirectory(prefix="kpstudio-dance-") as tmp:
        folder = Path(tmp)
        dance.ffmpeg("ffmpeg", "-i", str(movie), "-vf", f"scale={wide}:{HIGH}", "-fps_mode", "passthrough", "-q:v", "4", str(folder / "%05d.jpg"))
        write_wav(folder / "click.wav", click_track(rounds * beats, bpm, total / FPS), "click")
        coder = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r", str(FPS),
                                  "-i", "-", "-i", str(folder / "click.wav"), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                                  "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(part)],
                                 stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert coder.stdin
        try:
            for i in range(total):                                       # one frame at a time, nothing is kept
                b = i / FPS * bpm / 60
                at = round((data["ref_start_s"] + b % beats * 60 / data["ref_bpm"]) * fps)
                at = at % count if data["loop"] else min(at, count - 1)
                im = Image.new("RGB", size, BACK)
                source = folder / f"{at + 1:05d}.jpg"
                if source.is_file():
                    with Image.open(source) as pic:
                        im.paste(pic, (0, 0))
                d = ImageDraw.Draw(im)
                for m, n in dance.BONES:
                    d.line((*(arr[at, m, :2] * k), *(arr[at, n, :2] * k)), fill=(255, 60, 60), width=3)
                x = wide
                for rig, panel in zip(known, panels):
                    _, pose = rigs.pose_at(project.root, path, rig["name"], b)
                    him = rigs.picture(ctx, rig, pose, i / FPS)
                    him = him.resize((him.width * ZOOM, him.height * ZOOM), Image.Resampling.NEAREST)
                    im.paste(him, (x, HIGH - him.height - 24), him)
                    x += panel
                d.rectangle((wide + 8, 8, wide + 34, 34), fill=GOLD if b % 1 < 0.3 else BACK, outline=INK)
                d.text((wide + 42, 15), f"beat {int(b) % beats + 1} of {beats}", fill=INK)
                coder.stdin.write(im.tobytes())
        except OSError:
            pass                                                         # ffmpeg stopped; its message is below
        problem = coder.communicate()[1]
    if coder.returncode:
        part.unlink(missing_ok=True)
        raise dance.DanceError(f"the preview could not be made: {problem.decode(errors='replace').strip()[-200:]}")
    from kpstudio.encode import swap_into
    if not swap_into(part, out):
        part.unlink(missing_ok=True)
        raise dance.DanceError(f"{out.name} is open in another program; close it and make the preview again")
    (ref / f"preview{end_of(name)}.json").write_text(json.dumps({"of": dance.fingerprint(data)}), encoding="utf-8")
    return out


def current(short: Path, name: str, data: dict) -> bool:
    """The preview shows the dance as it is now."""
    ref = short / "ref"
    try:
        return (ref / f"preview{end_of(name)}.mp4").is_file() and \
            json.loads((ref / f"preview{end_of(name)}.json").read_text(encoding="utf-8"))["of"] == dance.fingerprint(data)
    except (OSError, ValueError, KeyError, TypeError):
        return False


# ---------- actions ----------

def _open(project: Project, ref: str, name: str):
    from kpstudio import shorts
    if name and shorts.slugify(name) != name:
        raise dance.DanceError("a dance name has small letters, numbers and dashes")
    short = shorts.resolve(project, ref)
    path = short.folder / f"dance{end_of(name)}.json"
    return short, path, read(path)


def make_preview(project: Project, ref: str, name: str = ""):
    from kpstudio.make import Report, rel
    short, path, data = _open(project, ref, name)
    out = preview(project, short.folder, name)
    return Report(lines=[*(f"WARN {n}" for n in notes(project, path, data)), f"wrote {rel(project, out)}"])


def approve(project: Project, ref: str, name: str = "", seen: str = ""):
    """seen: fingerprint of the dance the page showed; another one now means it changed meanwhile."""
    from kpstudio.make import Report
    short, path, data = _open(project, ref, name)
    if not current(short.folder, name, data):
        return Report().fail(f"{path.name} changed after its preview was made; make the preview again and watch it first")
    if seen and seen != dance.fingerprint(data):
        return Report().fail(f"{path.name} changed after this page was opened; reload and watch it again")
    dance.save(path, {**data, "approved": dance.fingerprint(data)})
    return Report(lines=[f"{short.slug}: {path.name} approved"])


def reopen(project: Project, ref: str, name: str = ""):
    from kpstudio.make import Report
    short, path, data = _open(project, ref, name)
    dance.save(path, {**data, "approved": ""})
    return Report(lines=[f"{short.slug}: {path.name} is back in the list to check"])


# ---------- the To check tab ----------

@dataclass(frozen=True)
class Item:
    """One dance as the page shows it. data is empty while there is only a video."""
    short: object
    name: str = ""
    data: dict = field(default_factory=dict)
    problem: str = ""
    videos: list[str] = field(default_factory=list)
    people: int = 0                              # 0: nobody looked for them yet
    person: int = 0
    notes: list[str] = field(default_factory=list)
    preview_ok: bool = False
    approved: bool = False
    print: str = ""
    media: dict = field(default_factory=dict)    # preview, sheet, people: address of the file, with its time
    nudges: list[tuple[str, float]] = field(default_factory=list)
    rigs: list[str] = field(default_factory=list)    # every character there is
    weak: bool = False                           # the local tracking had trouble, so DWPose is offered
    seconds: float = 0

    @property
    def file(self) -> str:
        return f"dance{end_of(self.name)}.json"


def media_file(short: Path, file: str) -> Path | None:
    """A picture or preview in ref/ the page may show. The reference video itself is not served."""
    import re
    path = short / "ref" / file
    return path if re.fullmatch(r"people\.png|sheet(-[a-z0-9-]+)?\.png|preview(-[a-z0-9-]+)?\.mp4", file) and path.is_file() else None


def nudges(data: dict) -> list[tuple[str, float]]:
    """Other places for beat 1. In a loop, a time before 0 is one from the end of the round."""
    beat, out = 60 / data["ref_bpm"], []
    for label, by in (("Half a beat earlier", -beat / 2), ("A little earlier", -0.05), ("A little later", 0.05), ("Half a beat later", beat / 2)):
        at = data["ref_start_s"] + by
        out.append((label, round(at % (data["beats"] * beat) if data["loop"] else max(0, at), 3)))
    return out


def trouble(path: Path) -> tuple[bool, float]:
    """(the tracking lost the dancer or is unsure, seconds of video) from a file of tracked points."""
    try:
        track = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, 0.0
    try:
        arr, good = dance.filled(track)
        return track["lost_s"] is not None or not dance.quality(arr, good, track["fps"])[0], len(arr) / track["fps"]
    except dance.DanceError:                                               # hardly found at all
        return True, len(track["points"]) / track["fps"]
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        return False, 0.0


def takes_video(short) -> bool:
    """Not for a short whose dance is a file of the older tool."""
    return all("is not a dance made by" not in _problem(p) for p in dance.files(short.folder))


def _problem(path: Path) -> str:
    try:
        read(path)
        return ""
    except dance.DanceError as exc:
        return str(exc)


def items(project: Project, short) -> list[Item]:
    """The dances of a short, or its video when there is none yet. Files of the older tool are left out."""
    ref, known = short.folder / "ref", rigs.names(project.root)
    videos, paths = [p.name for p in dance.videos(ref)], dance.files(short.folder)
    people = person = 0
    try:
        found = json.loads((ref / "people.json").read_text(encoding="utf-8"))
        people = len(found["boxes"]) if found.get("key", [""])[0] in videos else 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass

    def media(name: str) -> dict:
        out = {}
        for key, file in (("people", "people.png"), ("sheet", f"sheet{end_of(name)}.png"), ("preview", f"preview{end_of(name)}.mp4")):
            path = media_file(short.folder, file)
            if path:
                out[key] = f"/dance/media/{short.series}/{short.slug}/{file}?v={path.stat().st_mtime_ns}"
        return out
    if not paths:
        if not videos:
            return []
        weak, seconds = False, 0.0
        if people:
            tracked = sorted((p for p in ref.glob("track-*.json") if p.stem[6:].isdigit()), key=lambda p: p.stat().st_mtime)
            if tracked and int(tracked[-1].stem[6:]) <= people:
                person = int(tracked[-1].stem[6:])
                weak, seconds = trouble(tracked[-1])
        return [Item(short, videos=videos, people=people, person=person, media={k: v for k, v in media("").items() if k == "people"}, rigs=known,
                     weak=weak, seconds=seconds)]
    out = []
    for path in paths:
        name = path.stem[6:]
        try:
            data = read(path)
        except dance.DanceError as exc:
            if "cannot be read" in str(exc):
                out.append(Item(short, name, problem=str(exc)))
            continue
        try:
            out.append(Item(short, name, data, "", videos, people, data["person"], notes(project, path, data), current(short.folder, name, data),
                            approved(data), dance.fingerprint(data), media(name), nudges(data), known,
                            not data.get("tracking", {}).get("ok", True), trouble(dance.track_file(ref, data))[1]))
        except (KeyError, TypeError, IndexError, ValueError, ZeroDivisionError) as exc:      # edited by hand and broken
            out.append(Item(short, name, problem=f"{path.name} has an error: {type(exc).__name__}: {exc}"))
    return out
