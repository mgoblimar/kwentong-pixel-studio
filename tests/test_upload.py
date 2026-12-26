"""Token store, YouTube sign-in and upload, against a fake Google. conftest.py blocks the real one."""

import json
import logging
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from kpstudio import shorts, vault
from kpstudio.config import load_project
from kpstudio.upload import UploadError, secrets, sound, youtube
from kpstudio.web.app import create_app

from test_phase3 import NOTE, add_note

LOCAL = "http://127.0.0.1:8765"
REF = "demo/01-test"
POST = """# 01 Test: post draft

**Title:** He <b>struts</b> {long}

**Description:** A walk > a run.

**Hashtags:** #pixelart #shorts #tikbalang

**Source note:** not needed.

**Dance credit:** dance by Ana (https://example.com/a)

**Audio:** original
"""
SESSION = "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=abc"
REFRESH, ACCESS, CLIENT_SECRET = "refresh-SECRET-1", "access-SECRET-2", "GOCSPX-SECRET-3"


class Google:
    """Answers like Google's token, revoke and resumable upload addresses."""

    def __init__(self):
        self.calls, self.got, self.size, self.video = [], b"", 0, {}
        self.faults = []                 # one per PUT with bytes: ("cut", n) keeps n bytes then breaks, or a status
        self.pictures, self.picture_status = [], 200
        self.token_error, self.scope, self.dead = "", youtube.SCOPE, False

    def __call__(self, method, url, headers, body=None, timeout=60):
        self.calls.append((method, url, headers))

        def ok(data, status=200, **h):
            return youtube.Reply(status, h, json.dumps(data).encode())

        if url == youtube.TOKEN:
            form = dict(parse_qsl(body.decode()))
            assert form["client_secret"] == CLIENT_SECRET
            if self.token_error:
                return ok({"error": self.token_error, "error_description": "Bad Request"}, 400)
            return ok({"access_token": ACCESS, "expires_in": 3599, "scope": self.scope,
                       **({"refresh_token": REFRESH} if form["grant_type"] == "authorization_code" else {})})
        if url == youtube.REVOKE:
            return ok({})
        assert headers["Authorization"] == f"Bearer {ACCESS}"
        if url.startswith(youtube.THUMBNAILS):
            self.pictures.append((url.removeprefix(youtube.THUMBNAILS), headers["Content-Type"], body.read()))
            return ok({"error": {"message": "no permission for thumbnails"}} if self.picture_status != 200 else {}, self.picture_status)
        if method == "POST":
            self.video, self.size, self.got = json.loads(body), int(headers["X-Upload-Content-Length"]), b""
            return ok({}, location=SESSION)
        assert url == SESSION
        if self.dead:
            self.dead = False
            return ok({}, 404)
        if not headers["Content-Range"].startswith("bytes */"):
            first = int(re.match(r"bytes (\d+)-", headers["Content-Range"]).group(1))
            assert first == len(self.got)
            data, fault = body.read(), self.faults.pop(0) if self.faults else None
            if isinstance(fault, tuple):
                self.got += data[:fault[1]]
                raise ConnectionResetError
            if fault:
                return ok({}, fault)
            self.got += data
        if len(self.got) == self.size:
            return ok({"id": "-vid_1", "status": {"privacyStatus": "private"}})
        return youtube.Reply(308, {"range": f"bytes=0-{len(self.got) - 1}"} if self.got else {}, b"")


@pytest.fixture
def google(monkeypatch):
    fake = Google()
    monkeypatch.setattr(youtube, "send", fake)
    monkeypatch.setattr(youtube.time, "sleep", lambda s: None)
    return fake


@pytest.fixture
def ready(project, make_short, monkeypatch, tmp_path):
    """A short with a video and post.md, and a filled secrets.env."""
    if not secrets.WINDOWS:                                       # stands in for systemd-creds
        monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
        (tmp_path / secrets.CREDENTIAL).write_bytes(secrets.Fernet.generate_key())
    make_short()
    day = (datetime.now(UTC) + timedelta(days=30)).date()
    add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test").replace("status: idea", f"status: idea\r\nplanned_date: {day}"), "01 Test.md")
    out = project.root / "exports" / "demo" / "01-test"
    out.mkdir(parents=True)
    (out / "01-test.mp4").write_bytes(bytes(range(256)) * 40)
    (out / "post.md").write_text(POST.replace("{long}", "x" * 200), encoding="utf-8")
    monkeypatch.setattr(sound, "studio_copy", lambda project, d: (d.files["mp4"], ""))      # the stand-in MP4 has no real sound
    (secrets.prepare(project) / secrets.ENV).write_text(f"YOUTUBE_CLIENT_ID=1-a.apps.googleusercontent.com\nYOUTUBE_CLIENT_SECRET={CLIENT_SECRET}\n")
    return project


