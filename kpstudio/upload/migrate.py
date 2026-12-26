"""One-time move to a posting status per platform (posting.py): `kpstudio migrate-posting`.

It prints what would change and writes nothing; --write applies it and makes one commit of the changed notes.
Only Facebook can be asked. For YouTube and TikTok the note's old status is all there is. status itself never changes.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from kpstudio import gitops, posting, shorts, vault
from kpstudio.config import Project
from kpstudio.make import Report
from kpstudio.upload import UploadError, facebook, youtube

HEAD = ("short", "platform", "field", "old", "new", "source")


@dataclass(frozen=True)
class Row:
    short: shorts.Short
    platform: str
    field: str
    old: str
    new: str                     # "" is only a remark: nothing is written
    source: str


def on_facebook(project: Project, short: shorts.Short, note: dict[str, str]) -> Iterator[Row]:
    try:
        data = facebook.read_back(facebook.page_of(project), note["facebook_id"])
    except UploadError as exc:
        yield Row(short, "facebook", "", "", "", f"Facebook not checked: {exc}")
        return
    found = facebook.as_fields(data, *posting.clock(project))
    if found.get("facebook_status") == "draft":
        yield Row(short, "facebook", "", "", "", "Facebook: not published and no time ahead, unchanged")
        return
    for key, new in found.items():
        old = note.get(key, "")
        if old != new and not (key == "posted_facebook" and old):
            yield Row(short, "facebook", key, old, new, "Facebook")


def on_youtube(project: Project, short: shorts.Short, note: dict[str, str]) -> Iterator[Row]:
    if note.get("youtube_id") and note.get("youtube_status") == "scheduled":
        if note.get("youtube_publish_at"):
            return
        try:
            at = youtube.planned_at(note, youtube.settings(project))
        except UploadError as exc:
            yield Row(short, "youtube", "youtube_publish_at", "", "", f"fix by hand: {exc}")
            return
        if at:
            yield Row(short, "youtube", "youtube_publish_at", "", f"{at:{posting.STAMP}}", "planned date, check in YouTube Studio")
        else:
            yield Row(short, "youtube", "youtube_publish_at", "", "", "fix by hand: scheduled, but the note has no planned date")
    elif short.status == "posted" and not note.get("posted_youtube"):
        yield Row(short, "youtube", "posted_youtube", "", "yes", "status posted")


def rows(project: Project) -> Iterator[Row]:
    for short in shorts.all_shorts(project):
        note = vault.fields(vault.read(short.note))
        for platform in posting.PLATFORMS:
            key = f"posted_{platform}"
            if note.get(key) and not posting.valid(note[key]):
                yield Row(short, platform, key, note[key], "", "fix by hand: not a date or yes")
        if note.get("facebook_id"):
            yield from on_facebook(project, short, note)
        leave = posting.skipped(note)
        if "youtube" not in leave:
            yield from on_youtube(project, short, note)
        if "tiktok" not in leave and short.status == "posted" and not note.get("posted_tiktok"):
            if note.get("youtube_id") and note.get("youtube_status") == "scheduled":      # so status was set before the short was out
                yield Row(short, "tiktok", "", "", "", "left open: status says posted, but YouTube was only scheduled")
            else:
                yield Row(short, "tiktok", "posted_tiktok", "", "yes", "status posted")


def migrate(project: Project, write: bool = False) -> Report:
    found = list(rows(project))
    table = [HEAD, *((r.short.slug, r.platform, r.field or "-", r.old or "-", r.new or "-", r.source) for r in found)]
    widths = [max(len(line[i]) for line in table) for i in range(len(HEAD))]
    report = Report(lines=["  ".join(cell.ljust(w) for cell, w in zip(line, widths, strict=True)).rstrip() for line in table])
    values: dict[shorts.Short, dict[str, str]] = {}
    for r in found:
        if r.new:
            values.setdefault(r.short, {})[r.field] = vault.scalar(r.new)
    total = f"{sum(map(len, values.values()))} change(s) in {len(values)} note(s)"
    if not write:
        report.add(f"{total}; nothing is written. Add --write to apply them.")
        return report
    for short, fields in values.items():
        vault.set_fields(short.note, fields)
    report.add(f"{total}, written")
    if values and project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [s.note for s in values], "docs: posting status per platform"))
    return report
