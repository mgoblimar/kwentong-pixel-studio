"""The Schedule tab: the rows of n8n's Sheet next to the notes, with Save, Send caption and Approve.

A row can be changed only while n8n has not started on it: status "exported" and no post in it. Save also writes the note,
because the next export sends the note's times again. Approve only sets the status; n8n then posts. The studio never posts
from here. Put back in queue makes a skipped row exported again. Only the web page may call these: they are the owner's buttons.
"""

from __future__ import annotations

import csv
import logging
import os
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from kpstudio import make, notify, post, posting, results, series, sheet, shorts, vault
from kpstudio.config import Project, ProjectError, load_project
from kpstudio.make import Report
from kpstudio.results import APPROVED, CELLS, IDS, IN_STUDIO, clock, listed
from kpstudio.sheet import Row, SheetError
from kpstudio.upload import UploadError

WAITING, SKIPPED, POSTED, MANUAL = "exported", "skipped", "posted", "manual"
NEW = ("youtube_time", "facebook_date", "facebook_time", "tiktok_time")
LABELS = {"date": "YouTube date", "youtube_time": "YouTube time", "facebook_date": "Facebook date", "facebook_time": "Facebook time",
          "tiktok_date": "TikTok date", "tiktok_time": "TikTok time", "platforms": "Platforms"}
KEEP_DAYS = 14
CHECK_EVERY_S = 3600
log = logging.getLogger(__name__)
ABOUT = {     # status: (heading, what it means), in the order of the page; any other status comes after these
    WAITING: ("Waiting for your OK", "Nothing goes out until you approve it."),
    "awaiting approval": ("Awaiting approval", "n8n is waiting for the answer, view only here."),
    APPROVED: ("Approved", "n8n has your OK and uploads them, to go public at their times."),
    "manual sent": ("Manual sent", "Sent to you to post by hand, view only."),
    "uploaded": ("Uploaded", "Uploaded by n8n, view only."),
    SKIPPED: ("Skipped", "Not going out, unless you put them back in the queue."),
    POSTED: ("Posted", "Done, view only."),
}


@dataclass(frozen=True)
class Line:
    platform: str
    name: str
    on: bool
    date: str                            # always filled in: from the Sheet, else from the note
    time: str
    sent: bool                           # the studio itself uploaded it there


@dataclass(frozen=True)
class Item:
    row: Row
    details: shorts.Details | None       # None when no note, or more than one, has the row's title
    platforms: list[str]
    locked: str = ""                     # why it cannot be edited
    blocked: str = ""                    # why it cannot be approved
    lines: list[Line] = field(default_factory=list)      # one per app
    differs: list[str] = field(default_factory=list)
    posts: list[tuple[str, str]] = field(default_factory=list)      # (platform, link or '')
    late: bool = False
    skipped: bool = False
    kept_out: str = ""                   # why a skipped row cannot go back in the queue

    @property
    def manual(self) -> bool:
        return self.row.get("platforms") == MANUAL


def why_locked(row: Row) -> str:
    if done := [posting.PLATFORMS[p] for p, column in IDS.items() if row.get(column)]:
        return f"n8n already sent it to {', '.join(done)}"
    return "" if row.get("status") == WAITING else f"its status is '{row.get('status') or 'empty'}', not '{WAITING}'"


def why_blocked(project: Project, row: Row, note: dict[str, str]) -> str:
    """The studio's own uploads are not in the Sheet, so n8n would post those a second time."""
    if why := why_locked(row):
        return why
    if not listed(row) and row.get("platforms") != MANUAL:
        return "it has no platform"
    if not row.get("date"):
        return "it has no date"
    sent = [posting.PLATFORMS[p] for p in listed(row) if notify.sent(project, note, p)]
    return f"the studio already sent it to {', '.join(sent)}; untick that first" if sent else ""


def why_unsaved(row: Row) -> str:
    """The page fills an empty cell in from the note, but n8n would fall back to something else."""
    empty = any(not row.get(c) for p in listed(row) for c in CELLS[p] if c in row.values)
    return "some dates or times shown here are not in the Sheet yet; press Save first" if empty else ""