def sign_in(project) -> str:
    state = parse_qs(urlsplit(youtube.begin(project, f"{LOCAL}/connections/youtube/callback")).query)["state"][0]
    youtube.finish(project, state, "one-time-code")
    return state


def later(monkeypatch, **delta):
    at = datetime.now(UTC) + timedelta(**delta)
    monkeypatch.setattr(youtube, "now", lambda: at)


def note_of(project) -> dict:
    return vault.fields(vault.read(shorts.resolve(project, REF).note))


def test_store_encrypts_and_never_replaces_the_env_file(ready):
    secrets.save(ready, "youtube", {"refresh_token": REFRESH})
    where = secrets.folder(ready)
    assert secrets.load(ready, "youtube") == {"refresh_token": REFRESH} and secrets.load(ready, "tiktok") is None
    assert "SECRET" not in (where / secrets.TOKENS).read_text()
    secrets.prepare(ready)
    assert CLIENT_SECRET in (where / secrets.ENV).read_text()                    # the owner's file is made once
    if secrets.WINDOWS:
        access = subprocess.run(["icacls", str(where / secrets.TOKENS)], capture_output=True, text=True).stdout
        assert access.count(":(") == 1 and os.environ["USERNAME"].lower() in access.lower()
        (where / secrets.KEY).unlink()
    else:
        assert (where / secrets.TOKENS).stat().st_mode & 0o777 == 0o600 and where.stat().st_mode & 0o777 == 0o700
        os.environ["CREDENTIALS_DIRECTORY"] = str(where)                         # undone by monkeypatch in `ready`
    with pytest.raises(secrets.SecretsError):
        secrets.load(ready, "youtube")
    assert youtube.connection(ready).state == "error" and "Reconnect YouTube" in youtube.connection(ready).text


def test_store_refuses_a_folder_git_would_track(ready):
    root = ready.root
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    toml = root / "kpstudio.toml"
    inside = (root / "secrets").as_posix()
    toml.write_text(toml.read_text() + f'\n[secrets]\ndir = "{inside}"\ndir_windows = "{inside}"\n')
    with pytest.raises(secrets.SecretsError, match="does not ignore"):
        secrets.prepare(load_project(root))
    assert not (root / "secrets" / secrets.ENV).exists()
    (root / ".gitignore").write_text("secrets/\n")
    assert secrets.prepare(load_project(root)).is_dir()


def test_studio_repo_ignores_the_secret_files():
    root = shorts.Path(__file__).parent.parent
    for name in ("secrets/x", secrets.ENV, secrets.TOKENS, secrets.KEY, f"{secrets.TOKENS}.part"):
        assert subprocess.run(["git", "-C", str(root), "check-ignore", "-q", name]).returncode == 0, name
    assert subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "kpstudio/upload/secrets.py"]).returncode == 1


def test_sign_in_asks_for_one_scope_and_its_state_works_once(ready, google, monkeypatch):
    url = youtube.begin(ready, "http://127.0.0.1:8765/connections/youtube/callback")
    query = parse_qs(urlsplit(url).query)
    assert query["scope"] == ["https://www.googleapis.com/auth/youtube.upload"] and query["access_type"] == ["offline"]
    assert CLIENT_SECRET not in url
    with pytest.raises(UploadError, match="already used"):
        youtube.finish(ready, "made-up", "code")
    state = sign_in(ready)
    assert youtube.connection(ready).state == "on"
    with pytest.raises(UploadError, match="already used"):
        youtube.finish(ready, state, "code")

    google.scope = "openid"                                                      # the upload box was not ticked
    with pytest.raises(UploadError, match="tick the box"):
        sign_in(ready)
    old = parse_qs(urlsplit(youtube.begin(ready, "x")).query)["state"][0]
    ahead = youtube.time.monotonic() + youtube.STATE_S + 1
    monkeypatch.setattr(youtube.time, "monotonic", lambda: ahead)
    with pytest.raises(UploadError, match="too old"):
        youtube.finish(ready, old, "code")


