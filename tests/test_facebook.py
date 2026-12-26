"""Facebook sign-in, Page choice and Reels, against a fake Meta. conftest.py blocks the real one."""

import json
import logging
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest
from fastapi.testclient import TestClient

from kpstudio import encode, series, shorts, vault
from kpstudio.upload import UploadError, facebook, secrets, youtube
from kpstudio.web.app import create_app

import test_upload
from test_upload import LOCAL, REF, later, note_of
from test_upload_panel import settle

google, ready_for_google = test_upload.google, test_upload.ready
APP_SECRET, USER, LONG, PAGE = "app-SECRET-1", "user-SECRET-2", "long-SECRET-3", "page-SECRET-4"
WHERE = "https://rupload.facebook.com/video-upload/v27.0/77"
BYTES = bytes(range(256)) * 40
ASKED = {"asked": "on", "facebook": "on", "fb_sound": "studio"}
GOOD = facebook.Movie(14.0, (1080, 1920), 30.0, True)


class Meta:
    """Answers like Meta's login, Graph and upload addresses."""

    def __init__(self):
        self.calls, self.got, self.reels, self.faults = [], b"", [], []
        self.granted, self.finish_fault, self.token_dead = list(facebook.SCOPES), None, False
        self.processing = {"status": "complete"}
        self.reel: dict = {}             # what a read back says

    def __call__(self, method, url, headers, body=None, timeout=60):
        self.calls.append((method, url))

        def ok(data, status=200):
            return youtube.Reply(status, {}, json.dumps(data).encode())

        where = urlsplit(url)
        if url == WHERE:
            assert headers["Authorization"] == f"OAuth {PAGE}" and int(headers["offset"]) == len(self.got) and int(headers["file_size"]) >= 1
            data, fault = body.read(), self.faults.pop(0) if self.faults else None
            if isinstance(fault, int):
                self.got += data[:fault]
                raise ConnectionResetError
            if fault:
                return ok(fault, 400)
            self.got += data
            return ok({"success": True})
        assert where.hostname == "graph.facebook.com"
        path, form = where.path.removeprefix(f"/{facebook.VERSION}/"), dict(parse_qsl(where.query or (body or b"").decode()))
        if path == "oauth/access_token":
            assert form["client_secret"] == APP_SECRET
            return ok({"access_token": LONG if form.get("grant_type") == "fb_exchange_token" else USER})
        if path == "me/permissions":
            return ok({"data": [{"permission": p, "status": "granted" if p in self.granted else "declined"} for p in facebook.SCOPES]})
        if path == "me/accounts":
            assert form["access_token"] == LONG                                  # else the Page token would end within hours
            return ok({"data": [{"id": "5", "name": "Kwentong Pixel", "access_token": PAGE, "tasks": ["CREATE_CONTENT"]},
                                {"id": "6", "name": "Other", "access_token": "other-SECRET-5", "tasks": ["CREATE_CONTENT"]},
                                {"id": "7", "name": "Only looking", "access_token": "x", "tasks": ["ANALYZE"]}]})
        assert form.pop("access_token") == PAGE
        if self.token_dead:
            return ok({"error": {"code": 190, "message": f"Malformed access token {PAGE}"}}, 400)
        if form.get("fields", "").startswith("published"):
            assert method == "GET"
            return ok(self.reel) if self.reel else ok({"error": {"code": 100, "message": "no such Reel"}}, 400)
        if path == "77":
            return ok({"status": {"video_status": "processing", "processing_phase": self.processing, "uploading_phase": {
                "status": "in_progress", "bytes_transfered": len(self.got)}, "publishing_phase": {"publish_status": "draft"} if self.reels else {}}})
        assert path == "5/video_reels"
        if form["upload_phase"] == "start":
            self.got = b""
            return ok({"video_id": "77", "upload_url": WHERE})
        if self.finish_fault == "lost":
            self.finish_fault = "used"
            self.reels.append(form)
            raise ConnectionResetError
        if self.finish_fault == "used":
            return ok({"error": {"code": 100, "message": "already published"}}, 400)
        self.reels.append(form)
        return ok({"success": True})