def lines(project: Project, row: Row, ours: dict[str, str], note: dict[str, str]) -> list[Line]:
    day = row.get("date") or ours.get("date", "")
    main = clock(row.get("youtube_time") or row.get("time")) or ours.get("youtube_time", "")
    out = []
    for p, (date_cell, time_cell) in CELLS.items():
        at = main if p == "youtube" else clock(row.get(time_cell)) or ours.get(time_cell) or main
        on = row.get(date_cell) or ours.get(date_cell) or day
        if p == "tiktok" and date_cell not in row.values:
            on = day                     # what n8n goes by without that column
        out.append(Line(p, posting.PLATFORMS[p], p in listed(row), on, at, notify.sent(project, note, p)))
    return out


def why_kept_out(project: Project, row: Row, note: dict[str, str]) -> str:
    """Back in the queue it can be approved, in Telegram too, so it has to pass the same checks."""
    if row.get("status").lower() != SKIPPED:
        return f"its status is '{row.get('status') or 'empty'}', not '{SKIPPED}'"
    return why_blocked(project, replace(row, values={**row.values, "status": WAITING}), note)


def item(project: Project, row: Row, found: list[shorts.Short]) -> Item:
    posts = [(posting.PLATFORMS[p], posting.ID_URL[p] + row.get(c) if p in posting.ID_URL else "") for p, c in IDS.items() if row.get(c)]
    if len(found) != 1:
        why = "no note has this title" if not found else "more than one note has this title"
        return Item(row, None, listed(row), why, why, posts=posts)
    d = shorts.details_of(project, found[0], strict=False)
    try:
        ours, differs = notify.fields(project, d, row.get("file_name")), []
    except (UploadError, OSError, ValueError) as exc:
        ours, differs = {}, [str(exc)]
    locked = why_locked(row)
    if ours and not locked:
        for key, label in LABELS.items():
            if key not in row.values:
                continue
            here, there = ours[key], clock(row.get(key)) if key.endswith("_time") else row.get(key)
            if there != here and not (key == "platforms" and set(listed(row)) == set(here.split(", "))):
                differs.append(f"{label}: Sheet {there or 'empty'}, note {here or 'empty'}")
        if "".join(row.get("caption").split()) != "".join(ours["caption"].split()):
            differs.append("Caption: not the same as in post.md")
    at = posting.when(row.get("date"))
    return Item(row, d, listed(row), locked, why_blocked(project, row, d.meta) or why_unsaved(row), lines(project, row, ours, d.meta), differs, posts,
                late=at is not None and at.date() < posting.clock(project)[1].date(),
                skipped=row.get("status").lower() == SKIPPED, kept_out=why_kept_out(project, row, d.meta))


@dataclass(frozen=True)
class Group:
    status: str
    items: list[Item]

    @property
    def look(self) -> str:
        return self.status.replace(" ", "-") if self.status in ABOUT else "other"

    @property
    def heading(self) -> str:
        return ABOUT[self.status][0] if self.status in ABOUT else self.status.capitalize() or "No status"

    @property
    def about(self) -> str:
        return ABOUT[self.status][1] if self.status in ABOUT else "A status the studio does not know, view only."


@dataclass(frozen=True)
class Page:
    groups: list[Group]
    missing: list[str]                   # columns to add to the Sheet


def page(project: Project) -> Page:
    table = sheet.read(project)
    by_title: dict[str, list[shorts.Short]] = {}
    for s in shorts.all_shorts(project):
        by_title.setdefault(s.title, []).append(s)
    groups: dict[str, list[Item]] = {}
    for row in sorted(table.rows, key=lambda r: (r.get("date") or "9999", r.get("youtube_time") or r.get("time"), r.number)):
        status = row.get("status")
        key = status.lower() if status.lower() in ABOUT.keys() - {WAITING, APPROVED} else status      # why_locked and n8n want these two spelled exactly
        if key.lower() == IN_STUDIO:
            key = APPROVED
        groups.setdefault(key, []).append(item(project, row, by_title.get(row.get("title"), [])))
    order = [*ABOUT, *sorted(k for k in groups if k not in ABOUT)]
    return Page([Group(k, groups[k]) for k in order if k in groups], [c for c in NEW if c not in table.columns])