def test_the_seven_days(ready, google, monkeypatch):
    sign_in(ready)
    assert "The sign-in ends on" in youtube.connection(ready).text
    later(monkeypatch, days=6, hours=1)
    assert youtube.connection(ready).state == "soon"
    page = TestClient(create_app(ready.root), base_url=LOCAL).get(f"/short/{REF}").text
    assert "ends within a day" in page and 'data-action="upload"' in page

    later(monkeypatch, days=7, minutes=1)
    client = TestClient(create_app(ready.root), base_url=LOCAL)
    assert "Reconnect YouTube" in client.get(f"/short/{REF}").text and 'data-action="upload"' not in client.get(f"/short/{REF}").text
    result = client.post(f"/action/{REF}/upload").json()
    assert not result["ok"] and "Reconnect YouTube" in result["text"]
    assert not any(url.startswith(youtube.VIDEOS) for _, url, _ in google.calls)

    sign_in(ready)                                                               # Reconnect starts a new week
    assert youtube.connection(ready).state == "on"


def test_google_ending_the_sign_in_early(ready, google, monkeypatch):
    sign_in(ready)
    later(monkeypatch, hours=2)                                                  # the access token is old, so it is refreshed
    google.token_error = "invalid_grant"
    with pytest.raises(UploadError, match="Reconnect YouTube"):
        youtube.upload(ready, REF)
    assert youtube.connection(ready).state == "ended"


def test_upload_sends_a_scheduled_private_video_and_fills_the_note(ready, google):
    sign_in(ready)
    report = youtube.upload(ready, REF)
    assert report.ok, report.text()
    snippet, status = google.video["snippet"], google.video["status"]
    assert len(snippet["title"]) == 100 and snippet["title"].startswith("He bstruts/b xxx")
    assert snippet["description"] == "A walk  a run.\n\nDance by Ana (https://example.com/a)\n\n#pixelart #shorts #tikbalang"
    assert snippet["tags"] == ["pixelart", "shorts", "tikbalang"]
    planned = note_of(ready)["planned_date"]
    assert not google.pictures                                                   # no thumbnail.png: YouTube picks a frame
    assert status == {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "publishAt": f"{planned}T18:00:00+08:00"}
    assert google.got == bytes(range(256)) * 40
    note = note_of(ready)
    assert note["youtube_id"] == "-vid_1" and note["youtube_status"] == "scheduled" and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", note["uploaded_at"])
    assert note["youtube_publish_at"] == f"{planned} 18:00"
    assert 'youtube_id: "-vid_1"\r\n' in vault.read(shorts.resolve(ready, REF).note)
    again = youtube.upload(ready, REF)
    assert not again.ok and "already on YouTube" in again.text()