@pytest.fixture
def meta(monkeypatch):
    fake = Meta()
    monkeypatch.setattr(facebook, "send", fake)
    monkeypatch.setattr(facebook.time, "sleep", lambda s: None)
    facebook._choice.clear()
    return fake


@pytest.fixture
def ready(ready_for_google, monkeypatch):
    """The short of test_upload, planned in 10 days, whose stand-in MP4 counts as a good Reel."""
    env = secrets.folder(ready_for_google) / secrets.ENV
    env.write_text(env.read_text() + f"FACEBOOK_APP_ID=123\nFACEBOOK_APP_SECRET={APP_SECRET}\n")
    monkeypatch.setattr(facebook, "measure", lambda movie, mtime: GOOD)
    monkeypatch.setattr(encode, "with_stereo", lambda movie, out, silent: movie)
    plan_in(ready_for_google, 10)
    return ready_for_google


def plan_in(project, days: int) -> str:
    day = str((datetime.now(UTC) + timedelta(days=days)).date())
    vault.set_fields(shorts.resolve(project, REF).note, {"planned_date": day})
    return day


def sign_in(project) -> str:
    state = parse_qs(urlsplit(facebook.begin(project, "x")).query)["state"][0]
    facebook.finish(project, state, "code")
    facebook.pick(project, "5")
    return state


def send(project, **changes):
    return facebook.upload(project, REF, lambda text: None, facebook.Answers(ai=False, sound="studio"), **changes)


def starts(meta) -> int:
    return sum(method == "POST" and url.endswith("/video_reels") for method, url in meta.calls)


def test_sign_in_asks_for_three_permissions_and_its_state_works_once(ready, meta):
    url = facebook.begin(ready, "http://localhost:8765/connections/facebook/callback")
    query = parse_qs(urlsplit(url).query)
    assert query["scope"] == ["pages_show_list,pages_read_engagement,pages_manage_posts"] and APP_SECRET not in url
    with pytest.raises(UploadError, match="already used"):
        facebook.finish(ready, "made-up", "code")
    state = sign_in(ready)
    with pytest.raises(UploadError, match="already used"):
        facebook.finish(ready, state, "code")
    kept = secrets.load(ready, facebook.NAME)
    assert kept and kept["token"] == PAGE and LONG not in json.dumps(kept) and "other" not in json.dumps(kept)
    with pytest.raises(UploadError, match="too old"):                            # the list is gone after the choice
        facebook.pick(ready, "6")
    meta.granted.remove("pages_manage_posts")
    with pytest.raises(UploadError, match="allow pages_manage_posts"):
        sign_in(ready)


