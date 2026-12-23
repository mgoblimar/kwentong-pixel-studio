"""Series notes, episode fields, series warnings, the part label, and the CLI, MCP and web entry points."""

import asyncio
import json

from fastapi.testclient import TestClient

from kpstudio import series, vault
from kpstudio.cli import main
from kpstudio.render import make_context, render_frame
from kpstudio.schema import load_scene
from kpstudio.validate import validate_scene
from kpstudio.web.app import create_app

from conftest import scene_dict

OVERVIEW = "---\nkind: series\nseries: demo\ntitle: Demo\nparts: 3\nlabel: \"Part {n}/{parts}\"\n---\n# Demo\n"


def part_note(n: int, extra: str = "") -> str:
    return (f"---\r\nseries: demo\r\nstatus: idea\r\npart: {n}\r\n{extra}---\r\n# 0{n}\r\n\r\n"
            f"**Hook (first second):** Part {n} opens.\r\n")


def add(root, name: str, text: str):
    path = root / "vault" / "Demo Series" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


def demo_series(root, one="", two="", three=""):
    add(root, "00 Series Overview.md", OVERVIEW)
    return [add(root, f"Shorts/0{n} {name}.md", part_note(n, extra))
            for n, name, extra in ((1, "Test", one), (2, "Two", two), (3, "Three", three))]


def issues(scene, project, where="label"):
    return [str(i) for i in validate_scene(scene, project) if i.where.startswith(where) or "label" in i.message]


def test_set_fields_writes_only_episode_fields_line_by_line(project):
    note = demo_series(project.root, one="creature:\r\n  - aswang\r\n  - kapre\r\nlore_check: todo\r\n")[0]
    assert vault.list_field(vault.read(note), "creature") == ["aswang", "kapre"]

    report = series.set_fields(project, "01-test", {"creature": "tiyanak, aswang", "teaser": "s2",
                                                    "planned_date": "2027-01-04", "pinned_youtube": "Part 2: Friday #neighbors"})
    assert report.ok, report.text()
    raw = vault.read(note)
    assert "creature: [tiyanak, aswang]\r\nlore_check: todo\r\n" in raw and "  - kapre" not in raw
    assert "teaser: s2\r\n" in raw and raw.count("\r\n") == raw.count("\n")           # CRLF kept
    meta = vault.fields(raw)
    assert meta["pinned_youtube"] == "Part 2: Friday #neighbors" and meta["status"] == "idea"
    assert vault.list_field(raw, "creature") == ["tiyanak", "aswang"]

    assert not series.set_fields(project, "01-test", {"status": "posted"}).ok          # not an episode field
    assert not series.set_fields(project, "01-test", {"teaser": "s 2"}).ok
    assert not series.set_fields(project, "01-test", {"planned_date": "4 Jan"}).ok
    assert not series.set_fields(project, "01-test", {"lore_check": "two\nlines"}).ok
    assert vault.read(note) == raw                                                     # refusals change nothing


def test_series_rows_and_warnings(project, make_short):
    make_short()                                                     # 01-test has shots a and b
    demo_series(project.root, one="planned_date: 2027-01-10\r\nteaser: 03-three/s1\r\n",
                two="planned_date: 2027-01-05\r\nteaser: s9\r\n", three="teaser: auto\r\n")
    folder = project.root / "shorts" / "demo" / "02-two"
    folder.mkdir(parents=True)
    (folder / "scene.json").write_text(json.dumps(scene_dict(id="02-two")))
    text = series.get_series(project, "demo").text()
    assert "part 2: planned 2027-01-05, before part 1 (2027-01-10)" in text
    assert "part 3: no planned_date" in text
    assert "part 1: teaser points at 03-three; part 2 is 02-two" in text
    assert "part 3: teaser auto, but the series note has no finale_creature" in text   # finale: season 2 teaser
    assert "part 2: teaser shot s9" not in text                      # part 3 has no scene.json yet: not checked
    assert "  1 01-test" in text and "planned 2027-01-10" in text
    assert "demo" in series.list_series(project).text() and "3/3 parts" in series.list_series(project).text()

    # number works as the position when part is missing
    add(project.root, "Shorts/02 Two.md", part_note(2, "planned_date: 2027-01-12\r\n").replace("part: 2", "number: 2"))
    o = series.overview(project, "Demo")
    assert [e.part for e in o.episodes] == [1, 2, 3] and not any("part 2: planned" in w for w in o.warnings)
    assert series.set_fields(project, "01-test", {"teaser": "s9"}).ok
    assert "part 1: teaser shot s9 is not in part 2 (02-two: a, b)" in series.get_series(project, "demo").text()
    assert series.set_fields(project, "01-test", {"teaser": "02-two/b"}).ok
    assert "part 1: teaser" not in series.get_series(project, "demo").text()


def test_part_label_render_and_checks(project, make_short):
    demo_series(project.root)
    folder = make_short(scene_dict(label="PART 1/3"))
    scene = load_scene(folder / "scene.json")
    assert issues(scene, project) == []

    y, (top, bottom) = series.label_settings(project)
    plain = render_frame(make_context(load_scene(make_short(scene_dict()) / "scene.json"), project), None, 40)
    make_short(scene_dict(label="PART 1/3"))
    labelled = render_frame(make_context(scene, project), None, 40)
    changed = [row for row in range(240) if any(plain.getpixel((x, row)) != labelled.getpixel((x, row)) for x in range(135))]
    assert changed and top <= changed[0] * 8 and (changed[-1] + 1) * 8 <= bottom   # 200-300 px of 1920

    make_short(scene_dict(label="PART 2/3"))
    assert any("ERROR label: 'PART 2/3' does not match the note: part 1 of 3 is 'Part 1/3'" in i
               for i in issues(load_scene(folder / "scene.json"), project))
    make_short(scene_dict(label={"text": "PART 1/3", "y": 2}))
    assert any("outside the safe area" in i for i in issues(load_scene(folder / "scene.json"), project))
    make_short(scene_dict())
    assert any("has no label" in i for i in issues(load_scene(folder / "scene.json"), project))
    data = scene_dict(label="PART 1/3")
    data["shots"][0]["text"] = "HELLO"                               # default caption y sits on the label
    make_short(data)
    assert any("overlaps the part label" in i for i in issues(load_scene(folder / "scene.json"), project, "shot a"))


def test_cli_mcp_and_web_entry_points(project, make_short, capsys, monkeypatch):
    make_short()
    demo_series(project.root)
    root = str(project.root)
    assert main(["--project", root, "set", "01-test", "teaser=auto", "creature=aswang"]) == 0
    assert "set teaser, creature" in capsys.readouterr().out
    assert main(["--project", root, "set", "01-test", "status=posted"]) == 1
    assert main(["--project", root, "series", "demo"]) == 0 and "creature aswang" in capsys.readouterr().out

    monkeypatch.setenv("KP_PROJECT", root)
    from kpstudio import mcp_server
    names = {t.name for t in asyncio.run(mcp_server.server.list_tools())}
    assert {"set_fields", "list_series", "get_series", "add_teaser", "write_trailer"} <= names

    client = TestClient(create_app(project.root), base_url="http://127.0.0.1:8765")
    assert '/series/demo' in client.get("/series").text
    page = client.get("/series/demo")
    assert page.status_code == 200 and "/short/demo/01-test" in page.text and "aswang" in page.text
    assert "part 1: no planned_date" in page.text
    assert client.get("/series/nope").status_code == 404
