"""Posting status per platform: the states, marking, Check Facebook, the migration and the pages. Facebook is faked as in test_facebook."""

from datetime import UTC, datetime, timedelta

import pytest

from kpstudio import posting, review, series, shorts, vault
from kpstudio.cli import main
from kpstudio.config import Project
from kpstudio.upload import facebook, migrate, panel, youtube

import test_facebook
import test_upload
from test_gallery import client_for
from test_phase3 import NOTE, add_note
from test_upload import REF, later, note_of

google, meta, ready_for_google, ready = test_upload.google, test_facebook.meta, test_upload.ready, test_facebook.ready
NOON = datetime(2026, 12, 27, 4, tzinfo=UTC)             # 12:00 in the studio's +08:00
SLUG = "02-lost-in-the-mall"


def put(project, ref=REF, **values):
    vault.set_fields(shorts.resolve(project, ref).note, {k: vault.scalar(v) for k, v in values.items()})


@pytest.mark.parametrize("note, name, date", [
    ({}, "not_uploaded", ""),
    ({"youtube_id": "a", "youtube_status": "private", "uploaded_at": "2026-12-26 19:01"}, "uploaded", "2026-12-26 19:01"),
    ({"youtube_id": "a", "youtube_status": "scheduled"}, "scheduled", ""),
    ({"youtube_id": "a", "youtube_status": "scheduled", "youtube_publish_at": "2026-12-27 12:01"}, "scheduled", "2026-12-27 12:01"),
    ({"youtube_id": "a", "youtube_status": "scheduled", "youtube_publish_at": "2026-12-27 12:00"}, "posted_by_schedule", "2026-12-27 12:00"),
    ({"youtube_id": "a", "youtube_status": "private", "youtube_publish_at": "2026-12-27 12:00"}, "uploaded", ""),
    ({"youtube_status": "scheduled", "youtube_publish_at": "2026-12-28 12:00", "posted_youtube": "2026-12-26"}, "posted", "2026-12-26"),
    ({"posted_youtube": "yes"}, "posted", ""),
    ({"posted_youtube": "last week"}, "not_uploaded", ""),
    ({"posted_youtube": "yes", "skip_platforms": "[tiktok, youtube]"}, "skipped", "")])
def test_states_in_order(project, note, name, date):
    found = posting.state(project, note, "youtube", NOON)
    assert (found.name, found.date) == (name, date)


def test_links_tiktok_and_a_wrong_time_zone(project):
    assert posting.state(project, {"youtube_id": "ab"}, "youtube").url == "https://www.youtube.com/shorts/ab"
    assert posting.state(project, {"facebook_id": "7"}, "facebook").url == "https://www.facebook.com/reel/7"
    assert posting.state(project, {"facebook_id": "7", "facebook_url": "https://fb.example/x"}, "facebook").url == "https://fb.example/x"
    for status in ("shared", "inbox"):
        assert posting.state(project, {"tiktok_status": status}, "tiktok").name == "uploaded"
    wrong = Project(project.root, {"youtube": {"utc_offset": "Manila"}})
    assert posting.state(wrong, {"youtube_status": "scheduled", "youtube_publish_at": "2020-01-01 10:00"}, "youtube").name == "scheduled"


def test_done_with_a_skip_and_the_setting(project):
    note = {"posted_youtube": "yes", "posted_facebook": "2026-12-25"}
    assert posting.targets(project, note) == ["youtube", "tiktok", "facebook"] and not posting.done(project, note)
    assert posting.done(project, note | {"skip_platforms": "[tiktok]"})
    assert not posting.done(project, {"skip_platforms": "[youtube, tiktok, facebook]"})           # posted nowhere
    assert posting.done(Project(project.root, {"posting": {"platforms": ["youtube"]}}), {"posted_youtube": "yes"})
    text = "---\nskip_platforms:\n  - tiktok\n  - facebook\nstatus: idea\n---\n"                  # as Obsidian writes a list
    assert posting.skipped(vault.fields(text)) == ["tiktok", "facebook"]


def test_card_pips_and_the_planned_chip(project):
    today = posting.clock(project)[1].date()
    past, ahead = (today - timedelta(days=400)).isoformat(), (today + timedelta(days=1)).isoformat()
    note = {"posted_youtube": "2026-12-20", "facebook_status": "scheduled", "facebook_publish_at": "2099-01-01 10:00", "skip_platforms": "[tiktok]"}
    assert [(p["platform"], p["look"]) for p in posting.pips(project, note)] == [("youtube", "posted"), ("facebook", "scheduled"), ("tiktok", "skipped")]
    assert not posting.planned_chip(project, note | {"planned_date": past})[1]                    # nothing waits for the owner
    text, late = posting.planned_chip(project, {"planned_date": past})
    assert late and text.endswith(past[:4])                                                       # another year is written out
    assert not posting.planned_chip(project, {"planned_date": today.isoformat()})[1] and not posting.planned_chip(project, {"planned_date": ahead})[1]
    assert posting.planned_chip(project, {}) == ("", False) and posting.planned_chip(project, {"planned_date": "soon"}) == ("soon", False)


