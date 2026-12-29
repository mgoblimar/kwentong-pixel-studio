"""What n8n did, copied from a made-up Sheet into the note, and the uploads the short's page holds back."""

import threading

import pytest
from test_schedule import client, fake, note_of  # noqa: F401

from kpstudio import results, schedule, sheet
from kpstudio.config import load_project
from kpstudio.upload import panel, youtube

SENT = {"status": "approved", "youtube_id": "abc-123", "facebook_id": "77", "tiktok_sent": "2027-01-04 10:00"}


@pytest.fixture(autouse=True)
def before_its_time(fake, monkeypatch):  # noqa: F811
    from datetime import UTC, datetime
    monkeypatch.setattr(youtube, "now", lambda: datetime(2027, 1, 4, 3, tzinfo=UTC))
    monkeypatch.setattr(sheet, "_last", {})
    fake.put("youtube_time", "09:00")


@pytest.fixture
def exported(project):
    """The Upload panel shows only once there is a video."""
    path = project.root / "exports" / "demo" / "01-test" / "01-test.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not really a video")


def sent(fake, **more):  # noqa: F811
    for column, value in {**SENT, **more}.items():
        fake.put(column, value)


def test_uploads_are_copied_once_and_the_sheet_is_not_changed(client, project, fake):  # noqa: F811
    sent(fake)
    said = client.post("/schedule/check").json()
    note = note_of(project)
    assert said["ok"] and "YouTube: uploaded, scheduled for Tue 05 Jan 2027, 09:00" in said["text"]
    assert note["youtube_id"] == "abc-123" and note["youtube_status"] == "scheduled" and note["youtube_publish_at"] == "2027-01-05 09:00"
    assert note["facebook_id"] == "77" and note["tiktok_status"] == "telegram" and not note.get("posted_youtube") and not note.get("posted_tiktok")
    assert "nothing new" in client.post("/schedule/check").json()["text"] and fake.writes == 0
    assert "Sent to you" in client.get("/short/demo/01-test").text
    assert client.post("/action/demo/01-test/forget-upload", data={"video": "abc-123"}).json()["ok"]
    client.post("/schedule/check")
    assert not note_of(project).get("youtube_id")            # the owner deleted it; it does not come back


def test_a_passed_time_alone_never_means_posted(client, project, fake):  # noqa: F811
    sent(fake, date="2027-01-03", facebook_date="2027-01-03")
    client.post("/schedule/check")
    note = note_of(project)
    assert note["youtube_id"] == "abc-123" and not note.get("youtube_status") and not note.get("posted_youtube") and not note.get("posted_facebook")
    assert "Check Facebook to see" in client.get("/short/demo/01-test").text


def test_the_publish_columns_win_when_the_sheet_has_them(project, fake):  # noqa: F811
    p = load_project(project.root)
    row = sheet.Row(2, {"date": "2027-01-05", "youtube_time": "09:00", "youtube_id": "a", "facebook_id": "7", "youtube_publish_at": "Private", "facebook_publish_at": "2027-01-06 18:00"})
    values, _ = results.fields(p, {}, row)
    assert values["youtube_status"] == "private" and "youtube_publish_at" not in values
    assert values["facebook_status"] == "scheduled" and values["facebook_publish_at"] == '"2027-01-06 18:00"'


def test_what_the_note_has_is_never_replaced(project, fake):  # noqa: F811
    p = load_project(project.root)
    values, said = results.fields(p, {"youtube_id": "mine", "posted_facebook": "2027-01-02"}, sheet.Row(2, {"youtube_id": "other", "facebook_id": "7"}))
    assert "youtube_id" not in values and "There may be two" in said[0]
    assert values["facebook_id"] == "7" and "posted_facebook" not in values and "facebook_status" not in values


@pytest.mark.parametrize("status", ["approved", "approved in studio"])
def test_an_approved_short_cannot_be_uploaded_here(client, project, fake, exported, status):  # noqa: F811
    fake.put("status", status)
    page = client.get("/short/demo/01-test").text
    assert page.count("With n8n") == 2 and "Approved: n8n will post it on Tue 05 Jan 2027, 09:00" in page
    form = {"asked": "on", "youtube": "on", "sound": "studio"}
    answer = panel.upload(load_project(project.root), "demo/01-test", form, lambda *a: None, {})
    assert not answer.ok and "n8n will post it" in answer.text()
    fake.put("status", "exported")                           # read again at the upload, not from the page's copy
    assert not panel.held_back(load_project(project.root), "demo/01-test", ["youtube"])


def test_a_sheet_that_is_down_is_said_and_the_last_copy_counts(client, project, fake, exported):  # noqa: F811
    p = load_project(project.root)
    fake.status = 500
    assert "cannot tell if n8n has this short" in client.get("/short/demo/01-test").text
    assert not panel.held_back(p, "demo/01-test", ["youtube"])
    fake.status = 200
    fake.put("status", "approved")
    assert panel.held_back(p, "demo/01-test", ["youtube"])
    fake.status = 500
    assert panel.held_back(p, "demo/01-test", ["youtube"])


def test_the_hourly_copy_runs_only_on_the_vm(project, fake, monkeypatch):  # noqa: F811
    from kpstudio.web import app as web
    given = []
    monkeypatch.setattr("uvicorn.run", lambda app, **options: None)
    monkeypatch.setattr(schedule, "keep_backed_up", lambda root, also=None: given.append(also))
    web.serve(project.root, 8000)
    monkeypatch.setenv("KP_WEB_HOST", "studio.example.ts.net")
    monkeypatch.setenv("ALLOWED_LOGIN", "me@example.com")
    web.serve(project.root, 8000)
    assert given[0] is None and callable(given[1])
    sent(fake)
    given[1]()
    assert note_of(project)["youtube_id"] == "abc-123"


def test_a_failed_copy_does_not_end_the_hourly_thread(project, monkeypatch, caplog):
    ran, tries = threading.Event(), []

    def broken():
        tries.append(1)
        if len(tries) > 1:
            ran.set()
        raise RuntimeError("boom")
    monkeypatch.setattr(schedule, "CHECK_EVERY_S", 0.01)
    monkeypatch.setattr(schedule, "backup_if_due", lambda root: False)
    schedule.keep_backed_up(project.root, broken)
    assert ran.wait(5)
    monkeypatch.setattr(schedule, "CHECK_EVERY_S", 3600)
