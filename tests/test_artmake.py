"""Art, Make: the prompt shown is the prompt sent, examples, new batch files and Copy to assets. Never calls Modal."""

import json
import subprocess
import tomllib

import pytest
from PIL import Image

from kpstudio import art, artmake, assets, gallery

from test_art import fake_gpu
from test_gallery import OLD, SCENE, add_run, client_for, two_runs
from test_phase3 import add_note

KEPT = "20261223-100000-mango"


@pytest.fixture
def git(project):
    def run(*args):
        return subprocess.run(["git", "-C", str(project.root), *args], capture_output=True, text=True, check=True).stdout
    for args in (("init", "-q"), ("config", "user.email", "t@example.com"), ("config", "user.name", "t"), ("config", "core.autocrlf", "false")):
        run(*args)
    return run


def kept_run(project, name=KEPT, extra="kind: prop\nsubject: a mango tree\ndetails: thick trunk\n"):
    folder = add_run(project, name, f"model: kwentong\nstrength: default\nseeds: [7]\ngrid: 64\nscene: False\n{extra}"
                                    "prompt: kwpx, pixel art, a mango tree, thick trunk, centered, plain white background\n")
    (folder / "review.json").write_text('{"seed7": "keep"}')
    return folder


def test_the_preview_is_what_is_sent(project, monkeypatch):
    sent = []

    def gpu(prompt, seeds, model, gpu, volume, strength, refs=None):
        sent.append((prompt, len(refs or [])))
        return fake_gpu(prompt, seeds, model, gpu, volume, strength)
    monkeypatch.setattr(art, "modal_generate", gpu)
    client = client_for(project)
    for model in art.MODELS:
        for kind in artmake.KINDS:
            form = {"kind": kind, "model": model, "subject": " a  {red} box", "details": "", "setting": "at dawn", "size": "16", "count": "1"}
            shown = client.get("/art/preview", params=form).json()
            assert client.post("/art/new", data=form).json()["ok"]
            template = art.MODELS[model]["scene" if kind == "background" else "sprite"]
            assert shown["prompt"] == sent[-1][0] == template.format(p="a {red} box, at dawn"), (model, kind)
    raw = {"kind": "prop", "model": "klein-plain", "raw_prompt": "on", "prompt": "just this", "subject": "not this", "size": "16", "count": "1", "refs": "box"}
    assert client.get("/art/preview", params=raw).json()["prompt"] == "just this"
    before = len(sent)
    dry = client.post("/art/new", data={**raw, "dry_run": "on"}).json()
    assert dry["ok"] and "nothing generated" in dry["text"] and "49 s and $0.01" in dry["text"] and len(sent) == before
    assert client.post("/art/new", data=raw).json()["ok"] and sent[-1] == ("just this", 1)
    for bad in ({"subject": ""}, {"kind": "nope"}, {"model": "sdxl", "refs": "box"}, {"size": "other", "grid": ""}):
        assert client.get("/art/preview", params={"kind": "prop", "subject": "x", "model": "klein", "size": "48", **bad}).json()["problem"], bad


def test_sizes_and_reuse_keep_the_parts(project):
    proper = {**art.DEFAULTS, "cleanup": "proper"}
    assert [artmake.grid_of(proper, m, "scene") for m in ("kwentong", "klein-plain")] == [0, 128] and artmake.grid_of(proper, "kwentong", "48") == 48
    kept_run(project)
    page = client_for(project).get(f"/art?form={KEPT}/seed7").text
    assert ">a mango tree</textarea>" in page and ">thick trunk</textarea>" in page and 'value="64" checked' in page
    assert [p["name"] for p in artmake.pictures(project, "BO")] == ["box"] and artmake.picture(project, "assets/../../x.png") is None


def test_drafts_group_by_short_and_kind(project):
    two_runs(project)
    kept_run(project)
    found = [(r, r.items) for r in gallery.runs(project, ["02-lost-in-the-mall"])]
    assert [title for title, _ in gallery.grouped(found, "kind", {})] == ["Props", "Backgrounds", "Type unknown"]
    assert [(t, len(r)) for t, r in gallery.grouped(found, "short", {"02-lost-in-the-mall": "02 Lost"})] == [("02 Lost", 1), ("Not linked to a short", 2)]
    assert "Not linked to a short" in client_for(project).get("/art?view=drafts&group=short").text