def test_mark_and_undo_flip_the_status(project):
    note = add_note(project.root, NOTE.replace("status: idea", "status: animated"))

    def status():
        return vault.fields(vault.read(note))["status"]

    assert posting.mark(project, SLUG, "youtube", "2026-12-20", "18:00", "https://youtu.be/x").ok
    raw = vault.read(note)
    assert 'posted_youtube: "2026-12-20 18:00"\r\n' in raw and raw.count("\r\n") == raw.count("\n") and status() == "animated"
    assert posting.mark(project, SLUG, "facebook").ok and "still open: TikTok" in posting.mark(project, SLUG, "facebook").text()
    assert posting.mark(project, SLUG, "tiktok", skip=True).ok and "skip_platforms: [tiktok]" in vault.read(note)
    assert status() == "posted"
    assert posting.mark(project, SLUG, "youtube", undo=True).ok and status() == "animated"
    assert not vault.fields(vault.read(note))["youtube_url"]
    assert posting.mark(project, SLUG, "youtube").ok and status() == "posted"
    assert posting.mark(project, SLUG, "tiktok", skip=False).ok and status() == "animated"

    before = vault.read(note)
    with pytest.raises(vault.VaultError, match="has not come yet"):
        posting.mark(project, SLUG, "tiktok", "2099-01-01")
    with pytest.raises(vault.VaultError, match="must look like"):
        posting.mark(project, SLUG, "tiktok", "20 Dec")
    assert not posting.mark(project, SLUG, "tiktok", url="javascript:x").ok and not posting.mark(project, SLUG, "myspace").ok
    assert not posting.mark(project, SLUG, "tiktok", "2026-12-20", undo=True).ok and vault.read(note) == before


def test_a_passed_schedule_has_no_mark_to_undo(project):
    add_note(project.root)
    put(project, SLUG, youtube_status="scheduled", youtube_publish_at="2026-01-01 10:00")
    assert "no mark to undo" in posting.mark(project, SLUG, "youtube", undo=True).text()


def reel(published=False, at="", **more) -> dict:
    return {"published": published, "created_time": "2026-12-26T02:00:00+0000", "permalink_url": "/reel/77/", "id": "77",
            **({"scheduled_publish_time": at} if at else {}), **more}


def test_check_facebook(ready, meta):
    test_facebook.sign_in(ready)
    assert "no facebook_id" in facebook.check(ready, REF).text()
    put(ready, facebook_id="77", facebook_status="draft")
    ahead = (datetime.now(UTC) + timedelta(days=3)).replace(hour=2, minute=0, second=0, microsecond=0)

    for given in (ahead.strftime("%Y-%m-%dT%H:%M:%S+0000"), int(ahead.timestamp())):              # Facebook uses both forms
        meta.reel = reel(at=given)
        assert "scheduled for" in facebook.check(ready, REF).text()
    note = note_of(ready)
    assert note["facebook_publish_at"] == f"{ahead:%Y-%m-%d} 10:00" and note["facebook_url"] == "https://www.facebook.com/reel/77/"
    assert note["facebook_status"] == "scheduled" and "posted_facebook" not in note

    meta.reel = reel(at="2026-01-01T00:00:00+0000")                                               # its time passed, but it is not out
    assert "its time has passed" in facebook.check(ready, REF).text()
    assert posting.state(ready, note_of(ready), "facebook").name == "uploaded"
    meta.reel = reel()
    assert "a draft" in facebook.check(ready, REF).text() and "posted_facebook" not in note_of(ready)

    put(ready, posted_youtube="yes", posted_tiktok="yes")
    meta.reel = reel(published=True, permalink_url="https://evil.example/reel/77")
    assert "posted on Sat 26 Dec 2026, 10:00" in facebook.check(ready, REF).text()
    note = note_of(ready)
    assert note["posted_facebook"] == "2026-12-26 10:00" and "evil" not in note["facebook_url"] and note["status"] == "posted"
    assert {method for method, url in meta.calls if "/77" in url} == {"GET"}


def test_a_second_copy_keeps_that_the_first_is_public(ready, google, monkeypatch):
    test_upload.sign_in(ready)
    assert youtube.upload(ready, REF).ok
    later(monkeypatch, days=11)
    test_upload.sign_in(ready)
    assert posting.state(ready, note_of(ready), "youtube").name == "posted_by_schedule"
    assert youtube.upload(ready, REF, again="-vid_1").ok and "publishAt" not in google.video["status"]
    assert posting.state(ready, note_of(ready), "youtube").name == "posted"
    put(ready, posted_youtube="", youtube_id="", skip_platforms="[youtube]")
    assert "chose not to post" in youtube.plan(ready, shorts.details(ready, REF)).problem


def migration_vault(project):
    """One note per rule, next to the short that `ready` made."""
    def add(name, *lines):
        return add_note(project.root, NOTE.replace("posted_youtube:", "posted_youtube:\r\n" + "\r\n".join(lines) if lines else "posted_youtube:"), name)
    add("11 Old.md")
    add("12 Timed.md", "youtube_id: b", "youtube_status: scheduled", "planned_date: 2026-12-27", 'planned_time: "12:00"', 'facebook_id: "77"', "facebook_status: scheduled")
    add("13 Odd.md", "posted_tiktok: last week")
    for name in ("11-old", "12-timed"):
        put(project, name, status="posted")


