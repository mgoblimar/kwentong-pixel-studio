"""A tiny content project built in a temp folder, so tests never touch real shorts."""

import json
from pathlib import Path

import numpy as np
import pytest
import wave
from PIL import Image

from kpstudio.config import load_project
from kpstudio.upload import facebook, secrets, tiktok, youtube

TOML = """
[canvas]
w = 135
h = 240
scale = 8
fps = 30
[gif]
fps = 15
width = 270
[post]
enabled = false
[youtube]
made_for_kids = false
thumbnail_wait_s = 7
"""


def write_wav(path: Path, samples: np.ndarray, rate: int = 44100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((samples * 32767).astype("<i2").tobytes())


@pytest.fixture(autouse=True)
def no_google(monkeypatch, tmp_path):
    """No test reaches Google, Facebook, TikTok or the owner's real secrets folder."""
    def blocked(*args, **kwargs):
        raise AssertionError("a test tried to reach Google, Facebook or TikTok")
    monkeypatch.setattr(youtube, "send", blocked)
    monkeypatch.setattr(facebook, "send", blocked)
    monkeypatch.setattr(tiktok, "send", blocked)
    here = str(tmp_path / "secrets-folder")
    monkeypatch.setattr(secrets, "DEFAULTS", {"dir": here, "dir_windows": here})
    monkeypatch.setattr(secrets, "RUN_KEY", tmp_path / "no-key")


@pytest.fixture
def project(tmp_path: Path):
    root = tmp_path / "content"
    (root / "assets" / "backgrounds").mkdir(parents=True)
    (root / "kpstudio.toml").write_text(TOML)
    Image.new("RGBA", (10, 20), (200, 50, 50, 255)).save(root / "assets" / "box.png")
    Image.new("RGBA", (40, 10), (30, 90, 30, 255)).save(root / "assets" / "strip.png")
    (root / "assets" / "backgrounds" / "plain.json").write_text(json.dumps(
        {"fill": [10, 10, 20, 255], "speed": 30, "layers": [{"image": "assets/strip.png", "y": 200, "tile": True}]}))
    write_wav(root / "assets" / "tone.wav", 0.5 * np.sin(np.arange(44100) / 10))
    return load_project(root)


def scene_dict(**overrides) -> dict:
    scene = {
        "id": "01-test", "series": "demo", "title": "01 Test",
        "canvas": {"w": 135, "h": 240, "scale": 8, "fps": 30},
        "length_s": 2.0,
        "shots": [
            {"id": "a", "start_s": 0.0, "end_s": 1.0, "background": "plain",
             "actors": [{"id": "hero", "sprite": "assets/box.png", "role": "character", "path": [[0, 10, 100], [1, 60, 100]]}]},
            {"id": "b", "start_s": 1.0, "end_s": 2.0, "background": "plain", "camera": {"shake": 1},
             "actors": [{"id": "hero", "sprite": "assets/box.png", "x": 60, "y": 100}]},
        ],
        "audio": {"tracks": [{"file": "assets/tone.wav", "gain": 0.5}]},
    }
    scene.update(overrides)
    return scene


@pytest.fixture
def make_short(project):
    def _make(data: dict | None = None, effects: str | None = None):
        folder = project.root / "shorts" / "demo" / "01-test"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "scene.json").write_text(json.dumps(data or scene_dict()))
        if effects is not None:
            (folder / "effects.py").write_text(effects)
        return folder
    return _make
