"""Write tab: new idea notes and note edits, from the module and through the web page."""

import pytest
from fastapi.testclient import TestClient

from kpstudio import drafts, shorts, vault
from kpstudio.config import ProjectError, load_project
from kpstudio.web.app import create_app

from test_phase3 import add_note

LOCAL = "http://127.0.0.1:8765"


def test_new_idea_numbering_layout_and_no_overwrite(project):
    add_note(project.root)                                       # demo part 02 exists
    p = load_project(project.root)
    assert drafts.next_number(p, "demo") == "03"
    report = drafts.new_idea(p, {"series": "demo", "title": "Parol  night", "hook": "A parol blinks twice.",
                                 "scenes": "Kids hang it (0-4 s)\r\n\r\n2. It blinks back", "catch": "It is a tikbalang."},
                             commit=False)
    note = project.root / "vault" / "Demo Series" / "Shorts" / "03 Parol night.md"
    assert report.ok and note.is_file() and report.link == "/write/demo/03-parol-night"
    text = note.read_text(encoding="utf-8")
    assert vault.fields(text) == {"series": "Demo", "status": "idea"}
    assert "1. Kids hang it (0-4 s)\n2. It blinks back" in text
    d = shorts.details(p, "03-parol-night")
    assert d.brief["hook"] == "A parol blinks twice." and d.brief["catch"] == "It is a tikbalang." and len(d.scenes) == 2
    assert shorts.scene_shots(text)[0]["end_s"] == 4.0          # Create the scene reads it as usual

    with pytest.raises(ProjectError, match="already has a part 03"):
        drafts.new_idea(p, {"series": "demo", "number": "3", "title": "Other", "hook": "x"}, commit=False)
    for bad in ("../escape", "a/b", "CON:", ".hidden", ""):
        with pytest.raises(ProjectError):
            drafts.new_idea(p, {"series": "demo", "title": bad, "hook": "x"}, commit=False)
    with pytest.raises(ProjectError, match="hook"):
        drafts.new_idea(p, {"series": "demo", "title": "No hook", "hook": "  "}, commit=False)
    with pytest.raises(ProjectError, match="no series"):
        drafts.new_idea(p, {"series": "nope", "title": "X", "hook": "x"}, commit=False)


def test_new_series_folder_and_commit_line(project):
    p = load_project(project.root)
    report = drafts.new_idea(p, {"series": "new", "new_series": "Neighbors", "title": "White lady", "hook": "A gate creaks."})
    assert report.ok and (project.root / "vault" / "Neighbors Series" / "Shorts" / "01 White lady.md").is_file()
    assert "git: not a repository" in report.text()             # commit is on by default, and this temp folder has no git
    assert shorts.resolve(load_project(project.root), "neighbors/01-white-lady").status == "idea"


def test_save_keeps_frontmatter_and_crlf_and_refuses_stale_versions(project):
    note = add_note(project.root)
    p = load_project(project.root)
    draft = drafts.open_note(p, "02-lost-in-the-mall")
    assert draft.front == ["series: Demo", "status: idea", "posted_youtube:"] and "\r" not in draft.body

    body = draft.body.replace("He struts through a mall.", "He struts, then trips.") + "\nmore\n"
    report = drafts.save_note(p, "02-lost-in-the-mall", {"version": draft.version, "body": body.replace("\n", "\r\n")}, commit=False)
    raw = note.read_bytes().decode()
    assert report.ok and raw.startswith("---\r\nseries: Demo\r\nstatus: idea\r\nposted_youtube:\r\n---\r\n# 02 Lost")
    assert "He struts, then trips." in raw and "\n" not in raw.replace("\r\n", "") and raw.endswith("more\r\n")

    stale = drafts.save_note(p, "02-lost-in-the-mall", {"version": draft.version, "body": "gone"}, commit=False)
    assert not stale.ok and "changed somewhere else" in stale.text() and "gone" not in note.read_text()
    fresh = drafts.open_note(p, "02-lost-in-the-mall")
    assert drafts.save_note(p, "02-lost-in-the-mall", {"version": fresh.version, "body": fresh.body}, commit=False).text() == "no changes to save"


