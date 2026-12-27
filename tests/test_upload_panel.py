"""The Upload panel: saving post.md, the cards, the answers and background uploads. Google is faked as in test_upload."""

import html
import re
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from kpstudio import encode, make, post, shorts, vault
from kpstudio.upload import panel, youtube
from kpstudio.web.app import create_app

import test_upload
from test_upload import LOCAL, REF, later, note_of, sign_in

google, ready = test_upload.google, test_upload.ready      # the same fixtures

# the real post.md of tikbalang/06-bayad-po
BAYAD_PO = """# 06 Bayad po: post draft

**Title:** Driver's still waiting for his fare 🐴

**Description:** A tikbalang jeepney driver waits, one hoof stretched back, while a coin makes its slow trip down the aisle in this silent pixel-art short.

**Hashtags:** #pixelart #shorts #tikbalang #jeepney #filipinofolklore

**Source note:** not needed.

**Audio:** original music and sound effects (made for this short). Swap in a platform sound if you like.
"""

ASKED = {"asked": "on", "youtube": "on", "not_for_kids": "on", "sound": "studio"}


def post_file(project):
    return project.root / "exports" / "demo" / "01-test" / "post.md"


def words(project, **changes) -> dict:
    text = post_file(project).read_text(encoding="utf-8")
    return {"seen": post.version(text), "title": "New title", "caption": "One.\n\nTwo.", "hashtags": "a, #b b"} | changes


def web(project) -> TestClient:
    return TestClient(create_app(project.root), base_url=LOCAL)


def settle(client) -> dict:
    for _ in range(200):
        state = client.get("/status").json()
        if not state["running"]:
            return state["last"]
        time.sleep(0.02)
    raise AssertionError("the upload did not end")


def test_text_is_saved_and_the_rest_stays(ready):
    client, before = web(ready), post.parts(post_file(ready).read_text(encoding="utf-8"))
    assert client.post(f"/action/{REF}/post-text", data=words(ready)).json()["ok"]
    saved = post_file(ready).read_text(encoding="utf-8")
    assert post.parts(saved) == before | {"Title": "New title", "Description": "One.\n\nTwo.", "Hashtags": "#a #b"}
    assert saved.startswith("# 01 Test: post draft") and saved.count(post.MARK) == 1
    assert youtube.video_text(saved)["description"].startswith("One.\n\nTwo.\n\nDance by Ana")
    client.post(f"/action/{REF}/post-text", data=words(ready, title="Again"))
    assert post_file(ready).read_text(encoding="utf-8").count(post.MARK) == 1


def test_copy_caption_has_only_title_description_and_hashtags(ready):
    post_file(ready).write_text(BAYAD_PO, encoding="utf-8")
    page = web(ready).get(f"/short/{REF}").text
    copied = html.unescape(re.search(r'<pre id="caption-text" hidden>(.*?)</pre>', page, re.S)[1])
    assert copied == ("Driver's still waiting for his fare 🐴\n\n"
                      "A tikbalang jeepney driver waits, one hoof stretched back, while a coin makes its slow trip down the aisle in this silent pixel-art short.\n\n"
                      "#pixelart #shorts #tikbalang #jeepney #filipinofolklore")
    assert 'data-copy="caption-text"' in page
    assert post.caption("**Title:** TODO\n\n**Description:** One.\nTwo.\n\n**Dance credit:** Ana") == "One.\nTwo."
    post_file(ready).write_text("**Title:** TODO\n", encoding="utf-8")
    assert 'data-copy="caption-text"' not in web(ready).get(f"/short/{REF}").text


@pytest.mark.parametrize("change, says", [({"seen": "old"}, "changed somewhere else"), ({"title": " "}, "cannot be empty"),
                                          ({"title": "x" * 101}, "may have 100"), ({"caption": "a\n**Audio:** b"}, "look like")])
def test_a_refused_save_changes_nothing(ready, change, says):
    before = post_file(ready).read_bytes()
    result = web(ready).post(f"/action/{REF}/post-text", data=words(ready, **change)).json()
    assert not result["ok"] and says in result["text"] and post_file(ready).read_bytes() == before


def test_own_words_survive_a_rewrite_until_the_owner_says_so(ready):
    client = web(ready)
    client.post(f"/action/{REF}/post-text", data=words(ready))
    before = post_file(ready).read_bytes()
    assert not make.write_post(ready, REF).ok and post_file(ready).read_bytes() == before                 # CLI and MCP
    scene = shorts.details(ready, REF).scene
    assert scene and post.write(ready, scene, post_file(ready).parent, force=False)[0] and post_file(ready).read_bytes() == before      # make
    assert 'data-send="replace=on"' in client.get(f"/short/{REF}").text
    assert "own edits" not in client.post(f"/action/{REF}/post", data={"replace": "on"}).json()["text"]


