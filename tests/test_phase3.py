"""Vault shorts, scene scaffold, post.md (fake Haiku), audio name checks, MCP smoke test."""

import asyncio
import json

from kpstudio import make, post, shorts
from kpstudio.config import Project, load_project
from kpstudio.schema import load_scene
from kpstudio.validate import validate_scene

from conftest import scene_dict

NOTE = """---\r\nseries: Demo\r\nstatus: idea\r\nposted_youtube:\r\n---\r\n# 02 Lost in the mall\r\n\r\n\
**Hook (first second):** He struts through a mall.\r\n\r\n## Scenes\r\n1. Strut past shops (0-4 s)\r\n\
2. Looks around (4-8 s)\r\n3. Asks a guard (8-12.5 s)\r\n\r\n## The catch\r\nThe guide is lost.\r\n"""


def add_note(root, text=NOTE, name="02 Lost in the mall.md"):
    folder = root / "vault" / "Demo Series" / "Shorts"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(text.encode())
    return folder / name


def test_list_resolve_and_scaffold(project):
    note = add_note(project.root)
    project = load_project(project.root)
    assert "demo/02-lost-in-the-mall" in shorts.list_shorts(project).text()
    assert shorts.resolve(project, "02 Lost in the mall").slug == "02-lost-in-the-mall"

    report = shorts.new_short(project, "02-lost-in-the-mall", commit=False)
    assert report.ok, report.text()
    scene = load_scene(project.root / "shorts" / "demo" / "02-lost-in-the-mall" / "scene.json")
    assert [(s.start_s, s.end_s) for s in scene.shots] == [(0, 4), (4, 8), (8, 12.5)]
    assert scene.length_s == 12.5 and scene.shots[2].note == "Asks a guard"
    raw = note.read_bytes().decode()
    assert "slug: 02-lost-in-the-mall\r\n" in raw and "number: 2\r\n" in raw and "series: Demo\r\n" in raw
    assert not shorts.new_short(project, "02-lost-in-the-mall", commit=False).ok      # never overwrites
    assert "3 shots, 12.5s" in shorts.get_short(project, "demo/02-lost-in-the-mall").text()


def test_status_is_set_before_scaffold(project):
    note = add_note(project.root)
    report = make.set_status(project, "02-lost-in-the-mall", "scripted")   # no scene.json yet
    assert report.ok, report.text()
    assert shorts.new_short(project, "02-lost-in-the-mall", commit=False).ok
    raw = note.read_bytes().decode()
    assert "status: scripted\r\n" in raw and raw.count("slug:") == 1


def test_post_uses_runner_and_falls_back(project, make_short):
    make_short()
    project = Project(project.root, {**project.settings, "post": {"enabled": True}})
    add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test"), "01 Test.md")
    scene = load_scene(project.root / "shorts" / "demo" / "01-test" / "scene.json")
    out = project.root / "exports" / "demo" / "01-test"
    seen = {}

    def fake(prompt, cfg):
        seen["prompt"] = prompt
        return "Sure!\n**Title:** Lost 🐴\n**Description:** He gets lost.\n**Hashtags:** #pixelart #shorts #tikbalang\n"

    ok, line = post.write(project, scene, out, runner=fake)
    text = (out / "post.md").read_text(encoding="utf-8")
    assert ok and "Hook: He struts" in seen["prompt"] and "**Title:** Lost 🐴" in text and "Sure!" not in text
    assert post.write(project, scene, out, force=False, runner=fake)[1].startswith("post.md kept")

    ok, line = post.write(project, scene, out, runner=lambda p, c: "no format here")
    assert not ok and "template only" in line and "**Title:** TODO" in (out / "post.md").read_text(encoding="utf-8")


def test_audio_names_are_checked(project, make_short):
    make_short(scene_dict(audio={"music": {"preset": "nope"}, "sfx": [{"name": "coin", "at_s": 0.5}, {"name": "zzz"}]}))
    issues = validate_scene(load_scene(project.root / "shorts" / "demo" / "01-test" / "scene.json"), project)
    where = {i.where for i in issues if i.level == "error"}
    assert where == {"audio music", "sfx zzz"}


def test_mcp_server_lists_tools_and_validates(project, make_short, monkeypatch):
    make_short()
    monkeypatch.setenv("KP_PROJECT", str(project.root))
    from kpstudio import mcp_server

    async def go():
        names = {t.name for t in await mcp_server.server.list_tools()}
        result = await mcp_server.server.call_tool("validate_scene", {"short": "01-test"})
        return names, result

    names, result = asyncio.run(go())
    assert {"list_shorts", "new_short", "make_short", "write_post", "render_frames", "gen_art"} <= names
    assert "01-test: valid" in json.dumps(result.model_dump() if hasattr(result, "model_dump") else str(result))
