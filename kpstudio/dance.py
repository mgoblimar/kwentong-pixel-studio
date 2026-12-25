"""A dance from a reference video, saved as movement that belongs to no character (docs/dance.md).

The video goes in the short's ref/ folder, which stays out of git and exports. dance_track.py follows the
chosen dancer in its own environment; this module finds the beat, turns the points into movement in body
lengths, and writes the short's dance.json with the credit. rigs.py puts the movement on a character."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Callable

import numpy as np

from kpstudio.config import Project, ProjectError

FORMAT = 2                                       # 1: the first Tikbalang-only file of 18-dance-1, never overwritten
DEFAULTS = {"env": ".venv-pose", "model": ".venv-pose/models/pose_landmarker_heavy.task", "rigs": ["tikbalang"],
            "tempo_warn": 0.15}
PER_BEAT = 8
VIDEOS = (".mp4", ".mov", ".webm", ".mkv", ".gif")
CREDIT = ("dancer", "handle", "link", "choreographer", "uploader", "asked")
EARS, SHOULDER, ELBOW, WRIST, HIP, KNEE, ANKLE = (7, 8), (11, 12), (13, 14), (15, 16), (23, 24), (25, 26), (27, 28)
BODY = [i for pair in (SHOULDER, ELBOW, WRIST, HIP, KNEE, ANKLE) for i in pair]
BONES = [SHOULDER, HIP, *[(a[s], b[s]) for a, b in ((SHOULDER, HIP), (SHOULDER, ELBOW), (ELBOW, WRIST), (HIP, KNEE), (KNEE, ANKLE))
                          for s in (0, 1)]]
THIGH = 0.511                                    # one leg bone, as a share of the leg; a little over half, so knees never lock

Tracker = Callable[..., None]


class DanceError(ProjectError):
    """The reference video cannot be used as it is; the message says what to do."""


def settings(project: Project) -> dict:
    return {**DEFAULTS, **project.settings.get("dance", {})}


# ---------- dance files and their credit ----------

def files(folder: Path) -> list[Path]:
    return sorted(folder.glob("dance*.json"))


def credit_line(folder: Path) -> str:
    """The post.md line for the dances of a short; empty without one. Names come from the files only."""
    parts = []
    for path in files(folder):
        try:
            source = json.loads(path.read_text(encoding="utf-8")).get("source") or {}
        except (OSError, ValueError, AttributeError):
            source = {}
        who = " ".join(v for v in (source.get("dancer", ""), source.get("handle", "")) if v)
        text = f"dance by {who}" if who else "TODO, dancer not known"
        if source.get("choreographer"):
            text += f", choreography by {source['choreographer']}"
        if source.get("link"):
            text += f" ({source['link']})"
        if text not in parts:
            parts.append(text)
    return "**Dance credit:** " + "; ".join(parts) if parts else ""


# ---------- tracking ----------

def find_video(ref: Path, name: str = "") -> Path:
    made = ("from_gif", "preview")
    found = [p for p in sorted(ref.glob("*")) if p.suffix.lower() in VIDEOS and p.stem not in made] if ref.is_dir() else []
    if name:
        found = [p for p in found if p.name == Path(name).name]
    if len(found) == 1:
        return found[0]
    if found:
        raise DanceError("more than one video in ref/, add --video with one of: " + ", ".join(p.name for p in found))
    raise DanceError(f"no video {name or 'yet'}: save it in {ref}")


def steady(video: Path, ref: Path) -> Path:
    """A GIF as a video with an even frame rate; anything else as it is."""
    out = ref / "from_gif.mp4"
    if video.suffix.lower() != ".gif":
        return video
    if out.is_file() and out.stat().st_mtime >= video.stat().st_mtime:
        return out
    info = json.loads(ffmpeg("ffprobe", "-count_packets", "-show_entries", "stream=nb_read_packets,duration", "-of", "json", str(video)))
    stream = info["streams"][0]
    rate = int(stream["nb_read_packets"]) / float(stream["duration"])
    ffmpeg("ffmpeg", "-y", "-i", str(video), "-vf", f"setpts=N/{rate:.4f}/TB,scale=trunc(iw/2)*2:trunc(ih/2)*2", "-r", f"{rate:.4f}",
           "-crf", "12", "-pix_fmt", "yuv420p", str(out))
    return out


def ffmpeg(program: str, *args: str) -> bytes:
    done = subprocess.run([program, "-v", "error", *args], capture_output=True)
    if done.returncode:
        raise DanceError(f"{program} failed: {done.stderr.decode(errors='replace').strip()[-200:]}")
    return done.stdout


def run_tracker(project: Project, *args: str) -> None:
    cfg = settings(project)
    env, model = project.root / cfg["env"], project.root / cfg["model"]
    python = next((p for p in (env / "Scripts/python.exe", env / "bin/python") if p.is_file()), None)
    if not python or not model.is_file():
        raise DanceError(f"the pose environment is not set up ({cfg['env']}); see docs/dance.md in the studio")
    done = subprocess.run([str(python), str(Path(__file__).with_name("dance_track.py")), args[0], str(model), *args[1:]],
                          capture_output=True, text=True, errors="replace")
    if done.returncode:
        last = done.stderr.strip().splitlines() or ["no message"]
        raise DanceError(f"tracking failed: {last[-1]}")


def cached(path: Path, key: list, make: Callable[[], None]) -> dict:
    """The JSON file that make() writes to path, reused while key stays the same."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("key") == key:
            return data
    except (OSError, ValueError, AttributeError):
        pass
    make()
    data = {"key": key, **json.loads(path.read_text(encoding="utf-8"))}
    path.write_text(json.dumps(data), encoding="utf-8")
    return data


