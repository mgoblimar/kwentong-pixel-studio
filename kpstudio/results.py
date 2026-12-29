"""What n8n did with a short, from its row in the Sheet: copied into the note, and what the short's page must hold back.

An ID in the Sheet means uploaded, not public: n8n leaves YouTube private and Facebook a draft when the time is too close,
and never looks again. So nothing here says posted; the owner's Mark posted, Check Facebook or a passed schedule does.
youtube_publish_at and facebook_publish_at in the Sheet say which it was: a date and time, or private / draft. Without them
it counts as scheduled only while its time is still to come. tiktok_sent is when n8n sent the owner the video on Telegram.

copy() writes each upload once and remembers it in n8n_copied, so an Undo or "I deleted it" by the owner is not filled in
again. It never replaces what the note has.
"""

from __future__ import annotations

import re
from datetime import timedelta

from kpstudio import posting, sheet, shorts, vault
from kpstudio.config import Project
from kpstudio.make import Report
from kpstudio.sheet import Row, Table
from kpstudio.upload import UploadError

APPROVED = "approved"                    # n8n sets it once it has taken an approval
IN_STUDIO = "approved in studio"         # what Approve writes; n8n looks for exactly this
IDS = {"youtube": "youtube_id", "facebook": "facebook_id", "tiktok": "tiktok_sent"}      # n8n fills these in
CELLS = {"youtube": ("date", "youtube_time"), "facebook": ("facebook_date", "facebook_time"), "tiktok": ("tiktok_date", "tiktok_time")}
COPIED = "n8n_copied"
PAGE_AGE_S = 60
NOT_PUBLIC = {"youtube": "private", "facebook": "draft"}
CLOSEST, FARTHEST = timedelta(minutes=15), timedelta(days=29)      # n8n schedules only between these; the far end is Facebook's


def clock(value: str) -> str:
    """'9:00' as Google may show it -> '09:00'."""
    return value.zfill(5) if ":" in value else value


def listed(row: Row) -> list[str]:
    given = [p.strip().lower() for p in row.get("platforms").split(",")]
    return [p for p in posting.PLATFORMS if p in given]


def due(row: Row, platform: str) -> str:
    """When the row says it goes out, as the note writes it; '' when that cannot be read."""
    day, hour = CELLS[platform]
    date = row.get(day) or row.get("date")
    full = f"{date} {clock(row.get(hour) or row.get('youtube_time') or row.get('time'))}".strip()
    return full if posting.when(full) else date if posting.when(date) else ""


def mark(row: Row, platform: str) -> str:
    """What n8n_copied remembers. TikTok gives no ID, so there it is only the app."""
    return platform if platform == "tiktok" else f"{platform}:{row.get(IDS[platform])}"


def upload_state(project: Project, row: Row, platform: str) -> tuple[dict[str, str], str]:
    """How the upload was left there, as note fields and in words. No status when the Sheet cannot tell."""
    given, hidden = row.get(f"{platform}_publish_at"), NOT_PUBLIC[platform]
    if given.lower() == hidden:
        return {f"{platform}_status": hidden}, f"uploaded, {hidden}"
    at = given or due(row, platform)
    then = posting.when(at) if ":" in at else None
    if then:
        tz, now = posting.clock(project)
        left = then.replace(tzinfo=tz) - now
        if given or (left >= CLOSEST and (platform != "facebook" or left <= FARTHEST)):
            return {f"{platform}_status": "scheduled", f"{platform}_publish_at": vault.scalar(at)}, f"uploaded, scheduled for {posting.said(at)}"
    return {}, "uploaded; look there if it is public, then mark it as posted"


