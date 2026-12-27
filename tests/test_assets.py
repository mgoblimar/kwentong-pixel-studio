"""Assets page: what is listed, who uses it, and that nothing outside assets/ is served."""

import subprocess
from datetime import date

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from kpstudio import assets, assetview
from kpstudio.web.app import create_app

from conftest import scene_dict


@pytest.fixture
def filled(project, make_short):
    root = project.root / "assets"
    for name in ("props/coin.png", "props/spare.png", "characters/hero/hero_run_0.png", "characters/hero/hero_wave.png", "characters/hero/hero_jump_1.png", "characters/hero/hero_sit.png",
                 "backgrounds/yard_wall.png", "reference/old/coin.png", "reference/old/far.png", ".cache/hidden.png"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (12, 20), (200, 40, 40, 255)).save(root / name)
    (root / "backgrounds" / "yard.json").write_text('{"layers": [{"image": "assets/backgrounds/yard_wall.png"}, {"image": "assets/reference/old/far.png"}]}')
    (root / "palettes").mkdir(exist_ok=True)
    (root / "palettes" / "two.hex").write_text("07060d\nff0000\n")
    folder = make_short(scene_dict(shots=[{"id": "a", "start_s": 0, "end_s": 2, "background": "yard",
                                           "actors": [{"sprite": "coin", "x": 1, "y": 1}]}]))
    (folder / "effects.py").write_text('raise SystemExit("never run")\nHERO = "assets/characters/hero/hero_"\ndef f(ctx, i):\n    ctx.img(HERO + "wave.png"), ctx.img(f"{HERO}jump_{i}.png")\n'
                                       '    return ctx.img(f"hero_run_{i}"), ctx.img(f"assets/props/{i}.png")\n')
    return project


def test_listing_and_use(filled):
    found = {a.path: a for a in assets.listing(filled)}
    short = ("demo/01-test",)
    assert "assets/.cache/hidden.png" not in found
    for path in ("assets/props/coin.png", "assets/backgrounds/yard_wall.png", "assets/reference/old/far.png"):
        assert found[path].named == short, path
    assert found["assets/characters/hero/hero_wave.png"].named == short       # constant + text
    for path in ("assets/characters/hero/hero_run_0.png", "assets/characters/hero/hero_jump_1.png"):
        assert (found[path].named, found[path].maybe) == ((), short), path
    for path in ("assets/props/spare.png", "assets/reference/old/coin.png", "assets/characters/hero/hero_sit.png"):
        assert not found[path].named and not found[path].maybe, path        # a folder-only pattern counts for nothing
    assert found["assets/props/coin.png"].size == (12, 20)
    assert found["assets/palettes/two.hex"].colors == ("#07060d", "#ff0000")


def test_page_filters_and_files_stay_inside(filled):
    client = TestClient(create_app(filled.root), base_url="http://127.0.0.1:8765")
    page = client.get("/assets").text
    assert "assets/props/coin.png" in page and "assets/reference/old/far.png" not in page and "12 x 20 px" in page
    assert "assets/reference/old/far.png" in client.get("/assets?group=reference").text
    spare = client.get("/assets?used=none&group=props").text
    assert "assets/props/spare.png" in spare and "assets/props/coin.png" not in spare
    assert "No assets match" in client.get("/assets?q=zzz").text

    assert client.get("/assets/file/props/coin.png").headers["content-type"] == "image/png"
    Image.new("RGB", (2, 2)).save(filled.root / "secret.png")
    outside = (filled.root / "secret.png").as_posix()
    for bad in ("%2e%2e/secret.png", "props/%2e%2e/%2e%2e/secret.png", "..%5csecret.png", outside, "/" + outside,
                "palettes/two.hex", "backgrounds/yard.json", ".cache/hidden.png", "props", "props/none.png", "props/coin.png%00"):
        assert client.get("/assets/file/" + bad).status_code == 404, bad


def test_an_animation_is_one_tile_and_filters_narrow(filled):
    Image.new("RGBA", (12, 20), (1, 2, 3, 255)).save(filled.root / "assets/characters/hero/hero_run_1.png")
    tiles, today = assetview.tiles(assets.listing(filled)), date.today()
    run = next(t for t in tiles if t.name == "hero_run")
    assert len(run.frames) == 2 and run.animated and run.character == "hero"

    def names(query):
        return [t.name for t in assetview.apply(tiles, assetview.Filters.from_query(query), today)]
    assert names("motion=animated") == ["hero_run"]
    assert set(names("type=props")) == {"coin.png", "spare.png"} == set(names("group=props"))
    assert names("type=props&use=none") == ["spare.png"] and names("type=props&short=demo/01-test") == ["coin.png"]
    assert names("category=none&series=demo") == ["coin.png"] and names("size=scene") == []
    assert "coin.png" in names("format=bad") and "hero_wave.png" not in names("format=bad")
    assert set(names("source=reference")) == {"coin.png", "far.png"} and names("added=week&q=wave") == ["hero_wave.png"]
    f = assetview.Filters.from_query("type=props&type=audio&q=x&nobody=1")
    assert assetview.Filters.from_query(f.to_query()) == f and f.toggle("type", "audio").type == ("props",)


def test_tags_are_saved_and_only_the_catalog_is_committed(filled):
    root = filled.root
    for args in (("init", "-q"), ("config", "user.email", "t@example.com"), ("config", "user.name", "t")):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    catalog = root / "assets/catalog.toml"
    mine = '# my list\n[[asset]]\npath = "assets/props/spare.png"\ntags = ["old"]   # why\n\n[[asset]]\npath = "assets/props/coin.png"\ntags = ["a"]\nmine = 1\n'
    catalog.write_text(mine)
    client = TestClient(create_app(root), base_url="http://127.0.0.1:8765")

    def save(path, tags, source="", credit=""):
        return client.post("/assets/tags", data={"path": path, "tags": tags, "source": source, "credit": credit}).json()
    assert save("assets/props/coin.png", "Gold,  shiny , gold", "drawn", 'Me "too"')["ok"]
    found = assets.catalog(filled)
    assert found["assets/props/coin.png"] == assets.Entry(("gold", "shiny"), "drawn", 'Me "too"') and found["assets/props/spare.png"].tags == ("old",)
    assert "# my list" in catalog.read_text() and "# why" in catalog.read_text() and "mine = 1" in catalog.read_text()
    assert subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True).stdout.split() == ["assets/catalog.toml"]
    assert save("assets/characters/hero/hero_wave.png", "wave")["ok"] and "assets/props/coin.png" in client.get("/assets?tag=gold&source=drawn").text
    assert save("assets/props/spare.png", "")["ok"] and "spare" not in catalog.read_text()
    kept = catalog.read_text()
    for path, source in (("assets/../kpstudio.toml", ""), ("assets/props/none.png", ""), ("assets/props/coin.png", "stolen")):
        assert not save(path, "x", source)["ok"]
    assert catalog.read_text() == kept
    catalog.write_text("[[asset]\n")
    assert "catalog.toml" in client.get("/assets").text and not save("assets/props/coin.png", "x")["ok"]
