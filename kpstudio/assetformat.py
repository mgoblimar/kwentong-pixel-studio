"""The one folder and name format of assets/. docs/assets.md shows it with examples.

check(path) lists what is wrong with a path, suggest(path) gives the path it should have, or "" when that needs a
person: which category a prop belongs to or what time of day a background shows is not in its name.
Both look at the path only, never at the file. raw/, reference/ and generated/ are left alone: originals, other
people's files, and sounds the studio makes under names of its own (synth.py would only make them again).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from pathlib import PurePosixPath

CATEGORIES = ("food", "holiday", "home", "toys", "nature", "vehicles", "signs")
TIMES = ("day", "night", "dawn", "sunrise", "morning", "noon", "afternoon", "sunset", "dusk", "evening")
UNTOUCHED = ("raw", "generated", "reference")
ENDINGS = {"characters": (".png",), "backgrounds": (".png", ".json"), "props": (".png",), "effects": (".png",),
           "palettes": (".hex", ".gpl"), "audio": (".wav",), "rigs": (".json", ".png", ".py")}
NAME = re.compile(r"[a-z0-9]+(_[a-z0-9]+)*")
DATE = re.compile(r"(?<![0-9])(?:19|20)\d\d[-_]?(?:0[1-9]|1[0-2])[-_]?(?:0[1-9]|[12]\d|3[01])(?![0-9])")
SEED = re.compile(r"(?<![a-z0-9])seed[-_ ]?\d*(?![a-z0-9])", re.I)
ZEROS = re.compile(r"_0+(\d+)$")
FRAME = re.compile(r"_\d+$")


def categories(settings: dict) -> tuple[str, ...]:
    return tuple(settings.get("assets", {}).get("prop_categories", CATEGORIES))


def parts(path: str) -> tuple[list[str], str, str]:
    """Folders below assets/, name without ending, ending."""
    found = PurePosixPath(path.replace("\\", "/").removeprefix("assets/"))
    return list(found.parent.parts), found.stem, found.suffix


def untouched(path: str) -> bool:
    return any(folder in UNTOUCHED for folder in parts(path)[0])


def clean(name: str) -> str:
    """Only what has one answer: ñ to n, lowercase, _ between words, no date, no seed, no leading zeros."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    plain = SEED.sub("", DATE.sub("", plain)).lower()
    return ZEROS.sub(r"_\1", re.sub(r"[^a-z0-9]+", "_", plain).strip("_"))


def name_problems(name: str) -> list[str]:
    found = []
    if DATE.search(name):
        found.append("a date in the name")
    if SEED.search(name):
        found.append("a seed in the name")
    if not NAME.fullmatch(name):
        found.append("only a-z, 0-9 and _ between words")
    if ZEROS.search(name):
        found.append("a number with leading zeros")
    return found


def words(name: str) -> list[str]:
    return FRAME.sub("", name).split("_")


def check(path: str, prop_categories: Iterable[str] = CATEGORIES) -> list[str]:
    """What is wrong with a path, as short phrases; [] when it fits."""
    folders, name, ending = parts(path)
    if untouched(path):
        return []
    area = folders[0] if folders else ""
    if area not in (*ENDINGS, "brand"):
        return [f"{area}/ is not a folder of the format" if area else "directly in assets/, not in a folder"]
    found = name_problems(name)
    if area in ENDINGS and ending not in ENDINGS[area]:
        found.append(f"{ending or 'no ending'} does not belong in {area}/")
    below = folders[1:]
    if area == "characters":
        if len(below) != 1:
            found.append("belongs in characters/<who>/")
        elif not name.startswith(f"{below[0]}_"):
            found.append(f"not in a folder of its own character ({below[0]}/)")
        elif not FRAME.sub("", name).removeprefix(below[0]).strip("_"):
            found.append("no pose in the name")
    elif area == "backgrounds":
        if below:
            found.append("backgrounds/ is one flat folder")
        if words(clean(name))[-1] not in TIMES or len(words(clean(name))) < 2:
            found.append("no time of day at the end")
    elif area == "props":
        if len(below) != 1 or below[0] not in prop_categories:
            found.append("not in a category folder")
        if "_" not in clean(name):
            found.append("no variant in the name")
    elif area == "effects" and (below or not re.search(r"[a-z].*_\d+$", name)):
        found.append("belongs in effects/ as <effect>_<frame>")
    elif area == "palettes" and below:
        found.append("palettes/ is one flat folder")
    elif area == "audio":
        if len(below) != 1 or below[0] not in ("music", "sfx"):
            found.append("belongs in audio/music/ or audio/sfx/")
        if "_" not in clean(name):
            found.append("one word; the format wants two parts")
    elif area == "rigs" and below != (["art"] if ending == ".png" else []):
        found.append("belongs in rigs/, its pictures in rigs/art/")
    return found


def who(folder: str, name: str, known: Iterable[str]) -> str:
    """The character a cleaned name starts with: its own folder, one that has a rig, or the first of two words."""
    fits = [w for w in known if name.startswith(f"{w}_") and FRAME.sub("", name) != w]
    if name.startswith(f"{folder}_"):
        fits.append(folder)
    if fits:
        return max(fits, key=len)
    two = words(name)
    return two[0] if len(two) == 2 else ""


def suggest(path: str, prop_categories: Iterable[str] = CATEGORIES, known: Iterable[str] = ()) -> str:
    """The path this file should have, or "" when it already fits or nobody but the owner can say. known: characters with a rig."""
    wanted = tuple(prop_categories)
    if not check(path, wanted):
        return ""
    folders, name, ending = parts(path)
    if not folders or not (tidy := clean(name)):
        return ""
    area, below = folders[0], folders[1:]
    if area == "characters":
        found = who(clean(below[-1]) if below else "", tidy, known)
        if not found:
            return ""
        below = [found]
    elif area == "props":
        below = [clean(f) for f in below]
    elif area in ("backgrounds", "palettes", "effects"):
        below = []
    new = "/".join(["assets", area, *below, tidy + ending.lower()])
    return "" if check(new, wanted) or new.lower() == f"assets/{'/'.join(folders)}/{name}{ending}".lower() else new