def test_migration_dry_run_then_write(ready, meta):
    migration_vault(ready)
    notes = {p: p.read_bytes() for p in vault.notes(ready)}
    assert "Facebook not checked: Connect Facebook first" in migrate.migrate(ready).text()
    test_facebook.sign_in(ready)
    ahead = (datetime.now(UTC) + timedelta(days=3)).replace(hour=2, minute=0)
    meta.reel = reel(at=ahead.strftime("%Y-%m-%dT%H:%M:%S+0000"))
    text = migrate.migrate(ready).text()
    assert "nothing is written" in text and {p: p.read_bytes() for p in vault.notes(ready)} == notes
    assert "planned date, check in YouTube Studio" in text and "last week" in text and "fix by hand" in text

    assert migrate.migrate(ready, write=True).ok

    def fields(slug):
        return vault.fields(vault.read(shorts.resolve(ready, slug).note))
    old, timed, odd = fields("11-old"), fields("12-timed"), fields("13-odd")
    assert (old["posted_youtube"], old["posted_tiktok"], old.get("posted_facebook")) == ("yes", "yes", None)
    assert timed["youtube_publish_at"] == "2026-12-27 12:00" and not timed["posted_youtube"] and "posted_tiktok" not in timed
    assert timed["facebook_publish_at"] == f"{ahead:%Y-%m-%d} 10:00" and "posted_facebook" not in timed                  # a scheduled Reel is not posted
    assert posting.state(ready, timed, "facebook").name == "scheduled" and odd["posted_tiktok"] == "last week"
    assert [fields(s)["status"] for s in ("11-old", "12-timed", "13-odd")] == ["posted", "posted", "idea"]
    assert "0 change(s)" in migrate.migrate(ready).text()

    meta.reel = reel(published=True)
    assert migrate.migrate(ready, write=True).ok and fields("12-timed")["posted_facebook"] == "2026-12-26 10:00"


def test_pages_and_actions_use_the_same_text(ready, capsys):
    client, page = client_for(ready), f"/short/{REF}"
    assert "Mark posted on YouTube" in client.get(page).text and "Mark as posted" not in client.get(page).text
    result = client.post(f"/action/{REF}/posted", data={"platform": "youtube", "date": "2026-12-20", "url": "https://youtu.be/x"}).json()
    assert result["ok"] and main(["--project", str(ready.root), "posted", REF, "youtube", "--date", "2026-12-20", "--url", "https://youtu.be/x"]) == 0
    assert capsys.readouterr().out.splitlines()[0] == result["text"].splitlines()[0] + " (unchanged)"
    shown = client.get(page).text
    assert "Posted on Sun 20 Dec 2026" in shown and 'href="https://youtu.be/x"' in shown and 'data-action="posted-undo"' in shown
    assert "Open: TikTok, Facebook" in shown and 'data-action="posted" data-send="platform=tiktok"' in shown
    assert client.post(f"/action/{REF}/skip", data={"platform": "tiktok"}).json()["ok"] and "Post here after all" in client.get(page).text
    assert client.post(f"/action/{REF}/unskip", data={"platform": "tiktok"}).json()["ok"]
    assert client.post(f"/action/{REF}/posted-undo", data={"platform": "youtube"}).json()["ok"] and not note_of(ready)["posted_youtube"]
    assert not client.post(f"/action/{REF}/posted", data={"platform": "x"}).json()["ok"]

    assert client.post(f"/action/{REF}/planned", data={"planned_date": "2026-12-20", "planned_time": "19:00"}).json()["ok"]
    assert (note_of(ready)["planned_date"], note_of(ready)["planned_time"]) == ("2026-12-20", "19:00")
    assert not client.post(f"/action/{REF}/planned", data={"planned_date": "2026-12-20", "planned_time": "7pm"}).json()["ok"]
    assert "Posted: no" in panel.status(ready, REF).text()


def test_due_and_the_series_row(ready):
    def listed():
        return [s.slug for s in shorts.all_shorts(ready) if "post" in {r.key for r in review.reasons(ready, s)}]

    assert listed() == []                                                        # planned in 10 days
    put(ready, planned_date="2026-12-20")
    assert listed() == ["01-test"]
    put(ready, planned_date="")
    assert listed() == []                                                        # no day to post on
    put(ready, planned_date="2026-12-20", posted_youtube="2026-12-20", posted_tiktok="yes", facebook_status="scheduled", facebook_publish_at="2099-01-01 10:00")
    short = shorts.resolve(ready, REF)
    text = series.row(ready, series.Episode(short, 1, note_of(ready), []))["posted"]
    assert text == "YT posted 2026-12-20, FB scheduled 2099-01-01 10:00, TT posted"
    assert listed() == []                                                        # the schedule posts it
    put(ready, facebook_status="", facebook_publish_at="")
    assert listed() == ["01-test"]
    put(ready, skip_platforms="[facebook]")
    assert listed() == []