def short_of(project: Project, title: str) -> shorts.Details:
    found = [s for s in shorts.all_shorts(project) if s.title == title]
    if len(found) != 1:
        raise SheetError(f"{len(found)} notes are called '{title}'; it needs exactly one")
    return shorts.details_of(project, found[0], strict=False)


def wanted(project: Project, form: dict, going: list[str]) -> dict[str, str]:
    """The boxes as the Sheet gets them. date is YouTube's day; without YouTube it is the first other app's, as n8n falls back to it."""
    given: dict[str, tuple[str, str]] = {}
    for p in CELLS:
        day, hour = form.get(f"{p}_date", "").strip(), form.get(f"{p}_time", "").strip()
        if p in going and not (day and hour):
            raise SheetError(f"choose a date and a time for {posting.PLATFORMS[p]}")
        series.clean(project, "planned_date", day)               # both raise for a wrong one
        series.clean(project, "planned_time", hour)
        given[p] = day, hour
    main = given[next(p for p in ("youtube", "tiktok", "facebook") if p in going)]
    given["youtube"] = given["youtube"] if "youtube" in going else main
    return {cell: value or usual for p, cells in CELLS.items() for cell, value, usual in zip(cells, given[p], main, strict=True)}


def for_note(note: dict[str, str], new: dict[str, str]) -> dict[str, str]:
    """The same for the note, where an app's own fields are there only when they differ from the planned ones."""
    values = {"planned_date": new["date"], "planned_time": new["youtube_time"]}
    for p in ("facebook", "tiktok"):
        day, hour = CELLS[p]
        other_day = new[day] != new["date"]
        values |= {day: new[day] if other_day else "", hour: new[hour] if other_day or new[hour] != new["youtube_time"] else ""}
    return {k: vault.scalar(v) for k, v in values.items() if v != note.get(k, "")}


def save(project: Project, form: dict) -> Report:
    """The day, times and platforms, first in the Sheet and then in the note."""
    title = form.get("title", "")
    d = short_of(project, title)
    manual = form.get("manual") == "on"
    going = [p for p in posting.PLATFORMS if manual or form.get(f"to_{p}") == "on"]
    if not going:
        raise SheetError("choose at least one app")
    new = wanted(project, form, going)
    note = for_note(d.meta, new)
    if not manual:
        if sent := [posting.PLATFORMS[p] for p in going if notify.sent(project, d.meta, p)]:
            raise SheetError(f"the studio already sent it to {', '.join(sent)}; untick that, or n8n posts it twice")
        before = posting.skipped(d.meta)
        skip = [p for p in before if p not in going] + [
            p for p in posting.PLATFORMS if p not in going and p not in before and p in posting.platforms(project) and not notify.sent(project, d.meta, p)]
        new["platforms"] = ", ".join(going)
        if skip != before:
            note["skip_platforms"] = f"[{', '.join(skip)}]" if skip else ""

    def check(row: Row) -> str:
        if (row.get("platforms") == MANUAL) != manual:
            return "this row changed between manual and automatic; look at it again"
        if "tiktok_date" not in row.values and "tiktok" in going and new["tiktok_date"] != new["date"]:
            return f"the Sheet has no tiktok_date column yet, so TikTok has to go out on the same day as the others: {new['date']}"
        return why_locked(row)
    sheet.change(project, title, form.get("seen", ""), new, check, optional=("tiktok_date",))
    report = Report(lines=[f"Sheet: saved {title}, {new['date']} {new['youtube_time']}"])
    try:
        changed = posting.save(project, d.short, note, f"docs: {d.short.slug} schedule", report) if note else []
    except (vault.VaultError, OSError) as exc:
        return report.fail(f"The Sheet is saved, but the note is not: {exc}. The next export would send the old times.")
    report.add(f"{make.rel(project, d.short.note)}: " + (f"set {', '.join(changed)}" if changed else "unchanged"))
    return report


