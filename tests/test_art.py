"""Art: the local cleanup, a run with a fake GPU, and the web Art page. Never calls Modal."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from kpstudio import art
from kpstudio.web.app import create_app


def raw_png(size: int = 128) -> bytes:
    """A red square on a flat white background, like a model's sprite output."""
    img = Image.new("RGB", (size, size), (255, 255, 255))
    img.paste((228, 59, 68), (size // 4, size // 4, size * 3 // 4, size * 3 // 4))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def fake_gpu(prompt, seeds, model, gpu, volume):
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

    def many(jobs, model, gpu, volume):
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

    def breaks(jobs, model, gpu, volume):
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
    assert "No art yet." in client.get("/art").text

    result = client.post("/art/new", data={"prompt": "red box", "count": "1", "grid": "16", "seed": ""}).json()
    assert result["ok"], result["text"]
    page = client.get("/art").text
    run = next((project.root / "art-out").iterdir()).name
    preview = next(name for name in (project.root / "art-out" / run).iterdir() if name.name.endswith("_x8.png")).name
    assert f"/art/media/{run}/{preview}" in page
    assert client.get(f"/art/media/{run}/{preview}").status_code == 200
    assert client.get(f"/art/media/{run}/..%2Fprompt.txt").status_code == 404
    assert client.get(f"/art/media/..%2F..%2Fkpstudio.toml/x.png").status_code == 404
    assert not client.post("/art/new", data={"prompt": "x", "seed": "abc"}).json()["ok"]
    assert client.post("/art/new", data={"prompt": "x"}, headers={"Origin": "https://evil.example"}).status_code == 403
