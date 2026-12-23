"""Silhouettes, the teaser shot, the finale teaser, the trailer short and the trailer card."""

import json

from fastapi.testclient import TestClient
from PIL import Image

from kpstudio import series, teaser, vault
from kpstudio.cli import main
from kpstudio.config import load_project
from kpstudio.draw import SHADE, silhouette
from kpstudio.render import make_context, render_frame
from kpstudio.schema import load_scene
from kpstudio.web.app import create_app

from conftest import scene_dict

CREATURES = """
[creatures]
aswang = { sprite = "assets/box.png", sound = "tone_hit" }
white-lady = { sprite = "assets/box.png", sound = "" }
kapre = { sprite = "assets/strip.png", sound = "whoosh" }
[git]
commit = false
"""
OVERVIEW = ("---\nkind: series\nseries: demo\ntitle: Demo\nparts: 3\nlabel: \"Part {n}/{parts}\"\n"
            "follow_line: \"Part {next} next. Follow so you don't miss it.\"\nfinale_line: \"Season 2? Follow us.\"\n"
            "finale_creature: Kapre\ntrailer: 2027-01-02\n---\n# Demo\n\n## Trailer (about 6 s)\n"
            "1. He walks into the dark (0-2 s)\n2. Every neighbor's silhouette with its sound (2-4 s)\n"
            "3. Title card with \"Part 1 on [day]\" (4-6 s)\n- Pinned comment: \"Which do you know?\"\n")


def setup(project, part1_date="2027-01-05"):
    root = project.root
    (root / "kpstudio.toml").write_text((root / "kpstudio.toml").read_text() + CREATURES)
    folder = root / "vault" / "Demo Series"
    (folder / "Shorts").mkdir(parents=True)
    (folder / "00 Series Overview.md").write_text(OVERVIEW)
    for n, name, who, extra in ((1, "Test", "Tiyanak", f"planned_date: {part1_date}\n"), (2, "Two", "Aswang, Tik-tik", ""),
                                (3, "Three", "White Lady", "teaser: auto\n")):
        (folder / "Shorts" / f"0{n} {name}.md").write_text(
            f"---\nseries: demo\nstatus: idea\npart: {n}\ncreature: [{who}]\n{extra}---\n# 0{n}\n")
    (root / "assets" / "audio" / "sfx").mkdir(parents=True)
    (root / "assets" / "tone.wav").rename(root / "assets" / "audio" / "sfx" / "tone_hit.wav")
    return load_project(root)


def scene_at(project, slug="01-test", data=None):
    folder = project.root / "shorts" / "demo" / slug
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scene.json").write_text(json.dumps(data or scene_dict(id=slug, label=f"PART {slug[1]}/3", audio={"sfx": []})))
    return folder / "scene.json"


def test_silhouette_is_one_flat_shape_with_an_optional_rim():
    im = Image.new("RGBA", (4, 4))
    im.putpixel((1, 1), (200, 10, 10, 255))
    im.putpixel((2, 1), (10, 200, 10, 90))
    flat = silhouette(im)
    assert flat.size == (4, 4) and flat.getpixel((1, 1)) == flat.getpixel((2, 1)) == SHADE + (255,)
    assert flat.getpixel((0, 0))[3] == 0
    rimmed = silhouette(im, rim=(90, 80, 120))
    assert rimmed.size == (6, 6) and rimmed.getpixel((2, 2)) == SHADE + (255,) and rimmed.getpixel((1, 2)) == (90, 80, 120, 255)


def test_silhouette_actor_renders_dark(project, make_short):
    data = scene_dict()
    data["shots"][1]["actors"][0]["silhouette"] = True
    scene = load_scene(make_short(data) / "scene.json")
    frame = render_frame(make_context(scene, project), None, 45)       # shot b: box at 60,100 (camera shake 1)
    colours = {frame.getpixel((x, y)) for x in range(62, 68) for y in range(103, 117)}
    assert colours == {SHADE} and (200, 50, 50) not in {c for _, c in frame.getcolors(1 << 16)}


