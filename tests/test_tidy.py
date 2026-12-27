"""The name format of assets/, the dry run, the moves, and the names from before them."""

import json
import subprocess

import pytest
from PIL import Image

from kpstudio import assetformat, sprites, tidy
from kpstudio.audio import expand_tracks, find_sfx
from kpstudio.config import load_project
from kpstudio.make import check as validate
from kpstudio.render import make_assets
from kpstudio.schema import load_scene

from conftest import scene_dict, write_wav


@pytest.mark.parametrize("path", [
    "assets/characters/kid_a/kid_a_clap_0.png", "assets/characters/cat/cat_sit.png", "assets/characters/cat/raw/Old Sheet.png",
    "assets/backgrounds/balete_tree_night.png", "assets/backgrounds/balete_tree_night.json", "assets/props/vehicles/car_bus.png",
    "assets/effects/dust_0.png", "assets/palettes/kwentong_v1.hex", "assets/brand/profile_64.png", "assets/audio/music/calm_river.wav",
    "assets/audio/sfx/generated/pop_s1_v1.wav", "assets/rigs/kid_a.json", "assets/rigs/art/kid_a_head.png", "assets/reference/x/Any Thing.png"])
def test_names_that_fit(path):
    assert assetformat.check(path) == [] and assetformat.suggest(path) == ""


@pytest.mark.parametrize("path, new", [
    ("assets/characters/animals/cat_sit.png", "assets/characters/cat/cat_sit.png"),
    ("assets/characters/barangay/kid_a_clap_00.png", "assets/characters/kid_a/kid_a_clap_0.png"),
    ("assets/characters/barangay/old_man_walk_1.png", ""),                 # old, or old_man?
    ("assets/backgrounds/balete-tree_night.png", "assets/backgrounds/balete_tree_night.png"),
    ("assets/backgrounds/arcade_room.png", ""),
    ("assets/props/car_bus.png", ""),                                      # the category is not in the name
    ("assets/props/food/Piña Slice.png", "assets/props/food/pina_slice.png"),
    ("assets/props/food/rice_pot_2026-12-20.png", "assets/props/food/rice_pot.png"),
    ("assets/props/food/rice_pot_seed2040.png", "assets/props/food/rice_pot.png"),
    ("assets/props/food/lechon.png", ""),
    ("assets/audio/music/bayad-comic_14s.wav", "assets/audio/music/bayad_comic_14s.wav"),
    ("assets/audio/sfx/gasp.wav", ""),
    ("assets/effects/dust.png", ""),
    ("assets/box.png", "")])
def test_names_that_do_not(path, new):
    assert assetformat.check(path)
    assert assetformat.suggest(path, known=["kid_a"]) == new


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout


def actor(name, sprite, x):
    return {"id": name, "sprite": sprite, "x": x, "y": 100}


@pytest.fixture
def content(project):
    """One posted and one open short that name the same files, by path and by name, and a prop that only code names."""
    root, assets = project.root, project.root / "assets"
    colors = {"characters/animals/cat_run_0.png": "red", "characters/animals/cat_run_1.png": "green", "characters/animals/cat_sit.png": "blue",
              "backgrounds/old-road_night.png": "navy", "props/food/Rice-Pot.png": "white", "props/food/Big-Fish.png": "gray",
              "props/car_bus.png": "yellow", "reference/x/Cat Old.png": "black"}
    for name, color in colors.items():
        (assets / name).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (10, 12), color).save(assets / name)
    (assets / "backgrounds" / "old-road.json").write_text('{"note": "kept",  "layers": [{"image": "assets/backgrounds/old-road_night.png"}]}')
    tone = (assets / "tone.wav").read_bytes()
    for name in ("music/slow-walk", "sfx/door-slam"):
        path = assets / "audio" / f"{name}.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(tone)
        path.with_suffix(".txt").write_text("own work")
    (root / "kpstudio.toml").write_text((root / "kpstudio.toml").read_text() + '[web]\nmascots = { cat = "assets/characters/animals/cat_sit.png" }   # mine\n')
    for slug, status in (("01-posted", "posted"), ("02-open", "scripted")):
        folder = root / "shorts" / "demo" / slug
        folder.mkdir(parents=True)
        scene = scene_dict(id=slug, shots=[{"id": "a", "start_s": 0, "end_s": 2, "background": "old-road", "actors": [
            actor("path", "assets/characters/animals/cat_sit.png", 5), actor("name", "Rice-Pot", 30),
            {"id": "group", "anim": {"frames": "cat_run", "fps": 4}, "x": 50, "y": 100},
            {"id": "count", "anim": {"frames": "assets/characters/animals/cat_run_{i}.png", "fps": 4, "count": 2}, "x": 70, "y": 100}]}],
            audio={"music": {"file": "assets/audio/music/slow-walk.wav"}, "sfx": [{"name": "door-slam", "at_s": 0}]})
        (folder / "scene.json").write_text(json.dumps(scene, indent=1))
        note = root / "vault" / "Demo Series" / "Shorts" / f"{slug[:2]} {slug[3:]}.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(f"---\nstatus: {status}\nseries: demo\nslug: {slug}\n---\n")
    (root / "shorts" / "demo" / "02-open" / "effects.py").write_text('FOOD = "assets/props/food/"\ndef fish(ctx):\n    return ctx.img(f"{FOOD}Big-{ctx.kind}.png")\n')
    (root / ".gitignore").write_text("assets/sprite-index.json\n__pycache__/\n")
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    return load_project(root)


