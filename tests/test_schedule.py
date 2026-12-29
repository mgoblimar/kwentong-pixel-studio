"""The Schedule tab against a Sheet that is only a list in this file."""

import csv
import json
import re
from urllib.parse import unquote

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from kpstudio import schedule, sheet, vault
from kpstudio.config import load_project
from kpstudio.upload import secrets, youtube
from kpstudio.web.app import create_app

COLUMNS = ["title", "date", "time", "platforms", "caption", "file_name", "status", "youtube_id", "facebook_id", "tiktok_sent", "sound",
           "youtube_time", "facebook_date", "facebook_time", "tiktok_time"]
NOTE = ("---\nseries: demo\nslug: 01-test\nstatus: animated\nplanned_date: 2027-01-05\nplanned_time: \"09:00\"\nfacebook_time: \"10:00\"\n---\n# 01 Test\n")
FORM = {"title": "01 Test", "to_youtube": "on", "youtube_date": "2027-01-07", "youtube_time": "08:00", "facebook_date": "2027-01-07", "facebook_time": "08:00",
        "to_tiktok": "on", "tiktok_date": "2027-01-07", "tiktok_time": "12:00"}
TIMES = {"youtube_time": "09:00", "facebook_date": "2027-01-05", "facebook_time": "10:00", "tiktok_time": "09:00"}
PEM = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()


class FakeSheet:
    def __init__(self):
        self.lines, self.writes, self.status, self.before_write = [list(COLUMNS)], 0, 200, None
        self.add(title="01 Test", date="2027-01-05", platforms="youtube, facebook, tiktok", caption="Hoy", file_name="01-test.mp4", status="exported")

    def add(self, **values):
        self.lines.append([values.get(c, "") for c in COLUMNS])

    def cell(self, column, row=2):
        return self.lines[row - 1][COLUMNS.index(column)]

    def put(self, column, value, row=2):
        self.lines[row - 1][COLUMNS.index(column)] = value

    def send(self, method, url, headers, body=None, timeout=60):
        if url == sheet.TOKEN_URL:
            return youtube.Reply(200, {}, b'{"access_token": "tok-123"}')
        assert headers["Authorization"] == "Bearer tok-123" and "/SHEET-ID/" in url
        if self.status != 200:
            return youtube.Reply(self.status, {}, b"{}")
        if method == "GET":
            assert unquote(url).endswith("values/'Queue'")
            return youtube.Reply(200, {}, json.dumps({"values": self.lines}).encode())
        data = json.loads(body)
        assert data["valueInputOption"] == "RAW"
        for one in data["data"]:
            col, row = re.fullmatch(r"'Queue'!([A-Z])(\d+)", one["range"]).groups()
            self.lines[int(row) - 1][ord(col) - 65] = one["values"][0][0]
        self.writes += 1
        return youtube.Reply(200, {}, b"{}")


@pytest.fixture
def fake(project, monkeypatch):
    with (project.root / "kpstudio.toml").open("a") as f:
        f.write('[sheet]\nid = "SHEET-ID"\n')
    folder = secrets.folder(project)
    folder.mkdir(parents=True)
    (folder / sheet.KEY).write_text(json.dumps({"client_email": "robot@demo.iam.gserviceaccount.com", "private_key": PEM}))
    note = project.root / "vault" / "Demo Series" / "Shorts" / "01 Test.md"
    note.parent.mkdir(parents=True)
    note.write_text(NOTE, encoding="utf-8")
    monkeypatch.setattr(sheet, "_tokens", {})
    found = FakeSheet()
    monkeypatch.setattr(youtube, "send", found.send)
    return found


@pytest.fixture
def client(project, fake):
    return TestClient(create_app(project.root), base_url="http://127.0.0.1:8765")


def seen(project) -> str:
    return sheet.read(load_project(project.root)).rows[0].version


def note_of(project) -> dict:
    return vault.fields((project.root / "vault" / "Demo Series" / "Shorts" / "01 Test.md").read_text(encoding="utf-8"))


