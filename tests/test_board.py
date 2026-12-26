"""The Shorts board: rows, filters, the address, extra platforms, formats and the three views."""

from datetime import date, timedelta

import pytest

from kpstudio import board, posting, series, shorts, vault
from kpstudio.board import Filters
from kpstudio.cli import main
from kpstudio.config import load_project
from kpstudio.upload import panel

from test_gallery import client_for
from test_phase3 import NOTE, add_note

TODAY = date(2026, 12, 30)      # a Wednesday
ALL_POSTED = ("posted_youtube: 2026-12-02", "posted_facebook: 2026-12-03", "posted_tiktok: yes")


def add(project, name, *lines, hook="He struts through a mall."):
    status = "" if any(line.startswith("status:") for line in lines) else "status: idea\r\n"
    front = "---\r\nseries: Demo\r\n" + status + "".join(f"{line}\r\n" for line in lines) + "---"
    add_note(project.root, front + NOTE.split("---", 2)[2].replace("He struts through a mall.", hook), f"{name}.md")


def setting(project, text):
    toml = project.root / "kpstudio.toml"
    toml.write_text(toml.read_text() + "\n" + text)
    return load_project(project.root)


@pytest.fixture
def filled(project):
    """Six shorts: one per stage, and a trailer."""
    add(project, "01 Mall", "planned_date: 2026-12-30", "format: [comedy, lesson]", "creature: [aswang]")
    add(project, "02 Rice", "status: scripted", "planned_date: 2026-12-31", "format:\r\n  - legend", hook="Rice rains down.")
    add(project, "03 Dance", "status: animated", "planned_date: 2027-01-03")
    add(project, "04 Traffic", "status: posted", "planned_date: 2026-12-20", "posted_youtube: 2026-12-20", "skip_platforms: [tiktok]")
    add(project, "05 Done", "status: posted", "planned_date: 2026-12-01", *ALL_POSTED)
    add(project, "00 Trailer", "kind: trailer", "planned_date: 2027-01-20")
    for slug, name in (("02-rice", "scene.json"), ("03-dance", "scene.json"), ("03-dance", "dance.json"), ("03-dance", "golden.json")):
        folder = project.root / "shorts" / "demo" / slug
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("{}")
    out = project.root / "exports" / "demo" / "03-dance"
    out.mkdir(parents=True)
    for name in ("03-dance.mp4", "post.md"):
        (out / name).write_text("x")
    golden = project.root / "shorts" / "demo" / "03-dance" / "golden.json"
    golden.write_text("{}")                                     # newer than the video, so approved
    return project


def found(project, query, today=TODAY):
    return " ".join(r.short.number for r in board.apply(board.rows(project), Filters.from_query(query, board.address_keys(project)), today))


def test_stages_and_kinds(filled):
    rows = {r.short.number: r for r in board.rows(filled)}
    assert {n: r.stage for n, r in rows.items()} == {"00": "idea", "01": "idea", "02": "scripted", "03": "animated", "04": "posting", "05": "archived"}
    assert (rows["00"].kind, rows["03"].kind, rows["01"].kind) == ("trailer", "dance", "story")
    assert rows["01"].formats == ("comedy", "lesson") and rows["02"].formats == ("legend",) and rows["01"].part == 1
    assert rows["05"].out_on == "2026-12-03" and rows["03"].video == "approved"


@pytest.mark.parametrize("query, want", [
    ("", "04 01 02 03 00"), ("q=rains", "02"), ("q=ASWANG+mall", "01"), ("q=legend", "02"), ("series=demo&q=03", "03"), ("series=nope", ""),
    ("stage=idea&stage=scripted", "01 02 00"), ("stage=idea&format=comedy", "01"), ("stage=archived", "05"),
    ("format=lesson&format=legend", "01 02"), ("format=none", "04 03 00"), ("kind=dance&kind=trailer", "03 00"),
    ("date=today", "01"), ("date=tomorrow", "02"), ("date=week", "01 02 03"), ("date=next7", "01 02 03"), ("date=month", "04 01 02"),
    ("date=overdue", "04"), ("date=none", ""), ("from=2026-12-31&to=2027-01-03", "02 03"), ("from=soon", "04 01 02 03 00"),
    ("yt=posted", "04"), ("tt=skipped", "04"), ("fb=missing&stage=posting", "04"), ("tt=missing", "01 02 03 00"), ("fb=behind", "04"),
    ("yt=not_uploaded&kind=dance", "03"), ("video=idea", "04 01 00"), ("video=script", "02"), ("video=approved", "03"), ("video=ready", "03"),
    ("mine=yes&stage=posting", "04"), ("reason=post&stage=posting", "04"), ("reason=hook", ""), ("creature=aswang", "01"), ("hook=none&stage=scripted", "02"), ("hook=pass", ""),
    ("view=archive", "05"), ("sort=title", "00 01 02 03 04"), ("sort=part", "00 01 02 03 04")])
def test_each_filter(filled, query, want):
    assert found(filled, query) == want


