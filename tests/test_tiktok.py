"""TikTok sign-in and inbox upload, against a fake TikTok. conftest.py blocks the real one."""

import hashlib
import json
import logging
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest
from fastapi.testclient import TestClient

from kpstudio import shorts
from kpstudio.config import load_project
from kpstudio.upload import UploadError, secrets, tiktok, youtube
from kpstudio.web.app import create_app

import test_upload
from test_upload import LOCAL, REF, later, note_of
from test_upload_panel import settle

ready_for_google = test_upload.ready
SECRET, ACCESS, REFRESH = "client-SECRET-1", "act.access-SECRET-2", "rft.refresh-SECRET-3"
WHERE = "https://open-upload.tiktokapis.com/video/?upload_id=1&upload_token=up-SECRET-4"
HOME = f"{LOCAL}/connections/tiktok/callback"
SENT = "SEND_TO_USER_INBOX"


class TikTok:
    """Answers like TikTok's sign-in, inbox and upload addresses."""

    def __init__(self):
        self.calls, self.got, self.verifier, self.turn = [], b"", None, 0
        self.scope, self.token_error, self.init_error, self.put_status = "user.info.basic,video.upload", "", "", 201
        self.statuses, self.reason = ["PROCESSING_UPLOAD", SENT], ""

    def __call__(self, method, url, headers, body=None, timeout=60):
        self.calls.append(url)

        def ok(data, status=200):
            return youtube.Reply(status, {}, json.dumps(data).encode())

        def block(code="ok", data=None, status=200):
            return ok({"data": data or {}, "error": {"code": code, "message": f"about {ACCESS}{'x' * 40}", "log_id": "2026LOG"}}, status)

        if url == WHERE:
            assert method == "PUT" and "Authorization" not in headers
            self.got = body.read()
            assert headers["Content-Range"] == f"bytes 0-{len(self.got) - 1}/{len(self.got)}"
            return ok({}, self.put_status)
        path = url.removeprefix(tiktok.API)
        if path.startswith("oauth/"):
            form = dict(parse_qsl(body.decode()))
            assert form["client_secret"] == SECRET
            if path == "oauth/revoke/":
                return ok({})
            if self.token_error:
                return ok({"error": self.token_error, "error_description": "no", "log_id": "2026LOG"}, 400)
            if form["grant_type"] == "refresh_token":
                assert form["refresh_token"] == f"{REFRESH}{self.turn}"          # an old one no longer works
            self.verifier, self.turn = form.get("code_verifier", self.verifier), self.turn + 1
            return ok({"access_token": f"{ACCESS}{self.turn}", "refresh_token": f"{REFRESH}{self.turn}", "expires_in": 7200,
                       "refresh_expires_in": 180 * 86400, "scope": self.scope, "open_id": "me", "token_type": "Bearer"})
        assert headers["Authorization"] == f"Bearer {ACCESS}{self.turn}"
        if path == "post/publish/inbox/video/init/":
            if self.init_error:
                return block(self.init_error, status=403)
            self.init = json.loads(body)
            return block(data={"publish_id": "v_inbox_file~v2.1", "upload_url": WHERE})
        assert path == "post/publish/status/fetch/" and json.loads(body) == {"publish_id": "v_inbox_file~v2.1"}
        now = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return block(data={"status": now, "fail_reason": self.reason})


@pytest.fixture
def fake(monkeypatch):
    fake = TikTok()
    monkeypatch.setattr(tiktok, "send", fake)
    monkeypatch.setattr(tiktok.time, "sleep", lambda s: None)
    return fake


@pytest.fixture
def ready(ready_for_google):
    """The short of test_upload, with the setting on."""
    root = ready_for_google.root
    with (root / "kpstudio.toml").open("a") as f:
        f.write("[tiktok]\nenabled = true\n")
    env = secrets.folder(ready_for_google) / secrets.ENV
    env.write_text(env.read_text() + f"TIKTOK_CLIENT_KEY=key1\nTIKTOK_CLIENT_SECRET={SECRET}\n")
    return load_project(root)


def sign_in(project, redirect=HOME) -> dict:
    asked = {k: v[0] for k, v in parse_qs(urlsplit(tiktok.begin(project, redirect)).query).items()}
    assert tiktok.finish(project, asked["state"], "code1") == "Connected to TikTok."
    return asked


def send(project):
    return tiktok.to_inbox(project, REF, lambda text: None)