def test_the_page_shows_rows_and_hides_the_key(client, fake):
    fake.add(title="Webhook test", date="2027-01-15", platforms="manual", status="exported")
    fake.add(title="<b>Old</b>", status="posted", facebook_id="77")
    page = client.get("/schedule").text
    assert "Waiting for your OK" in page and 'value="2027-01-05"' in page and 'value="09:00"' in page and 'value="10:00"' in page      # from the note
    assert "no note has this title" in page and "facebook.com/reel/77" in page and "<b>Old</b>" not in page
    assert "PRIVATE KEY" not in page and "tok-123" not in page and 'href="/schedule"' in client.get("/").text


def test_each_status_is_its_own_section_in_order(client, project, fake):
    for title, status in (("P", "Posted"), ("S", "skipped"), ("W", "waiting on x"), ("N", ""), ("A", "approved"), ("A2", "approved in studio"), ("P2", "posted"), ("M", "manual sent"), ("T", "Awaiting approval")):
        fake.add(title=title, status=status)
    groups = schedule.page(load_project(project.root)).groups
    assert [(g.status, g.look, len(g.items)) for g in groups] == [
        ("exported", "exported", 1), ("awaiting approval", "awaiting-approval", 1), ("approved", "approved", 2), ("manual sent", "manual-sent", 1),
        ("skipped", "skipped", 1), ("posted", "posted", 2), ("", "other", 1), ("waiting on x", "other", 1)]
    page = client.get("/schedule").text
    assert "No status" in page and page.count("data-group ") == 8 and 'data-apps="youtube facebook tiktok"' in page


def test_save_changes_the_sheet_and_the_note(client, project, fake):
    done = client.post("/schedule/save", data={**FORM, "seen": seen(project)}).json()
    assert done["ok"], done["text"]
    assert [fake.cell(c) for c in ("date", "youtube_time", "facebook_date", "facebook_time", "tiktok_time", "platforms", "status", "caption")] == [
        "2027-01-07", "08:00", "2027-01-07", "08:00", "12:00", "youtube, tiktok", "exported", "Hoy"]
    note = note_of(project)
    assert (note["planned_date"], note["planned_time"], note["facebook_time"], note["tiktok_time"]) == ("2027-01-07", "08:00", "", "12:00")
    assert note["skip_platforms"] == "[facebook]"


@pytest.mark.parametrize(("change", "why"), [
    ({"status": "approved"}, "changed in the meantime"), ({"youtube_id": "x"}, "changed in the meantime")])
def test_a_row_that_n8n_changed_meanwhile_is_left_alone(client, project, fake, change, why):
    old = seen(project)
    for column, value in change.items():
        fake.put(column, value)
    for name in ("save", "approve", "caption"):
        assert not client.post(f"/schedule/{name}", data={**FORM, "seen": old}).json()["ok"]
        now = client.post(f"/schedule/{name}", data={**FORM, "seen": seen(project)}).json()        # also with a fresh page
        assert not now["ok"]
    assert why in client.post("/schedule/save", data={**FORM, "seen": old}).json()["text"]
    assert not fake.writes and note_of(project)["planned_date"] == "2027-01-05"


@pytest.mark.parametrize("wrong", [{"youtube_date": ""}, {"tiktok_time": ""}, {"youtube_date": "soon"}, {"youtube_time": "25:00"}, {"to_youtube": "", "to_tiktok": ""}, {"title": "Other"}])
def test_a_wrong_form_changes_nothing(client, project, fake, wrong):
    assert not client.post("/schedule/save", data={**FORM, "seen": seen(project), **wrong}).json()["ok"]
    assert not fake.writes and note_of(project)["planned_date"] == "2027-01-05"


def test_approve_only_sets_the_status(client, project, fake):
    assert "press Save first" in client.post("/schedule/approve", data={"title": "01 Test", "seen": seen(project)}).json()["text"]
    for column, value in TIMES.items():
        fake.put(column, value)
    before = list(fake.lines[1])
    assert client.post("/schedule/approve", data={"title": "01 Test", "seen": seen(project)}).json()["ok"]
    assert fake.cell("status") == "approved in studio"       # n8n looks for exactly these words
    assert [g.status for g in schedule.page(load_project(project.root)).groups] == ["approved"]
    fake.put("status", "exported")
    assert fake.lines[1] == before
    assert client.get("/schedule/approve").status_code == 405
    assert client.post("/schedule/approve", data={"title": "01 Test"}, headers={"Origin": "https://evil.example"}).status_code == 403