def test_overdue_and_week_follow_the_day(filled):
    assert found(filled, "date=overdue", date(2027, 1, 1)) == "04 01 02"          # 05 is posted everywhere
    assert found(filled, "date=week", date(2027, 1, 3)) == "01 02 03"              # Sunday still belongs to that week
    assert found(filled, "date=week", date(2027, 1, 4)) == ""


def test_scheduled_counts_as_missing_until_its_time(filled, monkeypatch):
    add(filled, "06 Later", "youtube_id: a", "youtube_status: scheduled", 'youtube_publish_at: "2099-01-01 10:00"')
    assert found(filled, "yt=scheduled") == "06" and "06" in found(filled, "yt=missing") and found(filled, "stage=posting&q=later") == "06"
    zone, _ = posting.clock(filled)
    after = posting.when("2099-01-01 10:01").replace(tzinfo=zone)
    monkeypatch.setattr(posting, "clock", lambda project: (zone, after))
    assert found(filled, "yt=posted&q=later") == "06"                              # no file changed, only the clock


def test_the_address_round_trips():
    query = "stage=idea&stage=posting&format=none&date=week&fb=missing&fb=posted&ig=missing&q=a%26b+c&from=2026-12-01&to=2026-12-31&sort=title&view=list"
    f = Filters.from_query(query + "&stage=idea&nope=1&zz=missing", ("yt", "fb", "tt", "ig"))
    assert (f.q, f.stage, f.platforms, f.start) == ("a&b c", ("idea", "posting"), {"fb": ("missing", "posted"), "ig": ("missing",)}, "2026-12-01")
    assert Filters.from_query(f.to_query(), ("yt", "fb", "tt", "ig")) == f and len(f.to_query()) == len(query)
    assert Filters().to_query() == "" and Filters.from_query("view=odd&sort=odd&from=odd") == Filters()

    on = f.toggle("stage", "scripted").toggle("tt", "missing")
    assert on.stage == ("idea", "posting", "scripted") and on.platforms["tt"] == ("missing",)
    assert on.toggle("stage", "scripted").toggle("tt", "missing") == f
    assert f.toggle("q", "a&b c").q == "" and f.toggle("view", "archive").view == "archive" and f.toggle("view", "list").view == "board"
    assert f.cleared() == Filters(sort="title", view="list")


def test_only_a_changed_note_is_read_again(filled, monkeypatch):
    read, real = [], shorts.details_of
    monkeypatch.setattr(shorts, "details_of", lambda project, short, strict=True: read.append(short.number) or real(project, short, strict))
    board.rows(filled)
    assert len(read) == 6
    read.clear()
    board.rows(filled)
    assert read == []
    vault.set_fields(shorts.resolve(filled, "01-mall").note, {"format": "[lesson]"})
    assert {r.short.number: r.formats for r in board.rows(filled)}["01"] == ("lesson",) and read == ["01"]
    read.clear()
    (filled.root / "shorts" / "demo" / "03-dance" / "dance.json").unlink()
    assert {r.short.number: r.kind for r in board.rows(filled)}["03"] == "story" and read == ["03"]
    read.clear()
    board.rows(setting(filled, "[board]\nformats = [\"comedy\"]"))
    assert len(read) == 6


def test_format_refuses_unknown_values_and_stays_a_list(filled, capsys):
    note = shorts.resolve(filled, "03-dance").note
    root = str(filled.root)
    assert main(["--project", root, "set", "03-dance", "format=comedy, lesson"]) == 0
    assert "format: [comedy, lesson]" in vault.read(note) and vault.list_field(vault.read(note), "format") == ["comedy", "lesson"]
    refused = series.set_fields(filled, "03-dance", {"format": "comedy, opera"})
    assert not refused.ok and "opera" in refused.text() and "comedy, legend, inspirational, motivational, lesson" in refused.text()

    client = client_for(filled)
    assert 'aria-pressed="true">Comedy' in client.get("/short/demo/03-dance").text
    assert client.post("/action/demo/03-dance/format", data={"format": "legend", "on": "on"}).json()["ok"]
    assert client.post("/action/demo/03-dance/format", data={"format": "comedy"}).json()["ok"]
    assert "format: [lesson, legend]" in vault.read(note)
    assert not client.post("/action/demo/03-dance/format", data={"format": "opera", "on": "on"}).json()["ok"]
    assert series.set_fields(filled, "03-dance", {"format": ""}).ok and vault.list_field(vault.read(note), "format") == []
    assert series.set_fields(setting(filled, "[board]\nformats = [\"opera\"]"), "03-dance", {"format": "opera"}).ok