def test_background_upload_with_answers(ready, google):
    sign_in(ready)
    client = web(ready)
    page = client.get(f"/short/{REF}").text
    assert "Upload to selected" in page and ">Not sent<" in page and "Facebook" in page and 'id="share-tiktok"' in page
    form = ASKED | words(ready) | {"background": "on", "ai_content": "on"}
    assert client.post(f"/action/{REF}/upload", data=form).json()["started"]
    assert settle(client)["ok"]
    assert google.video["snippet"]["title"] == "New title"                       # the text on the page was saved first
    assert google.video["status"]["selfDeclaredMadeForKids"] is False and google.video["status"]["containsSyntheticMedia"] is True
    note = note_of(ready)
    assert (note["made_for_kids"], note["ai_content"], note["upload_sound"]) == ("false", "true", "studio")
    page = client.get(f"/short/{REF}").text
    assert ">Scheduled<" in page and "Upload to selected" not in page and ">Upload again<" in page


def test_never_twice_without_upload_again(ready, google):
    sign_in(ready)
    client = web(ready)
    assert client.post(f"/action/{REF}/upload", data=ASKED).json()["ok"]
    sent = len(google.calls)
    second = client.post(f"/action/{REF}/upload", data=ASKED).json()
    assert not second["ok"] and "already on YouTube" in second["text"] and len(google.calls) == sent
    assert not client.post(f"/action/{REF}/upload", data=ASKED | {"again": "other"}).json()["ok"] and len(google.calls) == sent
    assert client.post(f"/action/{REF}/upload", data=ASKED | {"again": "-vid_1"}).json()["ok"] and len(google.calls) > sent


def test_unticked_and_unasked(ready, google):
    sign_in(ready)
    client = web(ready)
    assert "tick a platform" in client.post(f"/action/{REF}/upload", data={"asked": "on", "sound": "studio"}).json()["text"]
    assert "choose the sound" in client.post(f"/action/{REF}/upload", data=ASKED | {"sound": ""}).json()["text"] and not google.video
    kids = {k: v for k, v in ASKED.items() if k != "not_for_kids"}
    assert client.post(f"/action/{REF}/upload", data=kids).json()["ok"] and google.video["status"]["selfDeclaredMadeForKids"] is True
    assert panel.answers({}) is None                                             # an old page did not ask, so nothing is answered


def test_card_states(ready, google, monkeypatch):
    sign_in(ready)
    client, seen = web(ready), []
    google.faults = [503] * youtube.TRIES
    client.post(f"/action/{REF}/upload", data=ASKED)
    assert ">Failed<" in client.get(f"/short/{REF}").text and "keeps breaking" in client.get(f"/short/{REF}").text
    real = youtube.push
    monkeypatch.setattr(youtube, "push", lambda *a, **k: seen.append(client.get(f"/short/{REF}").text) or real(*a, **k))
    vault.set_fields(shorts.resolve(ready, REF).note, {"planned_date": ""})
    client.post(f"/action/{REF}/upload", data=ASKED)
    assert ">Uploading<" in seen[0] and ">Processing<" in client.get(f"/short/{REF}").text
    later(monkeypatch, hours=2)
    assert ">Sent<" in client.get(f"/short/{REF}").text


def test_sound_starts_silent_only_for_a_dance(ready, google):
    d = shorts.details(ready, REF)
    assert panel.view(ready, d).answers.sound == "studio"
    vault.set_fields(d.short.note, {"upload_sound": "silent"})                   # the last answer wins
    assert panel.view(ready, d).answers.sound == "silent"
    vault.set_fields(d.short.note, {"upload_sound": "studio"})
    (d.short.folder / "dance.json").write_text("{}")                             # but a dance has no studio sound
    assert panel.view(ready, d).answers.sound == "silent"
    sign_in(ready)
    page = web(ready).get(f"/short/{REF}").text
    assert '<option value="studio" disabled>' in page and "this short needs a song" in page


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_silent_sends_a_copy_without_sound(ready, google):
    movie = post_file(ready).with_name("01-test.mp4")
    encode.ffmpeg("-f", "lavfi", "-i", "color=red:s=64x64:d=0.2", "-f", "lavfi", "-i", "sine=d=0.2", "-shortest", str(movie))
    original = movie.read_bytes()
    sign_in(ready)
    assert web(ready).post(f"/action/{REF}/upload", data=ASKED | {"sound": "silent"}).json()["ok"]
    copy = shorts.resolve(ready, REF).folder / "render" / "01-test_silent.mp4"
    assert google.got == copy.read_bytes() and b"mp4a" in original and b"mp4a" not in google.got and movie.read_bytes() == original
    made = copy.stat().st_mtime_ns
    assert encode.without_sound(movie, copy).stat().st_mtime_ns == made and int(made / 1e9) == int(movie.stat().st_mtime)
