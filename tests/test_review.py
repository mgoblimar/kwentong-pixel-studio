"""Why a short waits on the owner: each reason shows up on the board and the short's page, and leaves once it is dealt with."""

import json
import os
import re

import pytest

from kpstudio import board, gallery, posting, review, shorts, vault
from kpstudio.hook import HOOK_FILE

from test_gallery import add_run, client_for
from test_phase3 import NOTE, add_note

SLUG = "02-lost-in-the-mall"
PAGE = f"/short/demo/{SLUG}"
EXTRA = ("\r\n## Shot list\r\n| Shot | Action |\r\n| --- | --- |\r\n| s1 | <b>Strut</b> |\r\n"
         "\r\n## Checklist\r\n- [x] Script final\r\n- [ ] Reviewed on a phone\r\n")
BATCH = f'[[art]]\nshort = "{SLUG}"\nname = "shops"\ncount = 3\nprompt = "mall shops"\n'


def labels(project, slug=SLUG):
    """What reasons() says; the board's kept row has to say the same."""
    found = review.reasons(project, shorts.resolve(project, slug))
    row = next(r for r in board.rows(project) if r.short.slug == slug)
    assert list(row.reasons) == found and row.mine is bool(found)
    return {r.key: r.label for r in found}


def test_reasons_appear_and_leave(project):
    note = add_note(project.root, NOTE + EXTRA)
    short = shorts.resolve(project, SLUG)
    client = client_for(project)
    assert labels(project) == {} and 'id="waiting" title="Waiting on you" hidden' in client.get("/").text     # hook not checked yet

    short.folder.mkdir(parents=True)
    verdict = {"level": "warn", "hook": "He struts through a mall.", "lines": ["  1. pass: ok", "  3. warn: unclear joke"]}
    (short.folder / HOOK_FILE).write_text(json.dumps(verdict))
    assert labels(project) == {"script": "Approve script", "hook": "Hook: warn", "checklist": "Checklist 1"}
    page = client.get(PAGE).text
    for text in ("Approve script</button>", "Strut past shops", "&lt;b&gt;Strut", "3. warn: unclear joke", "Reviewed on a phone", "obsidian://open?path="):
        assert text in page, text
    assert "1. pass: ok" not in page and "Script final" not in page
    page = client.get("/?reason=hook").text
    assert f'<a class="badge hook" href="{PAGE}#steps">Hook: warn</a>' in page and f'href="{PAGE}#note">Checklist 1</a>' in page
    assert "1<span class=\"hide\"> waiting on you" in page and f'href="{PAGE}"' not in client.get("/?reason=art").text

    assert client.post(f"/action/demo/{SLUG}/status", data={"status": "scripted"}).json()["ok"]
    assert set(labels(project)) == {"hook", "checklist"}

    run = f"20261224-100000-{SLUG}-shops"
    add_run(project, run, "model: klein\nprompt: mall shops\n", (1, 2))
    assert labels(project)["art"] == "Pick art"
    assert f'href="/art?short={SLUG}&amp;review=none">Pick art</a>' in client.get("/").text
    gallery.set_mark(project, run, "seed1", "keep")
    assert set(labels(project)) == {"hook", "checklist"}

    vault.set_fields(note, {"status": "posted"})
    assert labels(project) == {}


def test_preview_waits_until_approved(project, make_short):
    make_short()
    add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test").replace("status: idea", "status: animated"), "01 Test.md")
    out = project.root / "exports" / "demo" / "01-test"
    out.mkdir(parents=True)
    (out / "01-test.mp4").write_bytes(b"x")
    assert labels(project, "01-test") == {"watch": "Watch"}
    scene = project.root / "shorts" / "demo" / "01-test" / "scene.json"
    for age, outdated in ((-100, False), (100, True)):
        t = (out / "01-test.mp4").stat().st_mtime + age
        os.utime(scene, (t, t))
        page = client_for(project).get("/short/demo/01-test").text
        assert "Preview to watch" in page and ("The scene changed after this video was made" in page) is outdated
    (project.root / "shorts" / "demo" / "01-test" / "golden.json").write_text("{}")
    assert labels(project, "01-test") == {}