def test_an_extra_platform_reopens_the_archive_unless_from_says_otherwise(filled):
    assert found(filled, "view=archive") == "05"
    toml = (filled.root / "kpstudio.toml").read_text()
    dated = setting(filled, '[posting.extra]\ninstagram = { name = "Instagram", from = "2027-01-01" }')
    assert found(dated, "view=archive") == "05" and found(dated, "instagram=missing") == "03 00"
    assert posting.state(dated, {}, "instagram").name == "not_meant"               # no planned date
    page = client_for(dated).get("/short/demo/05-done").text
    assert "Only for shorts planned from Fri 01 Jan 2027" in page and "Mark posted on Instagram" in page

    (filled.root / "kpstudio.toml").write_text(toml)
    every = setting(filled, '[posting.extra]\ninstagram = { name = "Instagram" }')
    assert found(every, "view=archive") == "" and found(every, "stage=posting") == "05 04"
    assert "Missing on Instagram" in client_for(every).get("/").text


def test_an_extra_platform_is_marked_by_hand_only(filled, capsys):
    note = shorts.resolve(filled, "05-done").note
    with pytest.raises(vault.VaultError):
        vault.set_fields(note, {"posted_instagram": "yes"})
    assert not posting.mark(filled, "05-done", "instagram").ok
    project = setting(filled, '[posting.extra]\ninstagram = { name = "Instagram" }')
    root = str(project.root)
    assert main(["--project", root, "posted", "05-done", "instagram", "--date", "2026-12-20", "--url", "https://www.instagram.com/reel/x"]) == 0
    fields = vault.fields(vault.read(note))
    assert fields["posted_instagram"] == "2026-12-20" and fields["instagram_url"].endswith("/reel/x") and fields["status"] == "posted"
    assert "Instagram: marked by hand" in panel.status(project, "05-done").text()

    client = client_for(project)
    page = client.get("/short/demo/05-done").text
    card = page.split('id="card-instagram"')[1].split("</article>")[0]
    assert 'data-action="posted-undo"' in card and 'data-action="upload"' not in card and 'type="checkbox"' not in card
    assert client.post("/action/demo/05-done/posted-undo", data={"platform": "instagram"}).json()["ok"]
    assert vault.fields(vault.read(note))["status"] == "animated"
    assert client.post("/action/demo/05-done/skip", data={"platform": "instagram"}).json()["ok"] and found(project, "view=archive") == "05"
    assert client.post("/action/demo/05-done/unskip", data={"platform": "instagram"}).json()["ok"]


def test_wrong_extra_lines_are_left_out_and_shown_on_settings(project):
    project = setting(project, '[posting.extra]\nyoutube = { name = "Y" }\nview = { name = "V" }\nig = { name = "Ig", from = "soon" }\n'
                               'x = {}\nthreads = { name = "Threads", from = 2027-01-01 }')
    assert posting.names(project) == posting.PLATFORMS | {"threads": "Threads"} and len(posting.problems(project)) == 4
    assert "is not YYYY-MM-DD" in client_for(project).get("/settings").text


def test_the_page_in_every_view(filled):
    client = client_for(filled)
    page = client.get("/").text
    assert "/short/demo/05-done" not in page and 'id="col-posting"' in page and 'id="col-archived"' not in page
    assert '<span class="chip mini">Comedy</span>' in page and 'id="filters"' in page and "data-saved-views" in page
    page = client.get("/?stage=idea&stage=scripted&format=comedy&format=legend&series=demo&fb=missing&q=r").text
    assert "/short/demo/02-rice" in page and "/short/demo/03-dance" not in page and "Clear all" in page
    assert 'id="f-stage-idea" name="stage" value="idea" checked' in page and 'aria-label="Remove filter Idea"' in page
    page = client.get("/?view=archive").text
    assert "/short/demo/05-done" in page and "December 2026" in page and "/short/demo/01-mall" not in page
    page = client.get("/?view=list&sort=title&stage=idea").text
    assert 'href="/short/demo/01-mall#upload"' in page and "sort=part" in page and 'aria-sort="ascending"' in page and "/short/demo/02-rice" not in page
    assert "<script>x" not in client.get("/?q=<script>x&series=<script>x").text
    assert client.get(f"/?date=overdue&from={TODAY - timedelta(days=99)}&hook=zz&tt=zz&creature=%22").status_code == 200


def test_quick_counts_match_a_click(filled):
    every, f, names = board.rows(filled), Filters.from_query("stage=idea"), board.address_keys(filled)
    for chip in board.quick(every, f, TODAY, names):
        clicked = Filters.from_query(chip.href.partition("?")[2], names)
        assert chip.count == len(board.apply(every, clicked, TODAY)) > 0 and not chip.on


def test_quick_chips_never_lead_to_nothing_and_show_once(filled):
    every, names = board.rows(filled), board.address_keys(filled)
    chips = {c.value: c for c in board.quick(every, Filters.from_query("date=week"), TODAY, names) if c.name == "date"}
    assert chips["week"].on and Filters.from_query(chips["overdue"].href[2:]).date == ("overdue",)       # one date takes the other's place
    assert [c.label for c in board.quick(every, Filters.from_query("format=none&q=zzz"), TODAY, names)] == ["No format yet"]
    page = client_for(filled).get("/?format=none&stage=idea").text
    assert page.count('data-key="quick-format-none"') == 1 and "on-format-none" not in page and "on-stage-idea" in page
