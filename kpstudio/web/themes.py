"""The page's colour themes: what static/themes.css defines and what [web] in kpstudio.toml chooses.

theme is for every device, dark_theme for one that prefers dark, and mascots maps a theme to a sprite in assets/.
A device that picked its own theme on the Settings page keeps it in localStorage (base.html), so the server never knows it.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image

from kpstudio import assets
from kpstudio.config import Project

CSS = Path(__file__).parent / "static" / "themes.css"
THEME, DARK_THEME = "mochi", "tikbalang"
SWATCHES = ("bg", "panel", "frame", "accent", "posted")
HEADER_BOX, CARD_BOX = (96, 48), (192, 96)      # screen pixels a mascot is zoomed to fit


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    dark: bool
    colors: dict[str, str]          # token without its dashes -> "#RRGGBB"


def parse(css: str) -> dict[str, Theme]:
    found = {}
    for key, body in re.findall(r'\[data-theme="([\w-]+)"\]\s*\{([^}]*)\}', css):
        values = dict(re.findall(r"([\w-]+):\s*([^;]+);", body))
        found[key] = Theme(key, values.get("--name", key).strip('"'), values.get("color-scheme") == "dark",
                           {k[2:]: v for k, v in values.items() if v.startswith("#")})
    return found


@lru_cache(maxsize=1)
def every() -> dict[str, Theme]:
    return parse(CSS.read_text(encoding="utf-8"))


def _web(project: Project) -> dict:
    return project.settings.get("web", {})


def chosen(project: Project, setting: str = "theme") -> Theme:
    """The theme that kpstudio.toml names, or the built-in default when it names none that exists."""
    default = DARK_THEME if setting == "dark_theme" else THEME
    return every().get(str(_web(project).get(setting, default)), every()[default])


@lru_cache(maxsize=32)
def _trimmed(path: Path, mtime: float) -> tuple[bytes, tuple[int, int]] | None:
    try:
        with Image.open(path) as im:
            sprite = im.convert("RGBA")
    except (OSError, ValueError, SyntaxError):
        return None
    box = sprite.getchannel("A").getbbox()
    if box is None:
        return None
    out = io.BytesIO()
    sprite.crop(box).save(out, format="PNG")
    return out.getvalue(), (box[2] - box[0], box[3] - box[1])


def mascot(project: Project, key: str) -> tuple[bytes, tuple[int, int]] | None:
    """The PNG and size of a theme's sprite without its transparent margins, so it can be shown as large as fits."""
    path = _mascot_file(project, key)
    return _trimmed(path, path.stat().st_mtime) if path else None


def _mascot_file(project: Project, key: str) -> Path | None:
    """The image set for a theme, only when it is inside assets/."""
    mascots = _web(project).get("mascots", {})
    name = mascots.get(key) if isinstance(mascots, dict) and key in every() else None
    folder = project.path("assets").relative_to(project.root).as_posix() + "/"
    if not isinstance(name, str) or not name.startswith(folder):
        return None
    path = assets.file(project, name.removeprefix(folder))
    return path if path and path.suffix.lower() in assets.IMAGES else None


def _zoomed(size: tuple[int, int], box: tuple[int, int]) -> list[int]:
    zoom = max(1, min(box[0] // size[0], box[1] // size[1]))
    return [size[0] * zoom, size[1] * zoom]


def mascots(project: Project) -> dict[str, dict]:
    """Per theme with a mascot: its address, and its width and height in the header and on a card."""
    found = {key: sprite[1] for key in every() if (sprite := mascot(project, key))}
    return {key: {"src": f"/mascot/{key}", "header": _zoomed(size, HEADER_BOX), "card": _zoomed(size, CARD_BOX)} for key, size in found.items()}


def problems(project: Project) -> list[str]:
    """What is wrong with the [web] lines, for the Settings page; everywhere else a wrong line counts as not set."""
    web, found = _web(project), []
    for setting in ("theme", "dark_theme"):
        if setting in web and web[setting] not in every():
            found.append(f'{setting} = "{web[setting]}" is not a theme, so {chosen(project, setting).name} is used. Themes: {", ".join(every())}.')
    named = web.get("mascots", {})
    if not isinstance(named, dict):
        return [*found, "mascots must be a table of theme = \"assets/...png\"."]
    for key, name in named.items():
        if key not in every():
            found.append(f"mascots: {key} is not a theme.")
        elif mascot(project, key) is None:
            found.append(f"mascots: {name} is not an image in the assets folder.")
    return found


def look(project: Project) -> dict:
    """What base.html needs on every page."""
    theme = chosen(project)
    return {"theme": theme, "dark_theme": chosen(project, "dark_theme"), "names": {t.key: t.name for t in every().values()},
            "mascots": mascots(project)}