def test_teaser_adds_and_replaces_the_last_shot(project):
    project = setup(project)
    path = scene_at(project)
    report = teaser.add_teaser(project, "01-test", commit=False)
    assert report.ok, report.text()
    raw = json.loads(path.read_text())
    shot = raw["shots"][-1]
    assert raw["length_s"] == 3.75 and shot["id"] == "teaser" and (shot["start_s"], shot["end_s"]) == (2.0, 3.75)
    assert shot["actors"][0]["sprite"] == "assets/box.png" and shot["actors"][0]["silhouette"]["rim"]
    assert shot["text"]["text"] == "Part 2 next. Follow so you don't miss it." and shot["text"]["y"] > shot["actors"][0]["y"] + 20
    assert raw["audio"]["sfx"] == [{"name": "tone_hit", "at_s": 2.0, "shot": "teaser"}]
    assert "01-test: valid (3 shots, 3.75s" in report.text()

    assert teaser.add_teaser(project, "01-test", commit=False).ok     # again: replaced, not added twice
    again = json.loads(path.read_text())
    assert again["length_s"] == 3.75 and len(again["shots"]) == 3 and len(again["audio"]["sfx"]) == 1

    series.set_fields(project, "01-test", {"teaser": "none"}, commit=False)
    assert "teaser: none" in teaser.add_teaser(project, "01-test", commit=False).text()
    scene_at(project, "02-two")                                        # part 3's White Lady has no sound
    assert "sound none" in teaser.add_teaser(project, "02-two", commit=False).text()


def test_finale_teaser_is_season_two_and_not_warned(project):
    project = setup(project)
    path = scene_at(project, "03-three")
    assert not any("part 3: teaser" in w or "finale" in w for w in series.overview(project, "demo").warnings)
    report = teaser.add_teaser(project, "03-three", commit=False)
    assert report.ok and "Kapre silhouette" in report.text()
    shot = json.loads(path.read_text())["shots"][-1]
    assert shot["actors"][0]["sprite"] == "assets/strip.png" and shot["text"]["text"] == "Season 2? Follow us."

    note = project.root / "vault" / "Demo Series" / "Shorts" / "03 Three.md"
    vault.set_fields(note, {"teaser": "02-two/a"})
    assert any("finale's teaser is auto" in w for w in series.overview(project, "demo").warnings)
    overview = project.root / "vault" / "Demo Series" / "00 Series Overview.md"
    overview.write_text(OVERVIEW.replace("finale_creature: Kapre\n", ""))
    assert "no finale_creature" in teaser.add_teaser(project, "03-three", commit=False).text()


def test_trailer_dry_run_then_write_once(project):
    project = setup(project)
    dry = teaser.write_trailer(project, "demo", dry_run=True)
    text = dry.text()
    assert dry.ok and "dry run: nothing written" in text and "kind: trailer" in text
    assert "**Posts:** Sat 2027-01-02, 3 day(s) before Part 1 (Tue 2027-01-05)" in text
    assert '3. Title card with "Part 1 on Tue Jan 5" (4-6 s)' in text and '"Which do you know?"' in text
    assert "no [creatures] entry for Tiyanak" in text
    note = project.root / "vault" / "Demo Series" / "Shorts" / "00 Trailer.md"
    assert not note.exists()

    report = teaser.write_trailer(project, "demo", commit=False)
    assert report.ok, report.text()
    scene = load_scene(project.root / "shorts" / "demo" / "00-trailer" / "scene.json")
    assert [s.id for s in scene.shots] == ["s1", "c1", "c2", "c3", "s3"] and scene.length_s == 6
    assert scene.shots[2].actors[0].silhouette and not scene.shots[1].actors       # Tiyanak has no entry
    assert scene.shots[-1].text["text"] == "Demo\nPart 1 on Tue Jan 5"
    assert [x["name"] for x in scene.audio["sfx"]] == ["tone_hit"]
    assert [e.short.slug for e in series.episodes(project, series.find_series(project, "demo"))] == ["01-test", "02-two", "03-three"]
    assert "already exists" in teaser.write_trailer(project, "demo", commit=False).text()


def test_trailer_lead_warning_card_and_cli(project, capsys):
    project = setup(project, part1_date="2027-01-03")
    warns = series.overview(project, "demo").warnings
    assert "trailer Sat 2027-01-02 is 1 day(s) before Part 1 (Sun 2027-01-03); post it at least 2 days before" in warns
    client = TestClient(create_app(project.root), base_url="http://127.0.0.1:8765")
    page = client.get("/series/demo").text
    assert "Trailer" in page and "Sat 2027-01-02" in page and "Warning: trailer Sat 2027-01-02" in page
    assert "kpstudio trailer demo" in page

    root = str(project.root)
    assert main(["--project", root, "trailer", "demo", "--dry-run"]) == 0 and "kind: trailer" in capsys.readouterr().out
    assert main(["--project", root, "trailer", "demo"]) == 0 and "00-trailer: valid" in capsys.readouterr().out
    assert main(["--project", root, "trailer", "demo"]) == 1          # never overwrites
    assert "/short/demo/00-trailer" in client.get("/series/demo").text
