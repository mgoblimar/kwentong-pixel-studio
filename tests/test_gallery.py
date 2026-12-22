"""Art gallery: filters, review marks that outlive a restart, and settings to reuse."""

import json

from fastapi.testclient import TestClient
from PIL import Image

from kpstudio import art, gallery
from kpstudio.web.app import create_app

from test_phase3 import NOTE, add_note

SCENE = "20261221-100000-02-lost-in-the-mall-shops"
OLD = "20261220-100000-red-box"


def client_for(project):
    return TestClient(create_app(project.root), base_url="http://127.0.0.1:8765")


def add_run(project, name, prompt_txt, seeds=(7,), cleaned=True):
    folder = project.root / "art-out" / name
    folder.mkdir(parents=True)
    (folder / "prompt.txt").write_text(prompt_txt)
    for seed in seeds:
        Image.new("RGB", (64, 64), (9, 9, 9)).save(folder / f"seed{seed}_raw.png")
        if cleaned:
            Image.new("RGBA", (16, 20)).save(folder / f"seed{seed}_16px.png")
            Image.new("RGBA", (128, 160)).save(folder / f"seed{seed}_16px_x8.png")
    return folder


def two_runs(project):
    add_note(project.root)
    new = add_run(project, SCENE, "model: kwentong\nstrength: 80\nseeds: [7, 8]\ngrid: own\nscene: True\n"
                                  "prompt: kwpx, pixel art, mall shops: night\n", (7, 8), cleaned=False)
    old = add_run(project, OLD, "model: klein\nseeds: [7]\nprompt: a red box\n")
    (project.root / "art-out" / "lora").mkdir()                       # a folder without raw images is not a run
    return new, old


def test_filters_and_unknown_details(project):
    two_runs(project)
    client = client_for(project)

    def seen(query):
        page = client.get("/art" + query).text
        return {name for name in (SCENE, OLD) if f'data-id="{name}/seed7"' in page}

    assert seen("") == {SCENE, OLD}
    for query in ("?style=kwentong", "?kind=scene", "?short=02-lost-in-the-mall", "?day=2026-12-21", "?q=night+MALL"):
        assert seen(query) == {SCENE}, query
    for query in ("?style=klein", "?kind=unknown", "?short=none", "?day=2026-12-20", "?q=red"):
        assert seen(query) == {OLD}, query
    assert seen("?style=klein&kind=scene") == set() and "No images match" in client.get("/art?q=nothing").text
    page = client.get("/art").text
    assert "raw only" in page and "type unknown" in page
    old = next(r for r in gallery.runs(project, []) if r.name == OLD)
    assert (old.kind, old.strength, old.width) == ("unknown",) * 3 and old.items[0].cleaned_size == (16, 20)


def test_marks_survive_a_restart_and_never_touch_images(project):
    folder, _ = two_runs(project)
    images = {p.name: p.read_bytes() for p in folder.glob("*.png")}

    def mark(value, run=SCENE, image="seed7", **headers):
        return client_for(project).post("/art/mark", data={"run": run, "image": image, "mark": value}, headers=headers)

    assert mark("reject").json()["ok"] and mark("keep", image="seed8").json()["ok"]
    assert json.loads((folder / "review.json").read_text()) == {"seed7": "reject", "seed8": "keep"}
    tile = f'data-id="{SCENE}/seed7"'
    fresh = client_for(project)                                       # a new app, as after a restart
    assert tile not in fresh.get("/art").text and tile in fresh.get("/art?review=reject").text
    assert tile not in fresh.get("/art?review=none").text and f"{SCENE}/seed8" in fresh.get("/art?review=keep").text
    assert f'"id": "{SCENE}/seed7"' in fresh.get(f"/art?open={SCENE}/seed7").text      # a direct link still opens it
    assert {p.name: p.read_bytes() for p in folder.glob("*.png")} == images

    assert mark("").json()["ok"] and tile in client_for(project).get("/art").text
    for bad in (mark("love"), mark("keep", image="seed9"), mark("keep", run="../shorts"), mark("keep", image="../x")):
        assert not bad.json()["ok"]
    assert mark("keep", Origin="https://evil.example").status_code == 403
    (folder / "review.json").write_text("{damaged")
    assert not mark("keep").json()["ok"] and (folder / "review.json").read_text() == "{damaged"
    assert client_for(project).get("/art").status_code == 200


def test_reuse_fills_the_form_without_doubling_the_template(project):
    two_runs(project)
    new, old = gallery.runs(project, [])
    values = gallery.reuse(new, "8")
    assert (values["prompt"], values["scene"], values["strength"], values["seed"], values["grid"]) == ("mall shops: night", True, "80", "8", "")
    assert art.plan(art.settings(project), values["prompt"], scene=True, model="kwentong").prompt == new.prompt
    assert gallery.reuse(old, "7")["raw_prompt"]                      # no template found: sent as is
    page = client_for(project).get(f"/art?form={SCENE}/seed8").text
    assert ">mall shops: night</textarea>" in page and 'value="8"' in page


def test_copy_draft_into_a_short_never_overwrites(project):
    two_runs(project)
    client = client_for(project)
    art_folder = project.root / "shorts" / "demo" / "02-lost-in-the-mall" / "art"

    def copy(image=f"{OLD}/seed7", short="demo/02-lost-in-the-mall", name="box"):
        return client.post("/art/copy", data={"image": image, "short": short, "name": name}).json()

    done = copy()
    assert done["ok"] and '"sprite": "./art/box.png"' in done["text"]
    assert (art_folder / "box.png").read_bytes() == (project.root / "art-out" / OLD / "seed7_16px.png").read_bytes()
    (art_folder / "box.png").write_bytes(b"mine")
    assert "already exists" in copy()["text"] and (art_folder / "box.png").read_bytes() == b"mine"
    assert "no cleaned version" in copy(image=f"{SCENE}/seed7", name="shop")["text"]
    for bad in (dict(name="../out"), dict(name="a/b"), dict(name="c:x"), dict(image="../shorts/seed7"), dict(short="nope"), dict(short="")):
        assert not copy(**{"name": "fresh", **bad})["ok"], bad
    assert [p.name for p in art_folder.iterdir()] == ["box.png"]
    assert gallery.copy_draft(project, f"{OLD}/seed7", "02-lost-in-the-mall").ok and (art_folder / "red_box.png").is_file()
    assert gallery.copy_name("20261221-200325-06-bayad-po-lola", "06-bayad-po") == "lola"