def test_off_by_default(ready_for_google):
    client = TestClient(create_app(ready_for_google.root), base_url=LOCAL)
    assert "TikTok inbox" not in client.get("/connections").text + client.get(f"/short/{REF}").text
    assert client.post("/connections/tiktok/connect", follow_redirects=False).status_code == 404
    result = client.post(f"/action/{REF}/tiktok-inbox", data={}).json()
    assert not result["ok"] and "off in kpstudio.toml" in result["text"]


def test_sign_in_asks_for_one_permission_and_works_once(ready, fake):
    asked = sign_in(ready)
    assert asked["scope"] == "video.upload" and asked["redirect_uri"] == HOME and asked["client_key"] == "key1"
    assert asked["code_challenge"] == hashlib.sha256(fake.verifier.encode()).hexdigest()
    with pytest.raises(UploadError, match="already used"):
        tiktok.finish(ready, asked["state"], "code1")
    stored = (secrets.folder(ready) / secrets.TOKENS).read_text()
    assert ACCESS not in stored and REFRESH not in stored
    fake.verifier = None
    assert "code_challenge" not in sign_in(ready, "https://vm.example/connections/tiktok/callback") and fake.verifier is None


def test_sign_in_without_the_permission_is_refused(ready, fake):
    fake.scope = "user.info.basic"
    with pytest.raises(UploadError, match="allow video.upload"):
        sign_in(ready)
    assert tiktok.connection(ready).state == "off"


def test_a_video_reaches_the_inbox(ready, fake, caplog):
    caplog.set_level(logging.DEBUG)
    sign_in(ready)
    client = TestClient(create_app(ready.root), base_url=LOCAL)
    assert 'data-action="tiktok-inbox"' in client.get(f"/short/{REF}").text
    client.post(f"/action/{REF}/tiktok-inbox", data={"background": "on"})
    result = settle(client)
    movie = shorts.details(ready, REF).files["mp4"].read_bytes()
    assert result["ok"] and "in your inbox" in result["text"] and fake.got == movie
    assert fake.init == {"source_info": {"source": "FILE_UPLOAD", "video_size": len(movie), "chunk_size": len(movie), "total_chunk_count": 1}}
    note = note_of(ready)
    assert note["tiktok_status"] == "inbox" and note["tiktok_at"] and not note.get("posted_tiktok") and "SECRET" not in caplog.text + str(result)
    assert ">In your inbox<" in client.get(f"/short/{REF}").text
    assert client.post(f"/action/{REF}/tiktok-shared").json()["ok"] and note_of(ready)["tiktok_status"] == "shared"
    assert ">Shared<" in client.get(f"/short/{REF}").text


def test_an_unclear_end_is_not_called_a_success(ready, fake):
    sign_in(ready)
    fake.statuses = ["PROCESSING_UPLOAD"]
    assert "has not said" in send(ready).text() and "tiktok_status" not in note_of(ready)
    fake.statuses, fake.reason = ["FAILED"], "frame_rate_check_failed"
    report = send(ready)
    assert not report.ok and "frame_rate_check_failed" in report.text()


@pytest.mark.parametrize("code, says", [("scope_not_authorized", "scope_not_authorized.*2026LOG"), ("spam_risk_too_many_pending_share", "5 videos"),
                                        ("access_token_invalid", "Reconnect TikTok")])
def test_tiktoks_reason_is_shown_without_a_token(ready, fake, code, says):
    sign_in(ready)
    fake.init_error = code
    with pytest.raises(UploadError, match=says) as stopped:
        send(ready)
    assert "SECRET" not in str(stopped.value) and not fake.got


def test_a_refused_file_is_a_failure(ready, fake):
    sign_in(ready)
    fake.put_status = 400
    with pytest.raises(UploadError, match="did not take the video"):
        send(ready)


def test_refresh_keeps_the_new_refresh_token(ready, fake, monkeypatch):
    sign_in(ready)
    for hours in (3, 6):
        later(monkeypatch, hours=hours)
        assert send(ready).ok
    assert fake.turn == 3
    later(monkeypatch, hours=9)
    fake.token_error = "invalid_grant"
    with pytest.raises(UploadError, match="Reconnect"):
        send(ready)
    assert tiktok.connection(ready).state == "ended"


def test_disconnect_forgets_the_sign_in(ready, fake):
    sign_in(ready)
    assert tiktok.disconnect(ready).ok and tiktok.API + "oauth/revoke/" in fake.calls
    assert tiktok.connection(ready).state == "off"
    with pytest.raises(UploadError, match="Connect TikTok first"):
        send(ready)
