"""Puts a dance (dance.json) on a character. A rig is assets/rigs/<name>.json: its measurements in native pixels
and how it is drawn: "person" (head and torso from pictures, arms and legs drawn here; a skirt or gown is part of the
torso and follows the legs), "sprite" (a body without limbs to move: it bounces, leans and nods) or "python" (a
draw(ctx, pose, t) in a .py file beside it). "like" takes over everything of another rig that is not given.
Characters face right; near is their arm and leg on the right.

In a short's effects.py:
    rigs.draw(ctx, canvas, "kuya", ctx.scene.folder / "dance.json", beat, x, feet)

Rules keep small pixel art readable: the head is always on top and hands stay out of the face, an arm changes between
in front of and behind the body only while the hand is clear of it, and hands and feet keep a gap."""

from __future__ import annotations

import importlib.util
import json
import math
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from kpstudio import dance
from kpstudio.config import Project
from kpstudio.draw import lerp, paste

FOLDER = "assets/rigs"
INK = (24, 20, 37, 255)
DEFAULTS = {"bold": 1.6, "size": [96, 96], "at": [43, 86], "hands_gap": 6, "feet_gap": 10, "stiff": False, "body_radius": 4,
            "low": 0.45, "shoulders": 0, "legs": True}
SPRITE = {"bounce": 3, "lean": 3, "sway": 3, "nod": 0, "hop": 8, "face": 0, "head": None, "back": None}
NEEDED = {"person": ("leg", "arm", "chest", "neck", "face", "head", "body", "colors"), "python": ("leg", "arm", "chest", "neck", "face"),
          "sprite": ("image", "foot", "give")}
POINTS = ("hip", "chest", "neck", "near", "far", "nfoot", "ffoot")
EASE = 2                                         # samples an override takes to come and go


# ---------- rigs ----------

def names(root: Path) -> list[str]:
    return sorted(p.stem for p in (root / FOLDER).glob("*.json"))


def _read(root: Path, name: str) -> tuple[dict, list[Path]]:
    """The rig with what it takes from the one it is like, and the files it came from."""
    path = root / FOLDER / f"{name}.json"
    if not path.is_file() or path.parent != root / FOLDER:
        known = ", ".join(names(root)) or "none"
        raise dance.DanceError(f"no rig '{name}' in {FOLDER}/ (there are: {known})")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise dance.DanceError(f"{FOLDER}/{path.name} is not valid JSON: {exc}") from exc
    if "like" not in raw:
        return raw, [path]
    base: dict = json.loads((root / FOLDER / f"{raw['like']}.json").read_text(encoding="utf-8")) if raw["like"] in names(root) else {"like": ""}
    if "like" in base:
        raise dance.DanceError(f"{FOLDER}/{path.name}: like names a rig that is not like another one")
    return {**base, **raw, "colors": {**base.get("colors", {}), **raw.get("colors", {})}}, [path, root / FOLDER / f"{raw['like']}.json"]


def stamps(root: Path, name: str) -> tuple:
    """Changes when the rig, or the one it is like, is edited."""
    try:
        return tuple(p.stat().st_mtime_ns for p in _read(root, name)[1])
    except dance.DanceError:
        return ()


def load(root: Path, name: str) -> dict:
    raw, files = _read(root, name)
    kind = raw.get("type")
    if kind not in NEEDED:
        raise dance.DanceError(f"{FOLDER}/{name}.json: type is {', '.join(NEEDED)}")
    missing = [k for k in NEEDED[kind] if k not in raw]
    if missing:
        raise dance.DanceError(f"{FOLDER}/{name}.json: missing {', '.join(missing)}")
    return {**DEFAULTS, **(SPRITE if kind == "sprite" else {}), **raw, "name": name, "path": files[0]}


