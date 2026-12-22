"""CLI on the temp project, and Sabit's golden check against the real content repo."""

import os
from pathlib import Path

import pytest

from kpstudio import audio, golden
from kpstudio.cli import main
from kpstudio.config import load_project
from kpstudio.render import render_frames
from kpstudio.schema import load_scene

SIBLING = Path(__file__).resolve().parents[2] / "kwentong-pixel"   # the content repo, next to this one
CONTENT = Path(os.environ.get("KP_PROJECT", SIBLING))


def test_cli_validate_and_unknown_short(project, make_short, capsys):
    make_short()
    assert main(["--project", str(project.root), "validate", "01-test"]) == 0
    assert "valid" in capsys.readouterr().out
    assert main(["--project", str(project.root), "validate", "99-nope"]) == 2


@pytest.mark.skipif(not (CONTENT / "kpstudio.toml").is_file(), reason="content project not here")
def test_sabit_matches_golden(tmp_path):
    project = load_project(CONTENT)
    scene = load_scene(project.short_dir("tikbalang/01-sabit") / "scene.json")
    render_frames(scene, project, tmp_path / "frames")
    audio.mix(scene, project, tmp_path / "mix.wav")
    assert golden.compare(scene, tmp_path / "frames", tmp_path / "mix.wav") == []