def test_body_cannot_add_frontmatter_to_a_note_without_one(project):
    note = add_note(project.root, "# 02 Lost\n\n**Hook:** hi\n")
    p = load_project(project.root)
    # without frontmatter the series comes from the folder and the slug from the file name
    draft = drafts.open_note(p, "demo/02-lost-in-the-mall")
    report = drafts.save_note(p, "demo/02-lost-in-the-mall", {"version": draft.version, "body": "---\nstatus: posted\n---\nx"}, commit=False)
    assert not report.ok and "frontmatter" in report.text() and "posted" not in note.read_text()


def test_write_pages_and_guards(project):
    add_note(project.root)
    client = TestClient(create_app(project.root), base_url=LOCAL)
    page = client.get("/write")
    assert page.status_code == 200 and "/write/demo/02-lost-in-the-mall" in page.text and '"demo": "03"' in page.text

    made = client.post("/write/new", data={"series": "demo", "title": "Parol", "hook": "A parol blinks."}).json()
    assert made["ok"] and made["url"] == "/write/demo/03-parol"
    assert not client.post("/write/new", data={"series": "demo", "title": "a/b", "hook": "x"}).json()["ok"]

    edit = client.get(made["url"])
    assert edit.status_code == 200 and "A parol blinks." in edit.text
    version = drafts.open_note(load_project(project.root), "03-parol").version
    saved = client.post("/write/demo/03-parol/save", data={"version": version, "body": "# 03 Parol\n\n**Hook (first second):** It blinks twice.\n"}).json()
    assert saved["ok"] and "It blinks twice." in client.get("/short/demo/03-parol").text
    assert client.get("/write/demo/99-missing").status_code == 404
    assert client.post("/write/demo/99-missing/save", data={"version": "x", "body": "x"}).status_code == 404

    assert client.post("/write/new", data={"series": "demo", "title": "Evil", "hook": "x"},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert not (project.root / "vault" / "Demo Series" / "Shorts" / "04 Evil.md").exists()


def test_write_needs_the_tailnet_login(project, monkeypatch):
    monkeypatch.setenv("KP_WEB_HOST", "studio.example.ts.net")
    monkeypatch.setenv("ALLOWED_LOGIN", "me@example.com")
    tablet = TestClient(create_app(project.root), base_url="https://studio.example.ts.net")
    assert tablet.post("/write/new", data={"series": "new", "new_series": "X", "title": "Y", "hook": "z"}).status_code == 403
    assert not (project.root / "vault").exists()
    ok = tablet.post("/write/new", data={"series": "new", "new_series": "X", "title": "Y", "hook": "z"},
                     headers={"Tailscale-User-Login": "me@example.com", "Origin": "https://studio.example.ts.net"})
    assert ok.json()["ok"]


@pytest.mark.parametrize(("reserved", "expected"), [("3-5", "06"), ("3, 5", "04"), ("7-9", "03"), ("", "03")])
def test_next_number_skips_reserved_numbers(project, reserved, expected):
    add_note(project.root)                                       # demo part 02 exists
    project.settings.setdefault("vault", {})["reserved"] = {"demo": reserved}
    assert drafts.next_number(project, "demo") == expected
    assert drafts.next_number(project, "other") == "01"


def test_a_reserved_number_can_still_be_typed_and_a_bad_range_is_told(project):
    add_note(project.root)
    project.settings.setdefault("vault", {})["reserved"] = {"demo": "3-5"}
    drafts.new_idea(project, {"series": "demo", "number": "3", "title": "Planned", "hook": "x"}, commit=False)
    assert drafts.next_number(project, "demo") == "06"
    project.settings["vault"]["reserved"] = {"demo": "three"}
    with pytest.raises(ProjectError, match="reserved"):
        drafts.next_number(project, "demo")
