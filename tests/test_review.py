"""To check page: each thing that waits on the owner shows up, and leaves once it is dealt with."""

import json
import os

from kpstudio import gallery, review, shorts, vault
from kpstudio.hook import HOOK_FILE

from test_gallery import add_run, client_for
from test_phase3 import NOTE, add_note

SLUG = "02-lost-in-the-mall"
EXTRA = ("\r\n## Shot list\r\n| Shot | Action |\r\n| --- | --- |\r\n| s1 | <b>Strut</b> |\r\n"
         "\r\n## Checklist\r\n- [x] Script final\r\n- [ ] Reviewed on a phone\r\n")
BATCH = f'[[art]]\nshort = "{SLUG}"\nname = "shops"\ncount = 3\nprompt = "mall shops"\n'


def names(project):
    r = review.waiting(project)
    return {k for k in ("scripts", "hooks", "batches", "art", "previews", "checklists") if getattr(r, k)}


def test_items_appear_and_leave(project):
    note = add_note(project.root, NOTE + EXTRA)
    short = shorts.resolve(project, SLUG)
    client = client_for(project)
    assert names(project) == set() and "Nothing to check" in client.get("/review").text   # hook not checked yet

    short.folder.mkdir(parents=True)
    verdict = {"level": "warn", "hook": "He struts through a mall.", "lines": ["  1. pass: ok", "  3. warn: unclear joke"]}
    (short.folder / HOOK_FILE).write_text(json.dumps(verdict))
    (project.root / "shorts" / "art-02.toml").write_text(BATCH)
    assert names(project) == {"scripts", "hooks", "batches", "checklists"}
    page = client.get("/review").text
    for text in ("Strut past shops", "&lt;b&gt;Strut", "3. warn: unclear joke", "1 prompts, 3 images", "Reviewed on a phone", "obsidian://open?path="):
        assert text in page, text
    assert "1. pass: ok" not in page and "Script final" not in page

    assert client.post(f"/action/demo/{SLUG}/status", data={"status": "scripted"}).json()["ok"]
    assert names(project) == {"hooks", "batches", "checklists"}

    run = f"20261224-100000-{SLUG}-shops"
    add_run(project, run, "model: klein\nprompt: mall shops\n", (1, 2))
    assert names(project) == {"hooks", "art", "checklists"}
    assert f"/art/media/{run}/seed1_16px_x8.png" in client.get("/review").text
    gallery.set_mark(project, run, "seed1", "keep")
    assert names(project) == {"hooks", "checklists"}

    vault.set_fields(note, {"status": "posted"})
    assert names(project) == set()


def test_preview_waits_until_approved(project, make_short):
    make_short()
    add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test").replace("status: idea", "status: animated"), "01 Test.md")
    out = project.root / "exports" / "demo" / "01-test"
    out.mkdir(parents=True)
    (out / "01-test.mp4").write_bytes(b"x")
    assert names(project) == {"previews"} and "Watch the video" in client_for(project).get("/review").text
    scene = project.root / "shorts" / "demo" / "01-test" / "scene.json"
    for age, outdated in ((-100, False), (100, True)):
        t = (out / "01-test.mp4").stat().st_mtime + age
        os.utime(scene, (t, t))
        assert review.waiting(project).previews[0].outdated is outdated
    (project.root / "shorts" / "demo" / "01-test" / "golden.json").write_text("{}")
    assert names(project) == set()
