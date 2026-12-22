"""Assets page: what is listed, who uses it, and that nothing outside assets/ is served."""

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from kpstudio import assets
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