def test_a_dance_waits_and_only_that_short_gets_the_tab(project):
    add_note(project.root)
    add_note(project.root, name="03 Dance.md")
    folder = shorts.resolve(project, "03-dance").folder
    assert labels(project, "03-dance") == {}
    client = client_for(project)
    assert "Add a dance video" in client.get("/short/demo/03-dance").text and 'id="dance"' not in client.get("/short/demo/03-dance").text
    (folder / "ref").mkdir(parents=True)
    (folder / "ref" / "clip.mp4").write_bytes(b"x")                  # the row is read again though only ref/ changed
    assert labels(project, "03-dance") == {"dance": "Dance"}
    page, other = client.get("/short/demo/03-dance").text, client.get(PAGE).text
    assert 'id="dance"' in page and 'href="#dance"' in page and "Read the video" in page and "Add a dance video" in page
    assert 'id="dance"' not in other and 'href="#dance"' not in other


def test_post_waits_from_the_planned_day(project, monkeypatch):
    note = add_note(project.root)
    zone, _ = posting.clock(project)

    def at(text):
        monkeypatch.setattr(posting, "clock", lambda project: (zone, posting.when(text).replace(tzinfo=zone)))

    at("2026-12-19 23:59")
    vault.set_fields(note, {"planned_date": "2026-12-20"})
    assert labels(project) == {}
    at("2026-12-20 00:00")                                           # no file changed, only the clock
    assert labels(project) == {"post": "Post"}
    vault.set_fields(note, {"status": "posted", "posted_youtube": "2026-12-20", "posted_tiktok": "yes"})
    assert labels(project) == {"post": "Post"}
    assert f'href="{PAGE}#upload">Post</a>' in client_for(project).get("/").text
    vault.set_fields(note, {"skip_platforms": "[facebook]"})
    assert labels(project) == {}


def test_batches_not_run_yet(project):
    add_note(project.root)
    (project.root / "shorts").mkdir()
    (project.root / "shorts" / "art-02.toml").write_text(BATCH)
    client = client_for(project)
    page = client.get("/art?view=batches").text
    assert "shorts/art-02.toml" in page and "1 prompts, 3 images" in page and "dry_run=on" in page
    assert 'data-confirm="Generate 3 images on Modal now?">Run on Modal</button>' in page and "shorts/art-02.toml" not in client.get("/art").text
    add_run(project, f"20261224-100000-{SLUG}-shops", "model: klein\nprompt: mall shops\n")
    page = client.get("/art?view=batches").text
    assert "shorts/art-02.toml" not in page and "No batch is waiting" in page


def test_the_old_tab_leads_to_the_board(project):
    add_note(project.root)
    client = client_for(project)
    moved = client.get("/review", follow_redirects=False)
    assert moved.is_redirect and moved.headers["location"] == "/?mine=1"
    page = client.get("/review").text
    assert "To check" not in page and 'data-key="quick-mine-yes" href="/" aria-current' in page and "No shorts match" in page       # nothing waits
    # the browser keeps the #section, so the script on the board sends it on
    script = client.get("/static/board.js").text
    old = dict(re.findall(r'"?([a-z-]+)"?: "(\w+)"', script.split("const OLD = {")[1].split("}")[0]))
    assert set(old) == {"previews", "to-post", "dances", "add-video", "danced", "scripts", "hooks", "drafts", "checklists"} and set(old.values()) == set(review.KEYS)


@pytest.mark.parametrize("query", ["mine=1", "mine=yes"])
def test_both_spellings_of_waiting_on_me(query):
    assert board.Filters.from_query(query).mine == ("yes",)