def fields(project: Project, note: dict[str, str], row: Row) -> tuple[dict[str, str], list[str]]:
    """The note's new values, and a line per app about them."""
    done, leave = vault.items(note.get(COPIED, "")), posting.skipped(note)
    values: dict[str, str] = {}
    said: list[str] = []
    fresh = [p for p, column in IDS.items() if row.get(column) and mark(row, p) not in done]
    for p in fresh:
        name, found, before = posting.PLATFORMS[p], row.get(IDS[p]), posting.on_platform(project, note, p)
        if p == "tiktok":
            if before.name == posting.NOT_UPLOADED:
                values |= {"tiktok_status": "telegram", **({"tiktok_at": vault.scalar(found)} if posting.when(found) else {})}
            said.append(f"{name}: video sent to you on Telegram; mark it as posted once it is out")
            continue
        if not re.fullmatch(r"[\w-]+", found):
            raise vault.VaultError(f"the Sheet's {IDS[p]} is not an ID")
        if (own := note.get(f"{p}_id", "")) and own != found:
            said.append(f"WARN {name}: the note has {own} and n8n uploaded {found}. There may be two; the note was left as it is")
            continue
        values[f"{p}_id"] = vault.scalar(found)
        if before.public:
            said.append(f"{name}: ID added")
            continue
        state, words = upload_state(project, row, p)
        values |= state
        said.append(f"{name}: {words}")
    if fresh:
        values[COPIED] = f"[{', '.join([*done, *(mark(row, p) for p in fresh)])}]"
        if any(p in fresh for p in leave):
            rest = [p for p in leave if p not in fresh]
            values["skip_platforms"] = f"[{', '.join(rest)}]" if rest else ""
    return values, said


def copy(project: Project) -> Report:
    """Every row n8n has sent out, into the note with its title. Only the notes change, never the Sheet."""
    by_title: dict[str, list[shorts.Short]] = {}
    for s in shorts.all_shorts(project):
        by_title.setdefault(s.title, []).append(s)
    report = Report()
    for row in sheet.read(project).rows:
        title, found = row.get("title"), by_title.get(row.get("title"), [])
        if not any(row.get(c) for c in IDS.values()):
            continue
        if len(found) != 1:
            report.add(f"{title or 'a row without a title'}: left out, {len(found)} notes have this title")
            continue
        try:
            values, said = fields(project, vault.fields(vault.read(found[0].note)), row)
            if values:
                report.lines += [f"{title}: {line}" for line in said]
                posting.save(project, found[0], values, f"docs: {found[0].slug} uploaded by n8n", report)
        except (vault.VaultError, UploadError, OSError) as exc:
            report.fail(f"error: {title}: {exc}")
    if not report.lines:
        report.add("nothing new from n8n")
    return report


def held(note: dict[str, str], row: Row) -> dict[str, str]:
    """Why an app must not be uploaded to from the studio: n8n has done it, or is going to. Never TikTok, which n8n does not post to."""
    out, done = {}, vault.items(note.get(COPIED, ""))
    for p in NOT_PUBLIC:
        if row.get(IDS[p]):
            if mark(row, p) not in done:
                out[p] = "n8n has already uploaded it there. Press Check n8n's results on the Schedule tab to show that here."
        elif row.get("status").lower() in (APPROVED, IN_STUDIO) and p in listed(row):
            at = due(row, p)
            out[p] = f"Approved: n8n will post it{f' on {posting.said(at)}' if at else ''}. To post it from here instead, first set its status to skipped in the Sheet."
    return out


def holds(project: Project, title: str, note: dict[str, str], fresh: bool = False) -> tuple[dict[str, str], str]:
    """(held apps, why the Sheet could not be read). Without an answer the last good copy counts, so a short known as approved
    stays held; one never seen is not, because Upload is the way out when the Sheet is down."""
    if not sheet.enabled(project) or posting.done(project, note):
        return {}, ""
    table, problem = sheet.peek(project, 0 if fresh else PAGE_AGE_S)
    out: dict[str, str] = {}
    for row in (table or Table([], [])).rows:
        if row.get("title") == title:
            out |= held(note, row)
    return out, problem