def test_connections_page_end_to_end_without_leaks(ready, meta, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    client = TestClient(create_app(ready.root), base_url=LOCAL, follow_redirects=False)
    seen = [client.get("/connections").text]
    assert "http://localhost:8765/connections/facebook/callback" in seen[0]      # Meta takes no 127.0.0.1
    assert client.post("/connections/facebook/connect", headers={"Origin": "https://evil.example"}).status_code == 403
    state = parse_qs(urlsplit(client.post("/connections/facebook/connect").headers["location"]).query)["state"][0]
    back = client.get("/connections/facebook/callback", params={"state": state, "code": "abc"})
    assert back.status_code == 303 and back.headers["location"] == "/connections"
    seen.append(client.get("/connections").text)
    assert 'value="5" required> Kwentong Pixel' in seen[1] and 'value="6"' in seen[1] and "Only looking" not in seen[1]
    assert client.post("/connections/facebook/page", data={"page": "5"}).status_code == 303
    seen += [client.get("/connections").text, client.post(f"/action/{REF}/upload", data=ASKED).text, client.get(f"/short/{REF}").text]
    assert "Connected to the Page Kwentong Pixel" in seen[2] and ">Scheduled<" in seen[4]
    meta.token_dead = True
    seen.append(client.post(f"/action/{REF}/upload", data=ASKED | {"again": "77"}).text)
    assert "Reconnect Facebook" in seen[5] and facebook.connection(ready).state == "ended"
    seen.append(client.post("/connections/facebook/disconnect").text)
    assert facebook.connection(ready).state == "off" and client.post("/connections/other/connect").status_code == 404
    assert "SECRET" not in "".join([*seen, caplog.text, *capsys.readouterr(), (secrets.folder(ready) / secrets.TOKENS).read_text()])


def test_a_scheduled_reel_fills_the_note(ready, meta):
    sign_in(ready)
    planned = plan_in(ready, 10)
    assert send(ready).ok and meta.got == BYTES
    reel = meta.reels[0]
    assert reel["description"].startswith("He bstruts/b xxx") and "\n\nA walk  a run.\n\nDance by Ana" in reel["description"]
    assert reel["video_state"] == "SCHEDULED" and "is_ai_generated" not in reel and reel["description"].endswith("#pixelart #shorts #tikbalang")
    assert int(reel["scheduled_publish_time"]) == int(datetime.fromisoformat(f"{planned}T18:00:00+08:00").timestamp())
    note = note_of(ready)
    assert (note["facebook_id"], note["facebook_status"], note["facebook_sound"], note["facebook_ai"]) == ("77", "scheduled", "studio", "false")
    again = send(ready)
    assert not again.ok and "already on Facebook" in again.text() and len(meta.reels) == 1
    assert send(ready, again="77").ok and len(meta.reels) == 2


def test_a_dance_starts_unticked_and_as_a_draft(ready, meta, google):
    sign_in(ready)
    test_upload.sign_in(ready)
    client = TestClient(create_app(ready.root), base_url=LOCAL)
    box = 'name="fb_draft" id="fb-draft"'
    page = client.get(f"/short/{REF}").text
    assert f"{box}>" in page and 'name="facebook" checked>' in page
    dance = shorts.resolve(ready, REF).folder / "dance.json"
    dance.write_text("{}")
    page = client.get(f"/short/{REF}").text
    assert f"{box} checked>" in page and 'name="facebook">' in page and 'name="youtube" checked>' in page
    dance.unlink()
    path = shorts.details(ready, REF).files["post"]
    text = path.read_text(encoding="utf-8")
    path.write_text(text + "\n**Audio:** the export is silent, timed to 112 BPM.\n", encoding="utf-8")
    assert 'name="facebook">' in client.get(f"/short/{REF}").text                 # silent, without a dance file
    path.write_text(text, encoding="utf-8")
    assert client.post(f"/action/{REF}/upload", data=ASKED | {"fb_draft": "on"}).json()["ok"]
    assert meta.reels[0]["video_state"] == "DRAFT" and "scheduled_publish_time" not in meta.reels[0] and note_of(ready)["facebook_status"] == "draft"
    vault.set_fields(shorts.resolve(ready, REF).note, {"planned_date": ""})
    assert box not in client.get(f"/short/{REF}").text                          # a draft anyway, so nothing to ask


def add_time(project, value: str) -> None:
    note = shorts.resolve(project, REF).note
    text = note.read_bytes().decode()
    note.write_bytes(text.replace("status: ", f"planned_time: {value}\r\nstatus: ", 1).encode())


def test_both_platforms_use_the_planned_time(ready, meta, google):
    sign_in(ready)
    test_upload.sign_in(ready)
    planned = plan_in(ready, 10)
    add_time(ready, '"19:30"')
    assert "19:30" in TestClient(create_app(ready.root), base_url=LOCAL).get(f"/short/{REF}").text
    assert send(ready).ok and youtube.upload(ready, REF).ok
    assert google.video["status"]["publishAt"] == f"{planned}T19:30:00+08:00"
    assert int(meta.reels[0]["scheduled_publish_time"]) == int(datetime.fromisoformat(f"{planned}T19:30:00+08:00").timestamp())


def test_facebook_can_have_its_own_date(ready, meta, google):
    sign_in(ready)
    test_upload.sign_in(ready)
    planned = plan_in(ready, 10)
    own = str((datetime.now(UTC) + timedelta(days=12)).date())
    assert not series.set_fields(ready, REF, {"facebook_time": "2pm"}).ok
    assert series.set_fields(ready, REF, {"facebook_date": own, "facebook_time": "14:00"}, commit=False).ok
    assert send(ready).ok and youtube.upload(ready, REF).ok
    assert google.video["status"]["publishAt"] == f"{planned}T18:00:00+08:00"
    assert int(meta.reels[0]["scheduled_publish_time"]) == int(datetime.fromisoformat(f"{own}T14:00:00+08:00").timestamp())
    assert note_of(ready)["facebook_publish_at"] == f"{own} 14:00"
    vault.set_fields(shorts.resolve(ready, REF).note, {"status": "posted", "posted_facebook": "2026-12-20"})
    d = shorts.details(ready, REF)
    assert facebook.plan(ready, d, "77").when is None                            # a second copy never posts itself
    vault.set_fields(d.short.note, {"facebook_id": "", "posted_facebook": "", "posted_youtube": "yes"})
    assert facebook.plan(ready, d).when is not None                              # posted elsewhere is no reason to hold it back


def test_a_wrong_planned_time_is_not_guessed(ready):
    add_time(ready, "7pm")
    d = shorts.details(ready, REF)
    assert "'7pm' must look like" in facebook.plan(ready, d).problem and "'7pm' must look like" in youtube.plan(ready, d).problem


@pytest.mark.parametrize("days, why", [(30, "at most 29 days"), (-1, "has passed"), (None, "no planned date")])
def test_these_become_drafts(ready, meta, days, why):
    sign_in(ready)
    if days is None:
        vault.set_fields(shorts.resolve(ready, REF).note, {"planned_date": ""})
    else:
        plan_in(ready, days)
    assert why in facebook.plan(ready, shorts.details(ready, REF)).why
    assert send(ready).ok and meta.reels[0]["video_state"] == "DRAFT" and "scheduled_publish_time" not in meta.reels[0]
    assert note_of(ready)["facebook_status"] == "draft"


@pytest.mark.parametrize("movie, says", [((2.9, (1080, 1920), 30.0), "2.9 seconds"), ((91.0, (1080, 1920), 30.0), "3 to 90"),
                                         ((14.0, (1080, 1350), 30.0), "9:16"), ((14.0, (270, 480), 30.0), "540x960"), ((14.0, (1080, 1920), 12.0), "frames a second")])
def test_a_video_that_does_not_fit_is_not_sent(ready, meta, monkeypatch, movie, says):
    sign_in(ready)
    monkeypatch.setattr(facebook, "measure", lambda path, mtime: facebook.Movie(movie[0], movie[1], movie[2], True))
    calls = len(meta.calls)
    report = send(ready)
    assert not report.ok and says in report.text() and len(meta.calls) == calls


def test_never_more_than_thirty_in_a_day(ready, meta, monkeypatch):
    sign_in(ready)
    for _ in range(facebook.LIMIT):
        facebook.count(ready, "5")
    calls = len(meta.calls)
    report = send(ready)
    assert not report.ok and "30 Reels" in report.text() and len(meta.calls) == calls
    facebook.disconnect(ready)                                                   # a new sign-in does not reset the count
    sign_in(ready)
    assert not send(ready).ok
    later(monkeypatch, hours=24, minutes=1)
    assert send(ready).ok and len(facebook.recent(ready, "5")) == 1


def test_a_broken_upload_goes_on_with_the_same_reel(ready, meta):
    sign_in(ready)
    meta.faults = [4000, {"debug_info": {"retriable": True, "type": "PartialRequestError", "message": "x"}}]
    assert send(ready).ok and meta.got == BYTES and starts(meta) == 2            # one start, one finish

    vault.set_fields(shorts.resolve(ready, REF).note, {"facebook_id": ""})
    meta.reels, meta.faults = [], [3000] + [0] * facebook.TRIES
    with pytest.raises(UploadError, match="press Upload again"):
        send(ready)
    meta.faults = []
    assert send(ready).ok and meta.got == BYTES and starts(meta) == 4 and len(meta.reels) == 1


def test_a_lost_last_answer_makes_no_second_reel(ready, meta):
    sign_in(ready)
    meta.finish_fault = "lost"
    with pytest.raises(UploadError, match="did not answer"):
        send(ready)
    assert "facebook_id" not in note_of(ready)
    assert send(ready).ok and len(meta.reels) == 1 and note_of(ready)["facebook_id"] == "77"


def test_a_video_facebook_cannot_use_is_cleared_from_the_note(ready, meta):
    sign_in(ready)
    meta.processing = {"status": "not_started", "error": {"message": "Resolution too low."}}
    report = send(ready)
    assert not report.ok and "Resolution too low" in report.text() and not note_of(ready)["facebook_id"]


def test_both_platforms_from_one_button(ready, meta, google):
    sign_in(ready)
    test_upload.sign_in(ready)
    client = TestClient(create_app(ready.root), base_url=LOCAL)
    page = client.get(f"/short/{REF}").text
    assert 'name="facebook" checked' in page and 'name="youtube" checked' in page and page.count("It goes public by itself on") >= 2
    google.token_error, both = "", ASKED | {"youtube": "on", "sound": "studio", "not_for_kids": "on", "fb_ai": "on"}
    meta.faults = [{"debug_info": {"retriable": False, "type": "ProcessingFailedError", "message": "bad file"}}]
    client.post(f"/action/{REF}/upload", data=both | {"background": "on"})
    result = settle(client)
    assert not result["ok"] and "bad file" in result["text"] and google.video     # one that fails does not stop the other
    page = client.get(f"/short/{REF}").text
    assert ">Failed<" in page and ">Scheduled<" in page and 'name="youtube"' not in page
    assert client.post(f"/action/{REF}/upload", data=ASKED | {"fb_ai": "on"}).json()["ok"] and meta.reels[-1]["is_ai_generated"] == "true"
    sent = len(google.calls)
    assert client.post(f"/action/{REF}/upload", data=both | {"only": "facebook", "again": "77"}).json()["ok"] and len(google.calls) == sent
    assert client.post(f"/action/{REF}/forget-facebook", data={"video": "77"}).json()["ok"]
    note = note_of(ready)
    assert not note["facebook_id"] and note["youtube_id"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
@pytest.mark.parametrize("silent", [True, False])
def test_the_copy_has_stereo_sound_and_the_same_picture(tmp_path, silent):
    movie, out = tmp_path / "a.mp4", tmp_path / "render" / "b.mp4"
    encode.ffmpeg("-f", "lavfi", "-i", "color=red:s=90x160:r=30:d=4", "-f", "lavfi", "-i", "sine=r=44100:d=4", "-shortest", str(movie))
    before = movie.read_bytes()
    encode.with_stereo(movie, out, silent)

    def probe(path, what):
        return subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-show_entries", what, "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout.split()

    assert probe(out, "stream=codec_name,sample_rate,channels")[1] == "aac,48000,2" and movie.read_bytes() == before
    assert probe(out, "stream=nb_read_packets")[0] == probe(movie, "stream=nb_read_packets")[0]
    made = facebook.measure(out, out.stat().st_mtime_ns)
    assert made.sound and abs(made.seconds - 4) < 0.1
    level = subprocess.run(["ffmpeg", "-i", str(out), "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
    assert ("max_volume: -91" in level) is silent
