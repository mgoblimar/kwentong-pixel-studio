"""The call to n8n after an export, against a server on this computer."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kpstudio import encode, make, notify
from kpstudio.upload import secrets

SECRET = "s3cret-token"
POST = "**Title:** Hoy\n\n**Description:** Salamat po.\n\n**Hashtags:** #pixelart\n"
NOTE = "---\nseries: demo\nslug: 01-test\nstatus: animated\nplanned_date: 2027-01-05\n---\n# 01 Test\n"


@pytest.fixture
def n8n():
    """seen: (headers, body) per call. status and wait_s set its answer."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            server.seen.append((self.headers, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            time.sleep(server.wait_s)
            try:
                self.send_response(server.status)
                self.end_headers()
            except OSError:
                pass                 # the studio stopped waiting

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.seen, server.status, server.wait_s = [], 200, 0
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def ready(project, make_short, n8n, monkeypatch):
    """A short that can be exported in no time: the frames and ffmpeg are left out."""
    make_short()
    project.settings["n8n"] = {"export_url": f"http://127.0.0.1:{n8n.server_port}/hook"}
    note = project.path("vault") / "Demo Series" / "Shorts" / "01 Test.md"
    note.parent.mkdir(parents=True)
    note.write_text(NOTE, encoding="utf-8")
    out = project.path("exports") / "demo" / "01-test"
    out.mkdir(parents=True)
    (out / "post.md").write_text(POST, encoding="utf-8")
    folder = secrets.folder(project)
    folder.mkdir(parents=True)
    (folder / secrets.ENV).write_text(f"{notify.TOKEN}={SECRET}\n", encoding="utf-8")
    monkeypatch.setattr(make, "render_frames", lambda *a: 60)
    monkeypatch.setattr(make, "contact_sheet", lambda *a: None)
    monkeypatch.setattr(make, "encode_all", lambda project, scene, paths, report: report.add("exported"))
    monkeypatch.setattr(make.golden, "compare", lambda *a: None)
    return note


def export(project):
    report = make.make(project, "01-test", commit=False)
    for t in threading.enumerate():
        if t.name == notify.THREAD:
            t.join(5)
    return report


def test_a_finished_export_sends_the_fields(ready, project, n8n, caplog):
    assert export(project).ok
    (headers, body), = n8n.seen
    assert headers["X-KP-Token"] == SECRET and headers["Content-Type"] == "application/json"
    assert body == {"title": "01 Test", "date": "2027-01-05", "youtube_time": "18:00", "facebook_date": "2027-01-05",
                    "facebook_time": "18:00", "tiktok_date": "2027-01-05", "tiktok_time": "18:00", "platforms": "youtube, facebook, tiktok",
                    "caption": "Hoy\n\nSalamat po.\n\n#pixelart", "file_name": "01-test.mp4"}
    assert not caplog.records


@pytest.mark.parametrize(("status", "calls"), [(403, 1), (500, 2), (302, 1)])
def test_a_refusal_is_one_warning_without_the_secret(ready, project, n8n, caplog, status, calls):
    n8n.status = status
    report = export(project)
    assert report.ok and len(n8n.seen) == calls
    assert [r.levelname for r in caplog.records] == ["WARNING"] and str(status) in caplog.text
    assert SECRET not in caplog.text + report.text()


def test_a_timeout_does_not_hold_up_the_export(ready, project, n8n, caplog, monkeypatch):
    monkeypatch.setattr(notify, "TIMEOUT_S", 0.3)
    n8n.wait_s = 1
    start = time.perf_counter()
    report = make.make(project, "01-test", commit=False)
    running = [t for t in threading.enumerate() if t.name == notify.THREAD]
    assert report.ok and running and time.perf_counter() - start < 0.6      # both tries together take 0.6 s
    running[0].join(5)
    assert len(n8n.seen) == 2 and len(caplog.records) == 1 and SECRET not in caplog.text


def test_a_token_that_cannot_be_a_header_stays_out_of_the_log(caplog):
    notify.tell("http://127.0.0.1:9/hook", f"{SECRET}\nx", {"file_name": "01-test.mp4"})
    assert "ValueError" in caplog.text and SECRET not in caplog.text


@pytest.mark.parametrize("env", ["", f"{notify.TOKEN}=\n", None])
def test_without_a_secret_nothing_changes(ready, project, n8n, env):
    path = secrets.folder(project) / secrets.ENV
    path.unlink() if env is None else path.write_text(env, encoding="utf-8")
    report = export(project)
    assert report.ok and not n8n.seen and "n8n" not in report.text()


def test_a_locked_or_broken_export_is_not_sent(ready, project, n8n, monkeypatch):
    monkeypatch.setattr(make, "encode_all", lambda project, scene, paths, report: report.fail("not replaced"))
    assert not export(project).ok

    def broken(*args):
        raise encode.EncodeError("ffmpeg failed")
    monkeypatch.setattr(make, "encode_all", broken)
    with pytest.raises(encode.EncodeError):
        export(project)
    assert not n8n.seen


@pytest.mark.parametrize(("old", "new", "why"), [
    ("planned_date: 2027-01-05\n", "", "no date"), ("2027-01-05", "soon", "not YYYY-MM-DD"),
    ("status: animated", "status: posted", "already posted"),
    ("status: animated", "status: animated\nskip_platforms: [youtube, facebook, tiktok]", "no platforms")])
def test_what_would_harm_the_row_is_not_sent(ready, project, n8n, old, new, why):
    ready.write_text(NOTE.replace(old, new), encoding="utf-8")
    report = export(project)
    assert report.ok and not n8n.seen and why in report.text()


def test_an_empty_caption_is_not_sent(ready, project, n8n):
    (project.path("exports") / "demo" / "01-test" / "post.md").write_text("**Title:** TODO\n", encoding="utf-8")
    assert "no caption" in export(project).text() and not n8n.seen


@pytest.mark.parametrize(("line", "sent"), [("post_by_hand: true", "manual"), ("skip_platforms: [tiktok]", "youtube, facebook"),
                                             ("youtube_id: abc\nyoutube_status: private", "facebook, tiktok")])
def test_platforms_follow_the_note(ready, project, n8n, line, sent):
    ready.write_text(NOTE.replace("status: animated", f"status: animated\n{line}"), encoding="utf-8")
    export(project)
    assert n8n.seen[0][1]["platforms"] == sent


def test_each_platform_keeps_its_own_time(ready, project, n8n):
    own = 'planned_time: "09:00"\nfacebook_date: 2027-01-06\nfacebook_time: "10:00"\ntiktok_time: "12:30"'
    ready.write_text(NOTE.replace("status: animated", f"status: animated\n{own}"), encoding="utf-8")
    export(project)
    body = n8n.seen[0][1]
    assert [body[k] for k in ("youtube_time", "facebook_date", "facebook_time", "tiktok_time")] == ["09:00", "2027-01-06", "10:00", "12:30"]


def test_a_short_the_studio_sent_everywhere_is_not_sent_again(ready, project, n8n):
    ready.write_text(NOTE.replace("status: animated", "status: animated\nyoutube_id: a\nfacebook_id: b\ntiktok_status: shared"), encoding="utf-8")
    assert "already sent" in export(project).text() and not n8n.seen