@pytest.mark.parametrize("change", ["past", "soon", "posted", "none"])
def test_these_stay_private_without_a_date(ready, google, monkeypatch, change):
    short = shorts.resolve(ready, REF)
    planned = datetime.fromisoformat(f"{note_of(ready)['planned_date']}T18:00:00+08:00")
    if change == "posted":
        vault.set_fields(short.note, {"posted_youtube": "yes"})
    elif change == "none":
        vault.set_fields(short.note, {"planned_date": ""})
    else:                                                                        # YouTube publishes at once when the time has passed
        monkeypatch.setattr(youtube, "now", lambda: planned + timedelta(minutes=5 if change == "past" else -10))
    sign_in(ready)
    assert youtube.upload(ready, REF).ok
    assert google.video["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False} and note_of(ready)["youtube_status"] == "private"


def test_upload_goes_on_after_breaks(ready, google):
    sign_in(ready)
    google.faults = [("cut", 4000), 503, ("cut", 1000)]
    assert youtube.upload(ready, REF).ok
    assert google.got == bytes(range(256)) * 40
    assert sum(method == "POST" and url == youtube.VIDEOS for method, url, _ in google.calls) == 1


def test_pressing_upload_again_continues_the_same_video(ready, google):
    sign_in(ready)
    google.faults = [("cut", 3000)] + [503] * youtube.TRIES
    with pytest.raises(UploadError, match="press Upload again"):
        youtube.upload(ready, REF)
    assert "youtube_id" not in note_of(ready)
    google.faults = []
    assert youtube.upload(ready, REF).ok

    def starts():
        return sum(method == "POST" and url == youtube.VIDEOS for method, url, _ in google.calls)

    assert google.got == bytes(range(256)) * 40 and starts() == 1

    vault.set_fields(shorts.resolve(ready, REF).note, {"youtube_id": ""})
    google.faults = [503] * youtube.TRIES
    with pytest.raises(UploadError):
        youtube.upload(ready, REF)
    google.faults, google.dead = [], True                                        # Google forgot the session: start over
    assert youtube.upload(ready, REF).ok and starts() == 3


@pytest.mark.parametrize("old, new, says", [
    ("He <b>struts</b> ", "TODO ", "TODO in: Title"), ("dance by Ana", "TODO, dancer not known", "TODO in: Dance credit"),
    ("A walk > a run.", "", "no description")])
def test_unfinished_post_text_is_not_uploaded(ready, google, old, new, says):
    sign_in(ready)
    post = ready.root / "exports" / "demo" / "01-test" / "post.md"
    post.write_text(post.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    report = youtube.upload(ready, REF)
    assert not report.ok and says in report.text() and not google.video


def test_made_for_kids_is_never_assumed(ready, google):
    sign_in(ready)
    note = shorts.resolve(ready, REF).note
    raw = note.read_bytes()
    note.write_bytes(raw.replace(b"status: idea", b"status: idea\r\nmade_for_kids: true"))
    assert youtube.plan(ready, shorts.details(ready, REF)).body["status"]["selfDeclaredMadeForKids"] is True     # the note wins
    note.write_bytes(raw)
    toml = ready.root / "kpstudio.toml"
    toml.write_text(toml.read_text().replace("made_for_kids = false", ""))
    report = youtube.upload(load_project(ready.root), REF)
    assert not report.ok and "made for kids" in report.text() and not google.video


def test_own_thumbnail_is_sent_after_the_wait_and_again(ready, google, monkeypatch):
    sign_in(ready)
    waits = []
    monkeypatch.setattr(youtube.time, "sleep", lambda s: waits.append((s, note_of(ready).get("youtube_id"))))
    picture = shorts.resolve(ready, REF).folder / "thumbnail.png"
    Image.new("RGB", (1080, 1920), (9, 9, 9)).save(picture)
    google.picture_status = 403
    report = youtube.upload(ready, REF)
    assert not report.ok and "no permission for thumbnails" in report.text() and "the video itself is uploaded" in report.text()
    assert waits == [(7.0, "-vid_1")]                                            # the note is written before the wait
    google.picture_status = 200
    client = TestClient(create_app(ready.root), base_url=LOCAL)
    assert "Send thumbnail again" in client.get(f"/short/{REF}").text
    assert client.post(f"/action/{REF}/thumbnail").json()["ok"]
    assert google.pictures[-1] == ("-vid_1", "image/png", picture.read_bytes()) and len(google.pictures) == 2


@pytest.mark.parametrize("size, kind, says", [((1920, 1080), "PNG", "must be 9:16"), ((135, 240), "PNG", "at least 640"),
                                              ((1080, 1920), "JPEG", "not really a png"), (None, "", "cannot be opened")])
def test_a_wrong_thumbnail_stops_the_upload_first(ready, google, size, kind, says):
    sign_in(ready)
    picture = shorts.resolve(ready, REF).folder / "thumbnail.png"
    if size:
        Image.new("RGB", size).save(picture, format=kind)
    else:
        picture.write_bytes(b"not a picture")
    report = youtube.upload(ready, REF)
    assert not report.ok and says in report.text() and not google.video


def test_status_says_when_only_the_thumbnail_is_left(ready, google, monkeypatch):
    sign_in(ready)
    Image.new("RGB", (1080, 1920)).save(shorts.resolve(ready, REF).folder / "thumbnail.png")
    client, seen = TestClient(create_app(ready.root), base_url=LOCAL), []
    monkeypatch.setattr(youtube.time, "sleep", lambda s: seen.append(client.get("/status").json()))
    assert client.post(f"/action/{REF}/upload").json()["ok"]
    assert seen[0]["running"] == f"upload {REF}" and seen[0]["stage"].startswith("Video uploaded")
    assert "stage" not in client.get("/status").json()


def test_a_deleted_video_is_cleared_and_can_be_uploaded_again(ready, google):
    before = vault.read(shorts.resolve(ready, REF).note)
    sign_in(ready)
    assert youtube.upload(ready, REF).ok
    vault.set_fields(shorts.resolve(ready, REF).note, {"posted_youtube": "yes", "youtube_url": "https://x.example/1"})
    client = TestClient(create_app(ready.root), base_url=LOCAL)
    assert 'data-send="video=-vid_1"' in client.get(f"/short/{REF}").text
    assert not client.post(f"/action/{REF}/forget-upload", data={"video": "old"}).json()["ok"]
    youtube.remember(ready, REF, {"session": SESSION, "print": "x"})             # left over from a stop at the wrong moment
    calls = len(google.calls)
    assert client.post(f"/action/{REF}/forget-upload", data={"video": "-vid_1"}).json()["ok"]
    assert len(google.calls) == calls and secrets.load(ready, "youtube")["pending"] == {}
    assert vault.read(shorts.resolve(ready, REF).note) == before.replace("\r\n---\r\n#", "\r\nyoutube_id:\r\nyoutube_status:\r\nyoutube_publish_at:\r\nuploaded_at:\r\nyoutube_url:\r\n---\r\n#")
    assert 'data-action="upload"' in client.get(f"/short/{REF}").text
    assert not client.post(f"/action/{REF}/forget-upload", data={"video": ""}).json()["ok"]
    assert youtube.upload(ready, REF).ok


def test_an_upload_address_elsewhere_gets_no_token(ready, google, monkeypatch):
    sign_in(ready)
    monkeypatch.setattr(youtube, "send", lambda *a, **k: youtube.Reply(200, {"location": "https://evil.example/x"}, b""))
    with pytest.raises(UploadError, match="no upload address"):
        youtube.upload(ready, REF)


def test_connections_page_end_to_end_without_leaks(ready, google, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    client = TestClient(create_app(ready.root), base_url=LOCAL, follow_redirects=False)
    seen = [client.get("/connections").text]
    assert f"{LOCAL}/connections/youtube/callback" in seen[0] and ">Connect<" in seen[0]
    assert client.post("/connections/youtube/connect", headers={"Origin": "https://evil.example"}).status_code == 403

    to = client.post("/connections/youtube/connect", headers={"Origin": LOCAL})
    query = parse_qs(urlsplit(to.headers["location"]).query)
    assert to.status_code == 303 and query["redirect_uri"] == [f"{LOCAL}/connections/youtube/callback"]
    back = client.get("/connections/youtube/callback", params={"state": query["state"][0], "code": "4/abc"})
    assert back.status_code == 303 and back.headers["location"] == "/connections"
    seen.append(client.get("/connections").text)
    assert "The sign-in ends on" in seen[1] and ">Reconnect<" in seen[1] and ">Disconnect<" in seen[1]

    refused = client.get("/connections/youtube/callback", params={"state": query["state"][0], "code": "4/abc"})
    assert refused.status_code == 303
    seen.append(client.get("/connections").text)
    assert "already used" in seen[2] and "already used" not in client.get("/connections").text
    seen += [client.post(f"/action/{REF}/upload").text, client.get(f"/short/{REF}").text, client.post("/connections/youtube/disconnect").text]
    assert "-vid_1" in seen[4] and "is disconnected" in seen[5]
    assert any(url == youtube.REVOKE for _, url, _ in google.calls)
    assert youtube.connection(ready).state == "off"
    seen += [caplog.text, *capsys.readouterr(), repr(youtube.Reply(200, {}, REFRESH.encode()))]
    assert "SECRET" not in "".join(seen)


def test_pages_work_before_any_setup(project, make_short):
    make_short()
    add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test"), "01 Test.md")
    client = TestClient(create_app(project.root), base_url=LOCAL)
    page = client.get("/connections").text
    assert "YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET missing" in page and "/youtube/connect" not in page
    assert client.get(f"/short/{REF}").status_code == 200
    assert not secrets.folder(project).exists()                                  # looking makes no files