# ---------- from points to movement ----------

def filled(data: dict, loop: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """(frames x 33 x 4 without gaps and lightly smoothed, which frames had the dancer)."""
    points = data["points"]
    good = np.array([p is not None for p in points])
    if good.mean() < 0.3:
        raise DanceError(f"the dancer was found in only {good.mean():.0%} of the frames")
    arr, idx = np.zeros((len(points), 33, 4)), np.arange(len(points))
    for i in idx[good]:
        arr[i] = points[i]
    for j in range(33):
        ok = good & (arr[:, j, 3] > 0.3)
        ok = ok if ok.sum() > 3 else good
        for k in range(3):
            arr[:, j, k] = np.interp(idx, idx[ok], arr[ok, j, k])
    soft = max(0.3, 0.045 * data["fps"])
    reach = math.ceil(2 * soft)
    kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) / soft) ** 2)
    kernel /= kernel.sum()
    pad = np.pad(arr[:, :, :3], ((reach, reach), (0, 0), (0, 0)), mode="wrap" if loop else "edge")
    arr[:, :, :3] = sum(w * pad[i:i + len(arr)] for i, w in enumerate(kernel))
    return arr, good


def around(values: np.ndarray, reach: int, loop: bool, fn) -> np.ndarray:
    pad = np.pad(values, reach, mode="wrap" if loop else "edge")
    return np.array([fn(pad[i:i + 2 * reach + 1]) for i in range(len(values))])


def movement(arr: np.ndarray, fps: float, mirror: bool = False, loop: bool = False) -> dict:
    """The dance in body lengths, one value per frame. right and left are sides of the picture.

    hip: sideways from the feet's usual place, and height over the floor (legs). lean: hips to chest (torsos).
    hand: from the chest (arms). depth: hand against the shoulders, below 0 toward us (arms). foot: sideways and
    lift (legs). bend and knee: which way and how far the joint sticks out, -1 to 1."""
    xy, z = arr[:, :, :2].copy(), arr[:, :, 2]
    if mirror:
        xy[:, :, 0] *= -1
    mid = lambda pair: (xy[:, pair[0]] + xy[:, pair[1]]) / 2
    long = lambda a, b: np.linalg.norm(a - b, axis=1)
    side_len = lambda a, b, c: max(1e-6, np.percentile([long(xy[:, a[s]], xy[:, b[s]]) + long(xy[:, b[s]], xy[:, c[s]]) for s in (0, 1)], 90))
    hips, chest = mid(HIP), mid(SHOULDER)
    first = 0 if np.median(xy[:, HIP[0], 0] - xy[:, HIP[1], 0]) > 0 else 1      # fixed for the whole clip, so legs may cross
    leg, arm, torso = side_len(HIP, KNEE, ANKLE), side_len(SHOULDER, ELBOW, WRIST), max(1e-6, np.percentile(long(hips, chest), 90))
    n = len(xy)
    low = np.maximum(xy[:, ANKLE[0], 1], xy[:, ANKLE[1], 1])
    floor = around(low, min(n - 1, round(0.3 * fps)), loop, lambda v: np.percentile(v, 75))
    home = around(mid(ANKLE)[:, 0], min(n - 1, round(fps)), loop, np.mean)      # the character dances on the spot
    ears = mid(EARS) - chest
    out = {"hip": np.stack([(hips[:, 0] - home) / leg, (floor - hips[:, 1]) / leg], 1), "lean": (chest - hips) / torso,
           "tilt": np.clip(-np.degrees(np.arctan2(ears[:, 0], -ears[:, 1])) * 0.6, -16, 16)}
    for name, s, way in (("right", first, 1), ("left", 1 - first, -1)):
        sh, el, wr, hp, kn, an = (xy[:, pair[s]] for pair in (SHOULDER, ELBOW, WRIST, HIP, KNEE, ANKLE))
        d, v = wr - sh, el - sh
        bend = (v[:, 1] * d[:, 0] - v[:, 0] * d[:, 1]) / np.maximum(1e-6, np.linalg.norm(d, axis=1)) / (arm / 2)
        line = an - hp
        dist = np.maximum(1e-6, np.linalg.norm(line, axis=1))
        off = kn - (hp + an) / 2
        most = np.sqrt(np.maximum(0.008, THIGH ** 2 - (dist / leg / 2) ** 2))
        knee = (off[:, 0] * line[:, 1] - off[:, 1] * line[:, 0]) / dist / leg / most * way
        out[name] = {"hand": (wr - chest) / arm, "bend": np.clip(2 * bend, -1, 1),
                     "depth": (z[:, WRIST[s]] - (z[:, SHOULDER[0]] + z[:, SHOULDER[1]]) / 2) / arm,
                     "foot": np.stack([(an[:, 0] - home) / leg, np.maximum(0, floor - an[:, 1]) / leg], 1),
                     "knee": np.clip(knee, -1, 1), "sure": np.minimum(arr[:, WRIST[s], 3], arr[:, ANKLE[s], 3])}
    return out


