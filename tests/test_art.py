"""Art: the local cleanup, a run with a fake GPU, and the web Art page. Never calls Modal."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from kpstudio import art
from kpstudio.config import load_project
from kpstudio.web.app import create_app


def raw_png(size: int = 128) -> bytes:
    """A red square on a flat white background, like a model's sprite output."""
    img = Image.new("RGB", (size, size), (255, 255, 255))
    img.paste((228, 59, 68), (size // 4, size // 4, size * 3 // 4, size * 3 // 4))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def fake_gpu(prompt, seeds, model, gpu, volume, strength):
    return [raw_png() for _ in seeds]


def test_pixelize_removes_background_and_snaps_to_palette():
    out = art.pixelize(Image.open(io.BytesIO(raw_png())), grid=16)
    assert out.size == (16, 16)
    assert out.getpixel((0, 0))[3] == 0                      # background gone
    assert out.getpixel((8, 8)) == (228, 59, 68, 255)        # Endesga 32 red kept
    colours = {c[:3] for _, c in out.getcolors() if c[3]}
    assert colours <= set(art.PALETTE)


def test_gen_art_writes_a_run_and_checks_options(project):
    report = art.gen_art(project, "red  box", count=2, seed=7, grid=16, generate=fake_gpu)
    run = next((project.root / "art-out").iterdir())
    assert run.name.endswith("-red-box")
    names = {p.name for p in run.iterdir()}
    assert {"prompt.txt", "seed7_raw.png", "seed8_16px.png", "seed8_16px_x8.png"} <= names
    assert "seed 7: art-out/" in report.text() and "pixel art sprite, red box" in report.text()

    redo = art.pixelize_file(project, f"art-out/{run.name}/seed7_raw.png", grid=8, scene=True)
    assert "seed7_8px.png (8x8)" in redo.text()

    for bad in ({"model": "nope"}, {"count": 9}, {"grid": 4}):
        with pytest.raises(art.ArtError):
            art.gen_art(project, "x", generate=fake_gpu, **bad)
    with pytest.raises(art.ArtError):
        art.gen_art(project, "   ", generate=fake_gpu)


def grid_png(cell: int = 8, cells: int = 128) -> bytes:
    """A sprite drawn on a real pixel grid, off-palette red with one lone white pixel, on white."""
    img = Image.new("RGB", (cells, cells), (255, 255, 255))
    img.paste((220, 60, 70), (40, 30, 90, 110))
    img.paste((20, 20, 30), (40, 30, 90, 32))
    img.putpixel((60, 60), (255, 255, 255))
    buf = io.BytesIO()
    img.resize((cells * cell,) * 2, Image.Resampling.NEAREST).save(buf, format="PNG")
    return buf.getvalue()


def test_kwentong_style_keeps_its_own_pixels_and_locks_props(project):
    pytest.importorskip("proper_pixel_art")
    toml = project.root / "kpstudio.toml"
    base = toml.read_text()
    (project.root / "pal.hex").write_text("ffffff\ne43b44\n181425\n")
    toml.write_text(base + '[art]\ncleanup = "proper"\npalette = "pal.hex"\n')
    p = load_project(project.root)
    sent = []

    def gpu(prompt, seeds, model, gpu, volume, strength):
        sent.append((prompt, model, strength))
        return [grid_png() for _ in seeds]

    art.gen_art(p, "a red box", count=1, seed=1, model="kwentong", strength=80, generate=gpu)
    assert sent == [("kwpx, pixel art, a red box, centered, plain white background", "kwentong", 80)]
    run = next((p.root / "art-out").iterdir())
    sprite = Image.open(run / "seed1_50px.png")
    assert sprite.size == (50, 80) and sprite.getpixel((20, 30)) == (255, 255, 255, 255)   # lone pixel kept
    assert {c[:3] for _, c in sprite.getcolors()} == {(255, 255, 255), (228, 59, 68), (24, 20, 37)}

    art.pixelize_file(p, run / "seed1_raw.png", scene=True)          # model comes from prompt.txt; scene not locked
    assert (220, 60, 70, 255) in {c for _, c in Image.open(run / "seed1_128px.png").getcolors()}
    art.pixelize_file(p, run / "seed1_raw.png", scene=True, lock_scene=True)
    assert (228, 59, 68, 255) in {c for _, c in Image.open(run / "seed1_128px.png").getcolors()}
    art.pixelize_file(p, run / "seed1_raw.png", grid=25)             # a chosen width still works
    assert (run / "seed1_25px.png").is_file()

    rice = Image.new("RGBA", (256, 256), (255, 255, 255, 0))         # white object, already cut out: must stay whole
    rice.paste((255, 255, 255, 255), (64, 64, 192, 192))
    assert art.proper_pixelize(rice, grid=16).getcolors() == [(256, (255, 255, 255, 255))]
    specks = Image.open(io.BytesIO(grid_png())).convert("RGB")
    specks.paste((90, 90, 90), (8, 8, 24, 24))                       # leftover background, not the object
    assert art.object_width(art.remove_background(specks)) == 50 * 8

    for bad in ({"model": "klein-plain", "strength": 80}, {"model": "kwentong", "strength": 500}):
        with pytest.raises(art.ArtError):
            art.gen_art(p, "x", generate=gpu, **bad)
    for line in ('cleanup = "nope"', 'cleanup = "proper"\npalette = "missing.hex"'):
        toml.write_text(base + f"[art]\n{line}\n")
        with pytest.raises(art.ArtError):
            art.gen_art(load_project(project.root), "x", generate=gpu)
    assert len(sent) == 1                                            # bad options never reach the GPU


BATCH = """[[art]]
short = "06-bayad-po"
name = "interior"
prompt = "jeepney interior"
scene = true
count = 1
[[art]]
short = "08-unli-rice"
name = "plate"
prompt = "plate of rice"
count = 2
seed = 5
grid = 16
"""


def test_batch_runs_every_prompt_once_and_keeps_partial_work(project):
    file = project.root / "batch.toml"
    file.write_text(BATCH)
    calls = []

    def many(jobs, model, gpu, volume, strength):
        calls.append(jobs)
        for _, seeds in jobs:
            yield [raw_png() for _ in seeds]

    dry = art.gen_batch(project, "batch.toml", dry_run=True, generate=many)
    assert "2 prompt(s), 3 image(s)" in dry.text() and not calls and not (project.root / "art-out").exists()

    report = art.gen_batch(project, "batch.toml", generate=many)
    assert report.ok and len(calls) == 1 and calls[0][1][1] == [5, 6]
    names = {p.name.split("-", 2)[2]: p for p in (project.root / "art-out").iterdir()}
    assert set(names) == {"06-bayad-po-interior", "08-unli-rice-plate"}
    assert (names["08-unli-rice-plate"] / "seed6_16px_x8.png").is_file()

    def breaks(jobs, model, gpu, volume, strength):
        yield [raw_png()]
        raise art.ArtError("Modal: gone")

    report = art.gen_batch(project, "batch.toml", generate=breaks)
    assert not report.ok and "1 of 2 prompt(s)" in report.text() and "Not made: 08-unli-rice-plate" in report.text()


def test_batch_file_is_checked_before_the_gpu(project):
    def never(*args):
        raise AssertionError("generated")

    file = project.root / "batch.toml"
    for text in ("", "nope", BATCH.replace("prompt =", "promt =", 1), BATCH.replace("count = 1", "count = 9"),
                 BATCH.replace('name = "plate"', ""), BATCH + BATCH, 'model = "nope"\n' + BATCH):
        file.write_text(text)
        with pytest.raises(art.ArtError):
            art.gen_batch(project, "batch.toml", generate=never)
    for path in ("missing.toml", "../outside.toml", "kpstudio.txt", ""):
        with pytest.raises(art.ArtError):
            art.gen_batch(project, path, generate=never)


def test_web_art_page(project, monkeypatch):
    monkeypatch.setattr(art, "modal_generate", fake_gpu)
    client = TestClient(create_app(project.root), base_url="http://127.0.0.1:8765")
    assert "What will be sent" in client.get("/art").text and "No art yet." in client.get("/art?view=drafts").text      # Make opens first without drafts

    result = client.post("/art/new", data={"kind": "prop", "subject": "red box", "count": "1", "size": "16", "seed": ""}).json()
    assert result["ok"], result["text"]
    page = client.get("/art").text
    run = next((project.root / "art-out").iterdir()).name
    preview = next(name for name in (project.root / "art-out" / run).iterdir() if name.name.endswith("_x8.png")).name
    assert f"/art/media/{run}/{preview}" in page and "_raw.png" in page and "Kwentong style" in page
    assert client.get(f"/art/media/{run}/{preview}").status_code == 200
    assert client.get(f"/art/media/{run}/..%2Fprompt.txt").status_code == 404
    assert client.get("/art/media/..%2F..%2Fkpstudio.toml/x.png").status_code == 404
    assert not client.post("/art/new", data={"kind": "prop", "subject": "x", "seed": "abc"}).json()["ok"]
    assert client.post("/art/new", data={"prompt": "x"}, headers={"Origin": "https://evil.example"}).status_code == 403


def test_batch_reference_images_reach_the_gpu_enlarged_on_white(project):
    file = project.root / "batch.toml"
    file.write_text(BATCH.replace('grid = 16', 'grid = 16\nrefs = ["box", "assets/strip.png"]'))
    seen = []

    def many(jobs, model, gpu, volume, strength, refs=None):
        seen.append(refs)
        for _, seeds in jobs:
            yield [raw_png() for _ in seeds]

    assert "refs 2" in art.gen_batch(project, "batch.toml", dry_run=True, generate=many).text()
    assert art.gen_batch(project, "batch.toml", generate=many).ok
    first, second = seen[0]
    assert first == [] and len(second) == 2
    box = Image.open(io.BytesIO(second[0]))
    assert box.size == (250, 500) and box.getpixel((0, 0)) == (200, 50, 50)   # 10x20 sprite at 25x, no smoothing
    run = next(p for p in (project.root / "art-out").iterdir() if p.name.endswith("plate"))
    assert "refs: box, assets/strip.png" in (run / "prompt.txt").read_text()

    def never(*args, **kwargs):
        raise AssertionError("generated")

    for refs in ('["missing"]', '["../outside.png"]', '[1]', '["a", "b", "c", "d", "e"]'):
        file.write_text(BATCH.replace('grid = 16', f'grid = 16\nrefs = {refs}'))
        with pytest.raises(art.ArtError):
            art.gen_batch(project, "batch.toml", generate=never)
    file.write_text('model = "sdxl"\n' + BATCH.replace('grid = 16', 'grid = 16\nrefs = ["box"]'))
    with pytest.raises(art.ArtError, match="no reference"):
        art.gen_batch(project, "batch.toml", generate=never)
