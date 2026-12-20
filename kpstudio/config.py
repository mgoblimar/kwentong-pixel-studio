"""Find the content project and its settings (kpstudio.toml)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

CONFIG_NAME = "kpstudio.toml"
ENV_VAR = "KP_PROJECT"


class ProjectError(Exception):
    """The content project or one of its shorts could not be found."""


@dataclass(frozen=True)
class Project:
    root: Path
    settings: dict

    def path(self, key: str) -> Path:
        return self.root / self.settings.get("paths", {}).get(key, key)

    @property
    def canvas(self) -> dict:
        return self.settings.get("canvas", {"w": 135, "h": 240, "scale": 8, "fps": 30})

    @property
    def gif(self) -> dict:
        return self.settings.get("gif", {"fps": 15, "width": 270})

    def short_dir(self, ref: str) -> Path:
        """Resolve 'series/NN-slug' or a bare 'NN-slug' to a short's folder."""
        shorts = self.path("shorts")
        direct = shorts / ref
        if (direct / "scene.json").is_file():
            return direct
        matches = sorted(p.parent for p in shorts.glob(f"*/{ref}/scene.json"))
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise ProjectError(f"No short '{ref}' with a scene.json under {shorts}")
        names = ", ".join(str(m.relative_to(shorts)) for m in matches)
        raise ProjectError(f"'{ref}' is ambiguous: {names}")


def find_project(start: Path | None = None) -> Project:
    """KP_PROJECT wins; otherwise walk up from start (or cwd) to a folder with kpstudio.toml."""
    env = os.environ.get(ENV_VAR)
    if env:
        return load_project(Path(env))
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / CONFIG_NAME).is_file():
            return load_project(folder)
    raise ProjectError(f"No {CONFIG_NAME} found from {here} upward, and {ENV_VAR} is not set")


def load_project(root: Path) -> Project:
    cfg = root / CONFIG_NAME
    if not cfg.is_file():
        raise ProjectError(f"{cfg} does not exist")
    return Project(root=root.resolve(), settings=tomllib.loads(cfg.read_text(encoding="utf-8")))