def test_save_as_example_only_adds_to_the_end(project, git):
    two_runs(project)
    kept_run(project)
    old = kept_run(project, "20261223-110000-old", extra="")
    client, own = client_for(project), project.root / "art" / "examples.toml"

    def save(image, kind="prop"):
        return client.post("/art/example", data={"image": image, "kind": kind}).json()
    own.parent.mkdir()
    mine = b'# mine\r\n[[example]]\r\nkind = "effect"   # why\r\nprompt = "smoke"\r\nmodel = "klein"'
    own.write_bytes(mine)
    assert save(f"{KEPT}/seed7")["ok"] and save(f"{old.name}/seed7")["ok"]
    assert own.read_bytes().startswith(mine) and git("ls-files").split() == ["art/examples.toml"]
    _, first, second = artmake.examples(project)[0]
    assert (first["subject"], first["details"], first["model"], first["size"]) == ("a mango tree", "thick trunk", "kwentong", "64")
    assert first["draft"] == f"art-out/{KEPT}/seed7_16px.png" and second["prompt"].startswith("kwpx, ") and not second["subject"]
    page = client.get("/art?view=make").text
    assert page.index("thick trunk") < page.index("a plate of white rice")
    saved = own.read_bytes()
    for image, kind in ((f"{KEPT}/seed7", "prop"), (f"{OLD}/seed7", "prop"), (f"{old.name}/seed7", ""), ("../x/seed7", "prop")):
        assert not save(image, kind)["ok"], image
    assert own.read_bytes() == saved
    own.write_text("[[example]\n")
    assert "cannot be read" in client.get("/art?view=make").text and not save(f"{KEPT}/seed7")["ok"] and own.read_text() == "[[example]\n"


def test_new_batch_writes_a_file_that_art_batch_takes(project):
    add_note(project.root)
    client, file = client_for(project), project.root / "shorts" / "demo" / "art-02-10.toml"
    slug = "02-lost-in-the-mall"
    rows = [{"short": slug, "name": "yard", "kind": "background", "subject": 'a "big" yard', "setting": "morning", "size": "scene", "lock_scene": "on", "count": "4", "seed": "5"},
            {"short": slug, "name": "tree", "kind": "prop", "raw_prompt": "on", "prompt": "mangga, niño", "size": "64", "refs": "box|assets/strip.png"}]

    def save(rows=rows, **form):
        return client.post("/art/save-batch", data={"rows": json.dumps(rows), "series": "demo", "from": "2", "to": "10", "model": "klein", "strength": "80", **form}).json()
    for bad in (dict(rows=[]), {"from": "x"}, {"to": "1"}, {"series": "../x"}, {"model": "sdxl"}, dict(rows=rows + rows[:1]), dict(rows=[{**rows[0], "short": "nope"}])):
        assert not save(**bad)["ok"] and not file.exists(), bad
    done = save()
    assert done["ok"] and "2 prompt(s), 6 image(s)" in done["text"], done["text"]
    dry = art.gen_batch(project, "shorts/demo/art-02-10.toml", dry_run=True)
    assert dry.ok and 'pixel art, a "big" yard, morning, 16-bit' in dry.text() and "refs 2 - mangga, niño" in dry.text()
    data = tomllib.loads(file.read_text(encoding="utf-8"))
    assert (data["model"], data["strength"], data["art"][0]["seed"], data["art"][0]["grid"], data["art"][1]["raw_prompt"]) == ("klein", 80, 5, 128, True)
    before = file.read_bytes()
    assert "already exists" in save()["text"] and file.read_bytes() == before
    assert "shorts/demo/art-02-10.toml" in client.get("/art?view=batches").text


def test_copy_to_assets_follows_the_format(project, git):
    two_runs(project)
    run = kept_run(project)
    client, root = client_for(project), project.root
    Image.new("RGBA", (4, 4), (1, 2, 3, 255)).save(root / "assets" / "mango_old.png")
    (root / "assets" / "catalog.toml").write_text('# list\n[[asset]]\npath = "assets/box.png"\ntags = ["b"]\n')

    def copy(name="mango_tree", kind="prop", category="nature", image=f"{KEPT}/seed7"):
        return client.post("/art/asset", data={"image": image, "kind": kind, "category": category, "name": name}).json()
    for bad in (dict(name="Mango tree"), dict(name="mango"), dict(name="mango_old"), dict(name="../../mango_x"), dict(category="cars"), dict(kind=""),
                dict(kind="character", category="reference", name="../../../x"), dict(kind="character", category="raw", name="raw_a"),
                dict(kind="background", name="yard_big"), dict(image=f"{SCENE}/seed7")):
        assert not copy(**bad)["ok"], bad
    assert not list((root / "assets").rglob("mango_t*")) and not git("ls-files")

    assert client.get("/art/asset-path?kind=prop&category=nature&name=mango_tree").json() == {"path": "assets/props/nature/mango_tree.png", "problems": []}
    assert copy()["ok"]
    out = root / "assets/props/nature/mango_tree.png"
    assert out.read_bytes() == (run / "seed7_16px.png").read_bytes()
    assert set(git("ls-files").split()) == {"assets/catalog.toml", "assets/props/nature/mango_tree.png"}
    catalog = root / "assets/catalog.toml"
    entry = tomllib.loads(catalog.read_text())["asset"][1]
    assert entry["source"] == "generated" and entry["prompt"].startswith("kwpx, pixel art, a mango tree") and catalog.read_text().startswith("# list\n")
    out.write_bytes(b"mine")
    assert "this file already exists" in copy()["text"] and out.read_bytes() == b"mine"

    assert assets.set_entry(project, "assets/props/nature/mango_tree.png", "", "", "").ok           # clearing the tags keeps the prompt with its own file
    rows = tomllib.loads(catalog.read_text())["asset"]
    assert "prompt" not in rows[0] and rows[1]["path"].endswith("mango_tree.png") and rows[1]["prompt"] == entry["prompt"]