def test_what_the_studio_sent_cannot_be_approved(client, project, fake):
    path = project.root / "vault" / "Demo Series" / "Shorts" / "01 Test.md"
    path.write_text(NOTE.replace("status: animated", "status: animated\nyoutube_id: abc\nyoutube_status: private"), encoding="utf-8")
    assert "already sent it to YouTube" in client.get("/schedule").text
    assert "already sent it to YouTube" in client.post("/schedule/approve", data={"title": "01 Test", "seen": seen(project)}).json()["text"]
    assert not client.post("/schedule/save", data={**FORM, "seen": seen(project)}).json()["ok"] and not fake.writes
    only = {**FORM, "to_youtube": "", "seen": seen(project)}
    assert client.post("/schedule/save", data=only).json()["ok"] and note_of(project)["skip_platforms"] == "[facebook]"      # YouTube is posted, not skipped
    assert client.post("/schedule/approve", data={"title": "01 Test", "seen": seen(project)}).json()["ok"]


def test_missing_columns_and_double_titles_stop_a_save(client, project, fake):
    fake.lines = [line[:11] for line in fake.lines]
    assert "Save needs these new columns" in client.get("/schedule").text
    assert "no column" in client.post("/schedule/save", data={**FORM, "seen": seen(project)}).json()["text"]
    fake.lines.append(list(fake.lines[1]))
    assert "2 rows" in client.post("/schedule/save", data={**FORM, "seen": seen(project)}).json()["text"] and not fake.writes


def test_a_manual_row_stays_manual(client, project, fake):
    fake.put("platforms", "manual")
    form = {**FORM, "youtube_date": "2027-01-08", "tiktok_date": "2027-01-08", "manual": "on", "seen": seen(project)}
    assert client.post("/schedule/save", data=form).json()["ok"]
    assert fake.cell("platforms") == "manual" and fake.cell("date") == "2027-01-08" and "skip_platforms" not in note_of(project)


def test_caption_comes_from_post_md(client, project, fake):
    assert not client.post("/schedule/caption", data={"title": "01 Test", "seen": seen(project)}).json()["ok"]
    out = project.root / "exports" / "demo" / "01-test"
    out.mkdir(parents=True)
    (out / "post.md").write_text("**Title:** Bago\n\n**Description:** Isa.\n\n**Hashtags:** #a\n", encoding="utf-8")
    assert client.post("/schedule/caption", data={"title": "01 Test", "seen": seen(project)}).json()["ok"]
    assert fake.cell("caption") == "Bago\n\nIsa.\n\n#a"


def test_a_sheet_that_is_down_or_not_set_up(client, project, fake):
    fake.status = 403
    page = client.get("/schedule")
    assert page.status_code == 200 and "robot@demo.iam.gserviceaccount.com as Editor" in page.text and "Upload and posting" in page.text
    (secrets.folder(project) / sheet.KEY).write_text('{"private_key": "nope-secret"}')
    page = client.get("/schedule").text
    assert "not a service account key" in page and "nope-secret" not in page


def test_without_the_setting_there_is_no_tab(project):
    client = TestClient(create_app(project.root), base_url="http://127.0.0.1:8765")
    assert 'href="/schedule"' not in client.get("/").text and client.post("/schedule/approve").status_code == 404


def test_column_letters():
    assert [sheet.letter(i) for i in (0, 25, 26, 51, 52, 701, 702)] == ["A", "Z", "AA", "AZ", "BA", "ZZ", "AAA"]


def test_a_daily_backup_keeps_the_newest_copies(client, project, fake):
    p = load_project(project.root)
    folder = schedule.backup_folder(p)
    folder.mkdir(parents=True)
    for day in range(1, 21):
        (folder / f"2020-01-{day:02}.csv").write_text("old")
    (folder / "mine.csv").write_text("the owner's")
    fake.put("caption", "Isa 🔴\n\n\"dalawa\", tatlo")
    fake.put("facebook_id", "2144302702883534")
    assert schedule.backup_if_due(project.root) and not schedule.backup_if_due(project.root)
    copies = sorted(f.name for f in folder.iterdir() if f.name[0] == "2")
    assert len(copies) == schedule.KEEP_DAYS and copies[0] == "2020-01-08.csv" and (folder / "mine.csv").is_file()
    with (folder / copies[-1]).open(encoding="utf-8-sig", newline="") as f:
        assert list(csv.reader(f)) == fake.lines
    assert not fake.writes