def test_the_dry_run_lists_and_writes_nothing(content):
    items = {i.path.removeprefix("assets/"): i for i in tidy.plan(content)}
    road = items["backgrounds/old-road.json"]
    assert road.new == "assets/backgrounds/old_road_night.json" and "shorts/demo/01-posted/scene.json" in road.named
    assert items["characters/animals/cat_sit.png"].new == "assets/characters/cat/cat_sit.png"
    assert {"kpstudio.toml", "shorts/demo/02-open/scene.json"} <= set(items["characters/animals/cat_sit.png"].named)
    assert list(items["audio/music/slow-walk.wav"].along) == ["assets/audio/music/slow-walk.txt"]
    assert items["props/food/Big-Fish.png"].note and "shorts/demo/02-open/effects.py" in items["props/food/Big-Fish.png"].named
    assert not items["props/car_bus.png"].new and not items["props/car_bus.png"].note
    assert not any(p.startswith("reference/") for p in items)

    text = tidy.tidy(content).text()
    assert "Needs a name from me" in text and "Stays, code names it" in text and "nothing was written" in text
    assert {i.path.split("/")[1] for i in tidy.plan(content, "audio/music")} == {"audio"}
    assert git(content.root, "status", "--porcelain") == ""


def test_write_renames_open_shorts_and_leaves_posted_ones(content):
    root = content.root
    posted, still_open = (root / "shorts" / "demo" / s / "scene.json" for s in ("01-posted", "02-open"))
    before = posted.read_bytes()
    report = tidy.tidy(content, write=True)
    assert report.ok, report.text()
    assert posted.read_bytes() == before
    now = still_open.read_text()
    for new in ("assets/characters/cat/cat_sit.png", '"rice_pot"', "assets/characters/cat/cat_run_{i}.png", '"old_road_night"',
                "assets/audio/music/slow_walk.wav", '"door_slam"'):
        assert new in now, new
    assert "animals" not in now and "old-road" not in now and '\n "series"' in now            # the layout is kept
    assert 'cat = "assets/characters/cat/cat_sit.png" }   # mine' in (root / "kpstudio.toml").read_text()
    assert '"note": "kept",  "layers"' in (root / "assets/backgrounds/old_road_night.json").read_text()
    assert (root / "assets/audio/music/slow_walk.txt").is_file() and (root / "assets/props/food/Big-Fish.png").is_file()
    assert (root / "assets/reference/x/Cat Old.png").is_file()
    assert git(root, "status", "--porcelain") == "" and git(root, "rev-list", "--count", "HEAD").strip() == "2"
    assert all(validate(load_project(root), s)[1].ok for s in ("01-posted", "02-open"))
    assert not tidy.movable(tidy.plan(load_project(root)))


def test_old_names_lead_to_the_moved_files(content):
    assert tidy.tidy(content, write=True).ok
    root, scene = content.root, load_scene(content.root / "shorts/demo/01-posted/scene.json")
    index, loaded = sprites.load(root, content.settings), make_assets(scene, content)
    assert index.ref("Rice-Pot") == "assets/props/food/rice_pot.png" and index.ref("rice_pot") == index.ref("Rice-Pot")
    assert loaded.img("assets/characters/animals/cat_sit.png").getpixel((0, 0)) == (0, 0, 255, 255)
    assert [loaded.img(r).getpixel((0, 0))[0] for r in index.frames("cat_run")] == [255, 0]
    assert loaded.background("old-road")["layers"][0]["image"] == "assets/backgrounds/old_road_night.png"
    assert find_sfx(root, "door-slam") == root / "assets/audio/sfx/door_slam.wav"
    assert len(expand_tracks(scene, root)) == 2
    Image.new("RGBA", (10, 12), "pink").save(root / "assets/characters/animals/cat_sit.png")      # a new file at the old path is itself
    assert sprites.now_at(root, "assets/characters/animals/cat_sit.png") == "assets/characters/animals/cat_sit.png"


def test_a_move_that_breaks_a_short_is_taken_back(content, monkeypatch):
    monkeypatch.setattr(sprites, "moved", lambda root: {})
    monkeypatch.setattr("kpstudio.audio.moved", lambda root: {})
    report = tidy.tidy(content, write=True)
    assert not report.ok and "taken back" in report.text()
    assert git(content.root, "status", "--porcelain") == ""


def test_open_changes_stop_the_write(content):
    toml = content.root / "kpstudio.toml"
    toml.write_text(toml.read_text() + "# half done\n")
    report = tidy.tidy(load_project(content.root), write=True)
    assert not report.ok and "kpstudio.toml" in report.text() and (content.root / "assets/characters/animals/cat_sit.png").is_file()


def test_two_files_never_get_one_name(content):
    for name in ("a-pot.png", "a_pot.png"):
        Image.new("RGBA", (4, 4), "red").save(content.root / "assets/props/food" / name)
    write_wav(content.root / "assets/audio/sfx/door_slam.wav", __import__("numpy").zeros(10))
    items = {i.path.rsplit("/", 1)[-1]: i for i in tidy.plan(content)}
    assert not items["a-pot.png"].new and not items["door-slam.wav"].new and "taken" in " ".join(items["a-pot.png"].problems)