def sample(move: dict, fps: float, start: float, bpm: float, beats: int, loop: bool) -> list[dict]:
    """PER_BEAT samples for each beat, the first moment of the beat after the last one included."""
    n = len(move["tilt"])
    at = (start + np.arange(beats * PER_BEAT + 1) / PER_BEAT * 60 / bpm) * fps
    at = at % n if loop else np.clip(at, 0, n - 1)
    a, u = at.astype(int), at % 1
    b = (a + 1) % n if loop else np.minimum(a + 1, n - 1)

    def pick(v):
        if isinstance(v, dict):
            return {k: pick(x) for k, x in v.items()}
        w = u[:, None] if v.ndim == 2 else u
        return np.round(v[a] * (1 - w) + v[b] * w, 3)

    def one(v, i):
        return {k: one(x, i) for k, x in v.items()} if isinstance(v, dict) else v[i].tolist()
    picked = pick(move)
    return [one(picked, i) for i in range(len(at))]


def quality(arr: np.ndarray, good: np.ndarray, fps: float) -> tuple[bool, str]:
    size = max(1e-6, np.percentile(np.ptp(arr[:, BODY, 1], axis=1), 90))
    jump = np.linalg.norm(np.diff(arr[:, BODY, :2], axis=0), axis=2) * fps / size      # body heights per second
    weak, wild = float((arr[good][:, BODY, 3] < 0.5).mean()), float((jump > 6).any(axis=1).mean())
    ok = good.mean() >= 0.95 and weak <= 0.15 and wild <= 0.05
    text = f"found in {good.mean():.0%} of {len(good)} frames, {weak:.0%} of the joints unsure, {wild:.0%} of the frames jump"
    return ok, text


# ---------- the beat ----------

def rhythm(times: np.ndarray, strength: np.ndarray, tries: np.ndarray, prior: bool = False) -> list[tuple[float, float, float]]:
    """[(score, bpm, second of the first beat)], best first; neighbours of a better one are left out."""
    strength = strength - strength.mean()
    found = []
    for bpm in tries:
        c = (strength * np.exp(-2j * np.pi * times * bpm / 60)).sum()
        near = math.exp(-0.5 * (math.log2(bpm / 128) / 1.0) ** 2) if prior else 1          # near dance tempo when two fit
        found.append((abs(c) * near, float(bpm), float((-np.angle(c) / (2 * np.pi) % 1) * 60 / bpm)))
    best: list[tuple[float, float, float]] = []
    for item in sorted(found, reverse=True):
        if all(abs(item[1] - b[1]) > 8 for b in best):
            best.append(item)
    return best