@lru_cache(maxsize=16)
def _module(path: Path):
    spec = importlib.util.spec_from_file_location(f"kp_rig_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------- from movement to joints ----------

def pose(s: dict, rig: dict, bold: float) -> dict:
    """One sample as joints in the rig's own pixels; rig["at"] is the middle of the feet on the floor.
    bold: how much wider and higher than the person; people keep their limbs close, and that is a blob at 50 px."""
    (mid, floor), leg, arm = rig["at"], rig["leg"], rig["arm"]
    air = min(s["right"]["foot"][1], s["left"]["foot"][1])                     # both feet off the floor
    hip = mid + s["hip"][0] * leg * bold, floor - min(max(s["hip"][1], rig["low"]), 1.0 + air) * leg
    ux, uy = s["lean"]
    if rig["stiff"]:
        uy = -1.0
    p = {"hip": hip, "tilt": s["tilt"]}
    for key in ("chest", "neck"):
        ox, up = rig[key]
        p[key] = hip[0] + ox + up * ux, hip[1] + up * uy
    for side, hand, foot, way in (("right", "near", "nfoot", 1), ("left", "far", "ffoot", -1)):
        m, f = s[side], hand[0]
        far_out = math.hypot(*m["hand"])                                       # an arm toward the camera looks short; stretch it
        reach = arm * (0.8 + 0.2 * bold) * max(0.05, far_out) ** (1 / bold - 1)
        p[hand] = p["chest"][0] + way * rig["shoulders"] + m["hand"][0] * reach, p["chest"][1] + m["hand"][1] * reach
        lift = min(m["foot"][1] * bold, 0.75)
        lift = lift if lift * leg > 1.5 else 0
        p[foot] = mid + (m["foot"][0] * bold + 0.18 * (bold - 1) * way) * leg, floor - lift * leg
        p[f + "bend"], p[f + "depth"] = m["bend"], m["depth"]
        p[f + "open"] = min(1.0, max(-1.0, m["knee"] * bold, (bold - 1) * (0.5 + lift)))
    return p


def joint(a, b, one: float, two: float, side: float):
    """Elbow of a two-bone limb and the end it can reach. side: -1 to 1, which way and how far it sticks out."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    dist = max(0.5, math.hypot(dx, dy))
    if dist > one + two - 0.2:
        k = (one + two - 0.2) / dist
        dx, dy, dist = dx * k, dy * k, one + two - 0.2
        b = a[0] + dx, a[1] + dy
    along = (one ** 2 - two ** 2 + dist ** 2) / (2 * dist)
    out = side * math.sqrt(max(0.0, one ** 2 - along ** 2))
    return (a[0] + dx / dist * along - dy / dist * out, a[1] + dy / dist * along + dx / dist * out), b


def off_body(p: dict, hand: str) -> float:
    """Distance of a hand from the line between chest and hip."""
    (ax, ay), (bx, by), (x, y) = p["chest"], p["hip"], p[hand]
    dx, dy = bx - ax, by - ay
    u = min(1, max(0, ((x - ax) * dx + (y - ay) * dy) / max(1e-6, dx * dx + dy * dy)))
    return math.hypot(x - ax - dx * u, y - ay - dy * u)


def layers(poses: list[dict], rig: dict) -> None:
    """near_front and far_front for every pose. Where the hand is over the body the tracked depth decides, once for the
    whole stretch, so a change always falls on a moment when the hand is clear of the body."""
    for hand in ("near", "far"):
        over = [off_body(p, hand) < rig["body_radius"] + 2 for p in poses]
        i = 0
        while i < len(poses):
            j = i
            while j < len(poses) and over[j] == over[i]:
                j += 1
            part = poses[i:j]
            depth = sum(p[hand[0] + "depth"] for p in part) / len(part)
            for p in part:
                if rig["shoulders"]:                                           # seen from the front, both arms start in front
                    front = depth < 0.12 or not over[i]
                elif hand == "near":
                    front = depth < 0.12 or (not over[i] and p["near"][0] >= p["chest"][0])
                else:
                    front = depth < -0.12 if over[i] else p["far"][0] > p["chest"][0]
                p[hand + "_front"] = front
            i = j


def spread(p: dict, rig: dict) -> bool:
    """Hands apart and out of the face, feet apart. True when the face had to be protected."""
    (nx, ny), (fx, fy) = p["near"], p["far"]
    gap, dx, dy = rig["hands_gap"], nx - fx, ny - fy
    dist = math.hypot(dx, dy)
    if dist < gap:
        ux, uy = (dx / dist, dy / dist) if dist > 0.5 else (0.0, -1.0)
        push = (gap - dist) / 2
        p["near"], p["far"] = (nx + ux * push, ny + uy * push), (fx - ux * push, fy - uy * push)
    ox, oy, rx, ry = rig["face"]
    cx, cy, saved = p["neck"][0] + ox, p["neck"][1] + oy, False
    for hand in ("near", "far"):
        dx, dy = (p[hand][0] - cx) / rx, (p[hand][1] - cy) / ry
        dist = math.hypot(dx, dy)
        if dist < 1:
            dx, dy = (dx / dist, dy / dist) if dist > 0.05 else (0.0, 1.0)
            p[hand], saved = (cx + dx * rx, cy + dy * ry), True
    close = rig["feet_gap"] - (p["nfoot"][0] - p["ffoot"][0])
    if close > 0:
        p["nfoot"], p["ffoot"] = (p["nfoot"][0] + close / 2, p["nfoot"][1]), (p["ffoot"][0] - close / 2, p["ffoot"][1])
    return saved


def mix(a: dict, b: dict, u: float) -> dict:
    out = {}
    for key, v in a.items():
        w = b[key]
        if isinstance(v, bool):
            out[key] = v if u < 0.5 else w
        else:
            out[key] = tuple(lerp(i, j, u) for i, j in zip(v, w)) if isinstance(v, tuple) else lerp(v, w, u)
    return out


def override(poses: list[dict], items: list[dict], rig: dict, per_beat: int) -> None:
    """Fixes made by hand: {"beats": [first, last], "rig": "kuya", "set": {"near": [60, 40], "near_front": false}}. Beats
    count from 1 as in the sheet, "rig" may be left out, points are the rig's own pixels."""
    for item in items:
        if item.get("rig", rig["name"]) != rig["name"]:
            continue
        unknown = [k for k in item["set"] if k not in poses[0]]
        if unknown:
            raise dance.DanceError(f"override for beats {item['beats']}: no joint {', '.join(unknown)}; there are {', '.join(poses[0])}")
        fixed = {k: tuple(v) if isinstance(v, list) else v for k, v in item["set"].items()}
        first, last = ((b - 1) * per_beat for b in item["beats"])
        for i, p in enumerate(poses):
            away = max(first - i, i - last, 0)
            if away <= EASE:
                poses[i] = mix(p, {**p, **fixed}, 1 - away / (EASE + 1))


def beat_poses(data: dict, rig: dict, bold: float) -> list[dict]:
    """For a body without limbs to move, in its own pixels: down and air (squash and hop), lean and sway (sideways at the
    top and as a whole) and nod. Half of the bounce comes from the beat itself, so it shows when the dancer keeps level."""
    size, samples = bold / DEFAULTS["bold"], data["samples"]
    high = [s["hip"][1] for s in samples]
    lo, hi = np.percentile(high, [5, 95])
    cut = lambda v, most: float(min(most, max(-most, v)))
    out = []
    for i, s in enumerate(samples):
        hit = 0.5 + 0.5 * math.cos(2 * math.pi * i / data["per_beat"])
        low = cut(max(0.0, hi - s["hip"][1]) / (hi - lo), 1) if hi - lo > 0.03 else hit
        air = min(s["right"]["foot"][1], s["left"]["foot"][1])
        out.append({"down": rig["bounce"] * size * (low + hit) / 2, "air": min(1.0, air * 4) * rig["hop"] if air > 0.05 else 0.0,
                    "lean": cut(s["lean"][0] * 4 * size, 1.3) * rig["lean"], "sway": cut(s["hip"][0] * 5 * size, 1.3) * rig["sway"],
                    "nod": rig["nod"] * size * cut(0.7 * hit + s["tilt"] / 32, 1)})
    return out


def arrange(data: dict, rig: dict) -> tuple[list[dict], dict]:
    """(a pose for every sample, what the rules did)."""
    bold = data.get("bold") or rig["bold"]
    if rig["type"] == "sprite":
        poses = beat_poses(data, rig, bold)
        override(poses, data.get("overrides", []), rig, data["per_beat"])
        return poses, {"moved": 0.0, "faces": []}
    poses = [pose(s, rig, bold) for s in data["samples"]]
    layers(poses, rig)
    moved, faces = 0.0, set()
    for i, p in enumerate(poses):
        before = p["near"], p["far"]
        if spread(p, rig):
            faces.add(min(i // data["per_beat"], data["beats"] - 1) + 1)
        moved += sum(math.dist(a, b) for a, b in zip(before, (p["near"], p["far"]))) / 2
    override(poses, data.get("overrides", []), rig, data["per_beat"])
    return poses, {"moved": moved / len(poses) / rig["arm"], "faces": sorted(faces)}


def describe(rig: dict, data: dict) -> str:
    did = arrange(data, rig)[1]
    if rig["type"] == "sprite":
        return f"{rig['name']}: no arms or legs to move, so it bounces, leans and nods with the beat"
    face = f"; kept out of the face on beats {', '.join(map(str, did['faces']))}" if did["faces"] else ""
    return f"{rig['name']}: the rules moved the hands by {did['moved']:.0%} of an arm on average{face}"


# ---------- drawing ----------

def outline(im: Image.Image, color=INK) -> Image.Image:
    alpha = im.getchannel("A").point(lambda a: 255 if a else 0)
    ring = Image.new("RGBA", im.size, color)
    ring.putalpha(ImageChops.subtract(alpha.filter(ImageFilter.MaxFilter(3)), alpha))
    ring.alpha_composite(im)
    return ring


def blob(d: ImageDraw.ImageDraw, points, color) -> None:
    """A limb made of circles along [(x, y, radius), ...]."""
    for (x0, y0, r0), (x1, y1, r1) in zip(points, points[1:]):
        n = max(2, int(math.hypot(x1 - x0, y1 - y0) * 2))
        for i in range(n + 1):
            x, y, r = (lerp(a, b, i / n) for a, b in ((x0, x1), (y0, y1), (r0, r1)))
            d.ellipse((x - r, y - r, x + r, y + r), fill=color)


def leaned(im: Image.Image, pivot, dx: float) -> Image.Image:
    """Rows shifted sideways, none at the pivot row and dx at the top, so every pixel keeps its color and size."""
    out = Image.new("RGBA", im.size)
    for y in range(im.height):
        out.paste(im.crop((0, y, im.width, y + 1)), (round(dx * (pivot[1] - y) / max(1, pivot[1])), y))
    return out


def sampled(im: Image.Image, size, sx: np.ndarray, sy: np.ndarray) -> Image.Image:
    """A picture of that size whose pixel [y, x] is im's pixel (sx, sy); no colors are mixed."""
    src = np.asarray(im)
    sx, sy = np.floor(sx + 0.5).astype(int), np.floor(sy + 0.5).astype(int)
    inside = (sx >= 0) & (sx < im.width) & (sy >= 0) & (sy < im.height)
    out = np.zeros((size[1], size[0], 4), np.uint8)
    out[inside] = src[sy[inside], sx[inside]]
    return Image.fromarray(out)


def skirted(im: Image.Image, rig: dict, p: dict, dx: float) -> Image.Image:
    """The torso with its skirt, from the waist (the pivot) down. The hem trails toward the feet, gets shorter when the
    knees bend, and widens to the side of a leg that goes out or up, so a kick stays under it."""
    size, (px, py), floor = rig["size"], rig["body"]["pivot"], rig["at"][1]
    hx, hy = round(p["hip"][0]), round(p["hip"][1])
    long, leg = im.height - py, rig["leg"]
    air = floor - max(p["nfoot"][1], p["ffoot"][1])
    now = max(4, round(long * (floor - air - hy) / leg))
    y, x = np.mgrid[:size[1], :size[0]].astype(float)
    down = np.clip((y - hy) / (now - 1), 0, None)
    trail = ((p["nfoot"][0] + p["ffoot"][0]) / 2 - hx) * long / leg
    off = x - hx - np.where(y >= hy, trail * down ** 1.5, np.round(dx * (hy - y) / max(1, py)))
    hem = np.flatnonzero(np.asarray(im)[-min(4, long):, :, 3].any(0))
    for foot, way, half in (("nfoot", 1, hem[-1] - px), ("ffoot", -1, px - hem[0])):
        out = way * (p[foot][0] - hx) * long / leg + 3 - half
        wide = min(half * 0.5, max(0.0, out, 0.35 * (floor - air - p[foot][1])))
        off = np.where((off * way > 0) & (y >= hy), off * half / (half + wide * np.minimum(down, 1)), off)
    out = np.array(sampled(im, size, px + off, np.where(y >= hy, py + down * (long - 1), py + y - hy)))
    full = np.pad(out[..., 3] > 0, 1)
    inner = full[:-2, 1:-1] & full[2:, 1:-1] & full[1:-1, :-2] & full[1:-1, 2:]
    out[(out[..., 3] > 0) & ~inner & (y > hy)] = INK                          # moving pixels breaks a thin outline
    return Image.fromarray(out)


def sprite(ctx, rig: dict, p: dict) -> Image.Image:
    """The character's own picture. Rows above give move, the rows in it take up the difference, the rest stands still."""
    size, (ax, ay), im = rig["size"], rig["at"], ctx.img(rig["image"])
    top, end = rig["give"]
    y, x = np.mgrid[:size[1], :size[0]].astype(float)
    x, y = x - ax + rig["foot"], y - ay + im.height - 1 + round(p["air"])
    above = np.clip((end - y) / (end - top), 0, 1)
    x = x - np.round(above * p["sway"] + p["lean"] * np.clip((end - y) / (end - rig["face"]), 0, 1))
    down = np.full_like(x, round(p["down"]))
    if rig["head"]:
        a, b = rig["head"]
        down = np.round(p["down"] + p["nod"] * np.clip((x - a) / (b - a), 0, 1))
    start = top + down
    y = np.where(y < start, y - down, np.where(y < end, end - (end - y) * (end - top) / np.maximum(1, end - start), y))
    out = Image.new("RGBA", tuple(size))
    if rig["back"]:
        paste(out, ctx.img(rig["back"]), ax - rig["foot"], ay - im.height + 1)
    out.alpha_composite(sampled(im, size, x, y))
    return out


def along(points, share: float) -> list:
    """The first share of a two-part line, as points."""
    a, b, c = points
    if share <= 0.5:
        return [a, tuple(lerp(i, j, share * 2) for i, j in zip(a, b))]
    return [a, b, tuple(lerp(i, j, share * 2 - 1) for i, j in zip(b, c))]


def person(ctx, rig: dict, p: dict) -> Image.Image:
    im = Image.new("RGBA", tuple(rig["size"]))
    colors = {k: tuple(v) for k, v in rig["colors"].items()}
    thick, thigh = rig.get("arm_thick", 1), rig.get("leg_thick", 1)
    sleeve, cuffs = rig.get("sleeve", 0.375), rig.get("sleeve_wide", [2.0, 2.1])
    back, front, high = rig.get("shoe", [2, 4, 2])

    def arm(hand: str, tone: str) -> None:
        bone = rig["arm"] / 2
        shoulder = p["chest"][0] + (1 if hand == "near" else -1) * rig["shoulders"], p["chest"][1]
        elbow, end = joint(shoulder, p[hand], bone, bone, p[hand[0] + "bend"])
        layer = Image.new("RGBA", im.size)
        d = ImageDraw.Draw(layer)
        blob(d, [(*shoulder, 1.4 * thick), (*elbow, 1.4 * thick), (*end, 1.1 * thick)], colors["skin" + tone])
        blob(d, [(*end, 1.5 * thick), (*end, 1.5 * thick)], colors["skin" + tone])
        cloth = along((shoulder, elbow, end), sleeve)
        blob(d, [(*q, lerp(*cuffs, n / (len(cloth) - 1))) for n, q in enumerate(cloth)], colors["sleeve" + tone])  # pyright: ignore[reportCallIssue]
        im.alpha_composite(outline(layer))

    def leg(foot: str, tone: str, way: int) -> None:
        f, (x, y) = foot[0], p[foot]
        hip, bone = (p["hip"][0] + way * rig.get("hip_half", 2), p["hip"][1]), rig["leg"] * dance.THIGH
        knee, (x, y) = joint(hip, (x, y), bone, bone, -way * p[f + "open"])
        layer = Image.new("RGBA", im.size)
        d = ImageDraw.Draw(layer)
        shape = (*hip, 2.6 * thigh), (*knee, 2.2 * thigh), (x, y - high - 1, 1.9 * thigh)
        blob(d, shape, colors["leg" + tone])
        if "shorts" in rig:
            blob(d, along(shape, rig["shorts"]), colors["shorts" + tone])
        x, y = round(x), round(y) - 1                                      # the sole, with its outline on the floor row
        d.rectangle((x - back, y - high, x + front, y), fill=colors["shoe" + tone])
        d.line((x - back, y, x + front, y), fill=colors["sole"])
        d.point((x + front, y - high), fill=(0, 0, 0, 0))
        im.alpha_composite(outline(layer))

    for hand, tone in (("far", "_far"), ("near", "")):
        if not p[hand + "_front"]:
            arm(hand, tone)
    if rig["legs"]:
        leg("ffoot", "_far", -1)
        leg("nfoot", "", 1)
    body, head = rig["body"], rig["head"]
    x, y = round(p["hip"][0]), round(p["hip"][1])
    dx = p["neck"][0] - p["hip"][0] - rig["neck"][0]
    if rig.get("skirt"):
        im.alpha_composite(skirted(ctx.img(body["image"]), rig, p, dx))
    else:
        paste(im, leaned(ctx.img(body["image"]), body["pivot"], dx), x - body["pivot"][0], y - body["pivot"][1])
    for hand, tone in (("far", "_far"), ("near", "")):
        if p[hand + "_front"]:
            arm(hand, tone)
    nod = -p["tilt"] / 8                                                 # the face is moved, never turned or redrawn
    paste(im, ctx.img(head["image"]), round(p["neck"][0] + nod) - head["pivot"][0], round(p["neck"][1]) - head["pivot"][1])
    return im


@lru_cache(maxsize=32)
def _ready(root: Path, path: Path, name: str, changed: tuple) -> tuple[dict, dict, list[dict]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != dance.FORMAT:
        raise dance.DanceError(f"{path.name} is not a dance made by kpstudio dance")
    rig = load(root, name)
    return data, rig, arrange(data, rig)[0]


def forget() -> None:
    _ready.cache_clear()


def ready(root: Path, path: Path, name: str) -> tuple[dict, dict, list[dict]]:
    return _ready(root, path, name, (path.stat().st_mtime_ns if path.is_file() else 0, *stamps(root, name)))


def pose_at(root: Path, path: Path, name: str, b: float) -> tuple[dict, dict]:
    """(rig, joints) b beats into the dance, counted from 0; it repeats before and after."""
    data, rig, poses = ready(root, path, name)
    at = b % data["beats"] * data["per_beat"]
    return rig, mix(poses[int(at)], poses[int(at) + 1], at % 1)


def picture(ctx, rig: dict, p: dict, t: float = 0.0) -> Image.Image:
    """The character in rig["size"], with the floor under it at rig["at"]."""
    if rig["type"] != "python":
        return (person if rig["type"] == "person" else sprite)(ctx, rig, p)
    return _module(rig["path"].with_suffix(".py")).draw(ctx, dict(p), t)


def draw(ctx, canvas: Image.Image, name: str, path: Path, b: float, x: float, feet: float, scale: int = 1, flip: bool = False,
         t: float = 0.0) -> dict:
    """Draw the character with the middle of its feet at x and the floor at feet. Returns its joints, for hats and props."""
    rig, p = pose_at(ctx.root, Path(path), name, b)
    im, (ax, ay) = picture(ctx, rig, p, t), rig["at"]
    if flip:
        im, ax = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT), im.width - 1 - ax
    if scale != 1:
        im = im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST)
    paste(canvas, im, round(x) - ax * scale, round(feet) - ay * scale)
    return p


# ---------- looking at it ----------

def stills(movie: Path, wanted: list[int], folder: Path) -> dict[int, Path]:
    """Some frames of the video, by number, in one ffmpeg pass."""
    pick = "+".join(f"eq(n\\,{i})" for i in sorted(set(wanted)))
    dance.ffmpeg("ffmpeg", "-i", str(movie), "-vf", f"select='{pick}'", "-fps_mode", "passthrough", str(folder / "%04d.png"))
    return dict(zip(sorted(set(wanted)), sorted(folder.glob("*.png"))))


def lone_context(project: Project, short: Path):
    """What a rig needs to draw outside a scene."""
    from kpstudio import sprites
    from kpstudio.draw import Assets
    from kpstudio.render import Context
    nothing: Any = None
    return Context(scene=nothing, assets=Assets(project.root, short, lambda: sprites.load(project.root, project.settings)),
                   root=project.root, project=project)


def sheet(project: Project, short: Path, movie: Path, xy: np.ndarray, fps: float, data: dict, rigs: list[dict], out: Path) -> None:
    """One cell per beat: the video with the tracked bones, then each character in the same moment."""
    ctx = lone_context(project, short)
    poses = [arrange(data, rig)[0] for rig in rigs]
    beats, per = data["beats"], data["per_beat"]
    at = [round((data["ref_start_s"] + b * 60 / data["ref_bpm"]) * fps) for b in range(beats)]
    at = [i % len(xy) if data["loop"] else min(i, len(xy) - 1) for i in at]
    side, high = 200, max([212] + [2 * rig["size"][1] + 12 for rig in rigs])
    panels = [max(side, 2 * rig["size"][0]) for rig in rigs]
    cell_w = side + sum(panels)
    wide = max(1, min(4, 1800 // cell_w))
    im = Image.new("RGB", (wide * (cell_w + 4), -(-beats // wide) * (high + 4)), (24, 20, 37))
    with tempfile.TemporaryDirectory(prefix="kpstudio-dance-") as tmp:
        frames = stills(movie, at, Path(tmp))
        for b in range(beats):
            cell = Image.new("RGBA", (cell_w, high), (150, 196, 214, 255))
            if at[b] in frames:
                with Image.open(frames[at[b]]) as src:
                    pic = src.convert("RGB")
                k = min(side / pic.width, (high - 14) / pic.height)
                pic = pic.resize((round(pic.width * k), round(pic.height * k)))
                d = ImageDraw.Draw(pic)
                for m, n in dance.BONES:
                    d.line((*(xy[at[b], m] * k), *(xy[at[b], n] * k)), fill=(255, 60, 60), width=2)
                cell.paste(pic, ((side - pic.width) // 2, 14))
            x = side
            for rig, some, panel in zip(rigs, poses, panels):
                him = picture(ctx, rig, some[b * per])
                him = him.resize((him.width * 2, him.height * 2), Image.Resampling.NEAREST)
                cell.alpha_composite(him, (x + (panel - him.width) // 2, high - him.height))
                x += panel
            ImageDraw.Draw(cell).text((4, 1), f"beat {b + 1}", fill=(20, 20, 40))
            im.paste(cell.convert("RGB"), (b % wide * (cell_w + 4), b // wide * (high + 4)))
    im.save(out)