def send_caption(project: Project, form: dict) -> Report:
    title = form.get("title", "")
    d = short_of(project, title)
    text = post.caption(d.files["post"].read_text(encoding="utf-8")) if "post" in d.files else ""
    if not text:
        raise SheetError("post.md has no text yet")
    sheet.change(project, title, form.get("seen", ""), {"caption": text}, why_locked)
    return Report(lines=[f"Sheet: the caption of {title} is now the one in post.md"])


def approve(project: Project, form: dict) -> Report:
    title = form.get("title", "")
    d = short_of(project, title)
    sheet.change(project, title, form.get("seen", ""), {"status": IN_STUDIO}, lambda row: why_blocked(project, row, d.meta) or why_unsaved(row))
    return Report(lines=[f"Approved: {title}. n8n posts it at its time. Do not approve it again in Telegram."])


def requeue(project: Project, form: dict) -> Report:
    title = form.get("title", "")
    d = short_of(project, title)
    sheet.change(project, title, form.get("seen", ""), {"status": WAITING}, lambda row: why_kept_out(project, row, d.meta))
    return Report(lines=[f"Back in the queue: {title}. You can edit it again, and n8n asks for your OK at its next run."])


ACTIONS = {"check": lambda project, form: results.copy(project), "requeue": requeue, "save": save, "caption": send_caption, "approve": approve}


def backup_folder(project: Project) -> Path:
    """In exports/: not in git, and copied to Google Drive with the videos."""
    return project.path("exports") / "sheet-backup"


def backup(project: Project) -> Report:
    """Today's copy of the Sheet as CSV; the newest KEEP_DAYS copies stay."""
    table = sheet.read(project)
    folder = backup_folder(project)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{posting.clock(project)[1]:%Y-%m-%d}.csv"
    part = path.with_name(path.name + ".part")
    with part.open("w", encoding="utf-8-sig", newline="") as f:      # the mark makes Excel show emoji
        out = csv.writer(f)
        columns = [c for c in table.columns if c]
        out.writerow(columns)
        out.writerows([row.get(c) for c in columns] for row in table.rows)
    os.replace(part, path)
    copies = sorted(p for p in folder.iterdir() if re.fullmatch(r"\d{4}-\d\d-\d\d\.csv", p.name))
    for old in copies[:-KEEP_DAYS]:
        old.unlink()
    return Report(lines=[f"{make.rel(project, path)}: {len(table.rows)} row(s); the newest {KEEP_DAYS} copies are kept"])


def backup_if_due(root: Path) -> bool:
    """Once a day. A Sheet that cannot be reached is a line in the log, and the next check tries again."""
    try:
        project = load_project(root)
        if not sheet.enabled(project) or (backup_folder(project) / f"{posting.clock(project)[1]:%Y-%m-%d}.csv").is_file():
            return False
        backup(project)
        return True
    except (ProjectError, UploadError, OSError, ValueError) as exc:
        log.warning("the Sheet was not backed up: %s", exc)
        return False


def copy_results(project: Project) -> Report:
    """The hourly look at what n8n posted. What it did or could not do goes in the log, as nobody is watching."""
    if not sheet.enabled(project):
        return Report()
    report = results.copy(project)
    for line in report.lines:
        if line.startswith(("error", "WARN")) or ": WARN" in line:
            log.warning("n8n's results: %s", line)
    return report


def keep_backed_up(root: Path, also: Callable[[], object] | None = None) -> None:
    """Checks at the start and every hour while the web page runs, as the VM is not on all day. also: more to do each time."""
    def work() -> None:
        while True:
            backup_if_due(root)
            if also:
                try:
                    also()
                except Exception:                # this thread has to live on for the next hour
                    log.warning("n8n's results were not copied", exc_info=True)
            pause.wait(CHECK_EVERY_S)
    pause = threading.Event()
    threading.Thread(target=work, name="sheet-backup", daemon=True).start()