def from_sound(video: Path, bpm: float | None = None) -> tuple[float, float, list[float]] | None:
    """(bpm, beat 1, other tempos that fit nearly as well) from the audio track, None without a usable one."""
    rate, hop, win = 22050, 256, 1024
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-t", "60", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"],
                         capture_output=True).stdout
    sig = np.frombuffer(raw[:len(raw) // 4 * 4], np.float32)
    if len(sig) < rate * 3 or np.abs(sig).max() < 1e-3:
        return None
    n, shape = (len(sig) - win) // hop, np.hanning(win)
    onset, last = np.zeros(n), None
    for i in range(n):
        spec = np.log1p(50 * np.abs(np.fft.rfft(sig[i * hop:i * hop + win] * shape)))
        onset[i], last = 0 if last is None else np.maximum(0, spec - last).sum(), spec
    times = (np.arange(n) * hop + win / 2) / rate
    best = rhythm(times, onset, np.array([bpm]) if bpm else np.arange(80, 200, 0.25), prior=True)
    return best[0][1], best[0][2], [b[1] for b in best[1:4] if b[0] > 0.75 * best[0][0]]


def from_motion(arr: np.ndarray, fps: float, bpm: float | None = None) -> list[tuple[float, float, float]]:
    """Tempos that fit the movement. Dancers slow down on the beat, so that is where beat 1 is put."""
    limbs = arr[:, [i for pair in (ELBOW, WRIST, KNEE, ANKLE) for i in pair], :2] - arr[:, HIP, :2].mean(1)[:, None]
    speed = np.linalg.norm(np.diff(limbs, axis=0), axis=2).sum(1)
    return rhythm((np.arange(len(speed)) + 0.5) / fps, -speed, np.array([bpm]) if bpm else np.arange(60, 200, 0.5))


def ask_tempo(arr: np.ndarray, fps: float, gif: bool) -> str:
    """What to answer when nothing gives the tempo: the best guesses with half and double."""
    top = from_motion(arr, fps)[0][1]
    options = [b for b in (top / 2, top, top * 2) if 60 <= b <= 220]
    length = len(arr) / fps
    text = "the tempo is needed. The movement fits " + " or ".join(f"{b:.0f}" for b in options) + " BPM."
    if gif:
        text += (f" If the clip loops ({length:.2f} s), count the beats in one round and use --counts; it would be about "
                 + " or ".join(str(max(1, round(length * b / 60))) for b in options) + ". Otherwise")
    return text + " use --bpm"


# ---------- the command ----------

def old_file(path: Path) -> dict:
    """What a new run keeps from the file it replaces: the credit and the overrides made by hand."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise DanceError(f"{path.name} is not valid JSON ({exc}); fix or move it first") from exc
    if data.get("format") != FORMAT:
        raise DanceError(f"{path.name} was made by the older tools/dance_ref.py and is left alone; add --name to write dance-<name>.json")
    return data


def write_file(path: Path, data: dict) -> None:
    head = json.dumps({k: v for k, v in data.items() if k != "samples"}, indent=1, ensure_ascii=False)
    rows = ",\n".join("  " + json.dumps(s, separators=(",", ":")) for s in data["samples"])
    path.write_text(f'{head[:-2]},\n "samples": [\n{rows}\n ]\n}}\n', encoding="utf-8", newline="\n")


def extract(project: Project, ref: str, name: str = "", video: str = "", person: int = 0, bpm: float = 0, start: float | None = None,
            counts: int = 0, beats: int = 32, post_bpm: float = 0, mirror: bool = False, rigs: str = "", bold: float = 0,
            credit: dict | None = None, tracker: Tracker = run_tracker):
    """Reference video to dance.json and ref/sheet.png. Stops with a question when several people dance or no tempo is known."""
    from kpstudio import rigs as rigging, shorts      # both import make, which imports this module through post
    from kpstudio.make import Report, rel
    if name and shorts.slugify(name) != name:
        raise DanceError("--name takes small letters, numbers and dashes")
    if min(bpm, counts, post_bpm, person, bold) < 0 or beats < 1 or (start or 0) < 0:
        raise DanceError("numbers must be above 0")
    short, report, cfg = shorts.resolve(project, ref), Report(), settings(project)
    end = f"-{name}" if name else ""
    dest, folder = short.folder / f"dance{end}.json", short.folder / "ref"
    old = old_file(dest)
    clip = find_video(folder, video)
    names = [r for r in (rigs.replace(",", " ").split() or cfg["rigs"])]
    known = {r: rigging.load(project.root, r) for r in names}      # a wrong name fails before the slow part
    movie = steady(clip, folder)

    # who dances
    stamp = [clip.name, clip.stat().st_mtime]
    found = cached(folder / "people.json", stamp, lambda: tracker(project, "people", str(movie), str(folder / "people.json"), str(folder / "people.png")))
    boxes = found["boxes"]
    if not boxes:
        raise DanceError("nobody was found in the video; the whole body has to be in the picture")
    if len(boxes) > 1 and not person:
        return report.fail(f"{len(boxes)} people found: look at {rel(project, folder / 'people.png')} and run again with --person 1 to {len(boxes)}")
    person = person or 1
    if person > len(boxes):
        raise DanceError(f"there is no person {person}; {len(boxes)} found, see {rel(project, folder / 'people.png')}")
    points = folder / f"track-{person}.json"
    data = cached(points, [*stamp, person, boxes[person - 1]], lambda: tracker(
        project, "track", str(movie), str(points), str(found["frame"]), ",".join(map(str, boxes[person - 1]))))
    if data["lost_s"] is not None and len(boxes) > 1:
        return report.fail(f"person {person} is lost at {data['lost_s']} s, maybe behind somebody else: cut the clip there, or choose another person")

    # when: tempo and beat 1
    loop = counts > 0
    arr, good = filled(data, loop)
    fps, length = data["fps"], len(arr) / data["fps"]
    ok, text = quality(arr, good, fps)
    report.add(f"{clip.name}, person {person} of {len(boxes)}: {text}")
    if not ok:
        report.add("WARN tracking looks weak: check the sheet. DWPose on Modal is a fallback, only after the owner says yes")
    given = bool((bpm or counts) and start is not None)
    if loop:
        bpm, beats = counts * 60 / length, counts
    sound = None if given else from_sound(movie, bpm or None)
    if not bpm:
        if not sound:
            return report.fail(ask_tempo(arr, fps, clip.suffix.lower() == ".gif"))
        bpm = sound[0]
        if sound[2]:
            report.add(f"WARN the tempo is not clear from the sound: {bpm:.4g} fits best, but so could "
                       + ", ".join(f"{b:.4g}" for b in sound[2]) + "; check it and give --bpm")
    if start is None:
        start = sound[1] if sound else from_motion(arr, fps, bpm)[0][2]
    if not loop:
        fits = int((length - start) * bpm / 60 + 0.05)
        if fits < 1:
            raise DanceError("no whole beat is left after the start")
        if fits < beats:
            report.add(f"the video holds {fits} beats from there ({beats} asked for)")
        beats = min(beats, fits)
    report.add(f"{beats} beats at {bpm:.4g} BPM, beat 1 at {start:.2f} s"
               + ("" if given else "; GUESSED, compare the poses in the sheet and give --start (and --bpm or --counts)"))
    if post_bpm or old.get("post_bpm"):
        post_bpm = post_bpm or old["post_bpm"]
        report.add(f"posted at {post_bpm:.4g} BPM: 8 beats are {480 / post_bpm:.2f} s, the dance {beats * 60 / post_bpm:.2f} s")
        if abs(post_bpm / bpm - 1) > cfg["tempo_warn"]:
            report.add(f"WARN that is {post_bpm / bpm - 1:+.0%} against the reference; the dance will look {'rushed' if post_bpm > bpm else 'slow'}")

    # the file
    source = {**dict.fromkeys(CREDIT, ""), **old.get("source", {}), **{k: v for k, v in (credit or {}).items() if v}}
    result = {"format": FORMAT, "beats": beats, "per_beat": PER_BEAT, "loop": loop, "confirmed": given, "ref_bpm": round(bpm, 3),
              "ref_start_s": round(start, 3), "post_bpm": post_bpm or None, "person": person, "mirror": mirror,
              "bold": bold or old.get("bold"), "source": source, "overrides": old.get("overrides", []),
              "samples": sample(movement(arr, fps, mirror, loop), fps, start, bpm, beats, loop)}
    write_file(dest, result)
    rigging.forget()
    for rig in known.values():
        report.add(rigging.describe(rig, result))
    picture = folder / f"sheet{end}.png"
    rigging.sheet(project, short.folder, movie, arr[:, :, :2], fps, result, list(known.values()), picture)
    report.add(f"wrote {rel(project, dest)}; check {rel(project, picture)}")
    if not (source["dancer"] or source["handle"]):
        report.add("WARN no credit yet: add --dancer or --handle, and --link")
    return report