def test_a_failed_backup_keeps_the_old_one_and_never_stops_the_studio(project, fake, caplog):
    fake.status = 500
    assert not schedule.backup_if_due(project.root) and "not backed up" in caplog.text and "PRIVATE KEY" not in caplog.text
    assert not schedule.backup_folder(load_project(project.root)).exists()


def test_a_skipped_row_goes_back_in_the_queue(client, project, fake):
    fake.put("status", "skipped")
    page = client.get("/schedule").text
    assert 'data-action="requeue"' in page and 'data-action="save"' not in page
    before = [v if c != "status" else "exported" for c, v in zip(COLUMNS, fake.lines[1], strict=True)]
    assert client.post("/schedule/requeue", data={"title": "01 Test", "seen": seen(project)}).json()["ok"]
    assert fake.lines[1] == before and 'data-action="save"' in client.get("/schedule").text


@pytest.mark.parametrize("change", [{"status": "approved"}, {"status": "posted"}, {"status": "exported"}, {"status": "skipped", "facebook_id": "77"}])
def test_only_a_skipped_row_without_a_post_goes_back(client, project, fake, change):
    for column, value in change.items():
        fake.put(column, value)
    assert 'data-action="requeue"' not in client.get("/schedule").text
    assert not client.post("/schedule/requeue", data={"title": "01 Test", "seen": seen(project)}).json()["ok"] and not fake.writes


def test_what_the_studio_sent_stays_out_of_the_queue(client, project, fake):
    path = project.root / "vault" / "Demo Series" / "Shorts" / "01 Test.md"
    path.write_text(NOTE.replace("status: animated", "status: animated\nyoutube_id: abc\nyoutube_status: private"), encoding="utf-8")
    fake.put("status", "skipped")
    assert "already sent it to YouTube" in client.get("/schedule").text
    assert not client.post("/schedule/requeue", data={"title": "01 Test", "seen": seen(project)}).json()["ok"] and not fake.writes


def test_every_line_is_filled_in(client, project, fake):
    page = client.get("/schedule").text
    boxes = dict(re.findall(r'name="(\w+_(?:date|time))" value="([^"]*)"', page))
    assert boxes == {"youtube_date": "2027-01-05", "youtube_time": "09:00", "facebook_date": "2027-01-05", "facebook_time": "10:00",
                     "tiktok_date": "2027-01-05", "tiktok_time": "09:00"}
    ticks = {f"to_{p}": "on" for p in ("youtube", "facebook", "tiktok")}
    assert client.post("/schedule/save", data={"title": "01 Test", "seen": seen(project), **ticks, **boxes}).json()["ok"]      # saved as shown
    assert {c: fake.cell(c) for c in TIMES} == TIMES and fake.cell("date") == "2027-01-05"
    note = note_of(project)
    assert (note["planned_time"], note["facebook_time"]) == ("09:00", "10:00") and "tiktok_time" not in note


def test_tiktok_on_another_day_needs_its_column(client, project, fake):
    other = {**FORM, "tiktok_date": "2027-01-09"}
    assert "no tiktok_date column" in client.post("/schedule/save", data={**other, "seen": seen(project)}).json()["text"] and not fake.writes
    for line, value in zip(fake.lines, ("tiktok_date", ""), strict=True):
        line.append(value)
    done = client.post("/schedule/save", data={**other, "seen": seen(project)}).json()
    assert done["ok"] and fake.lines[1][-1] == "2027-01-09" and note_of(project)["tiktok_date"] == "2027-01-09"


def test_without_youtube_the_main_date_is_the_other_apps(client, project, fake):
    form = {**FORM, "to_youtube": "", "youtube_date": "2027-02-01", "youtube_time": ""}
    assert client.post("/schedule/save", data={**form, "seen": seen(project)}).json()["ok"]
    assert (fake.cell("date"), fake.cell("youtube_time"), fake.cell("tiktok_time"), fake.cell("platforms")) == ("2027-01-07", "12:00", "12:00", "tiktok")


def test_without_its_column_tiktok_shows_the_day_of_the_sheet(client, project, fake):
    fake.put("date", "2027-01-20")
    assert 'name="tiktok_date" value="2027-01-20"' in client.get("/schedule").text
