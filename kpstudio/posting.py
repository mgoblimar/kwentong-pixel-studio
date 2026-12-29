"""Where a short stands on each platform: YouTube, Facebook, TikTok and those of [posting.extra], one by one.

Worked out from the note each time. A date in posted_<platform> is the owner's word or Facebook's own answer. A scheduled
upload counts as posted only once <platform>_publish_at has passed, in the [youtube] time zone; YouTube and TikTok cannot
be asked, so that is the plan and not a proof.
Settings: [posting] platforms, the ones a short goes to unless its note lists them in skip_platforms. [posting.extra]
adds platforms that are only marked by hand, never uploaded to: instagram = { name = "Instagram", from = "2027-01-01" }.
With from, only shorts planned on that day or later go there.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date as day
from datetime import datetime, tzinfo

from kpstudio import gitops, shorts, vault
from kpstudio.config import Project
from kpstudio.make import Report, rel
from kpstudio.upload import UploadError

PLATFORMS = {"youtube": "YouTube", "facebook": "Facebook", "tiktok": "TikTok"}
SHORT = {"youtube": "YT", "facebook": "FB", "tiktok": "TT"}
DEFAULT = ("youtube", "tiktok", "facebook")
SKIPPED, POSTED, BY_SCHEDULE, SCHEDULED, UPLOADED, NOT_UPLOADED = "skipped", "posted", "posted_by_schedule", "scheduled", "uploaded", "not_uploaded"
NOT_MEANT = "not_meant"          # an extra platform's from date leaves this short out
PUBLIC = (POSTED, BY_SCHEDULE)
ID_URL = {"youtube": "https://www.youtube.com/shorts/", "facebook": "https://www.facebook.com/reel/"}
SENT_AT = {"youtube": "uploaded_at", "facebook": "facebook_at", "tiktok": "tiktok_at"}
TIKTOK_SENT = {"shared": "Shared to TikTok", "inbox": "In the TikTok inbox", "telegram": "Sent to you on Telegram"}
STAMP = "%Y-%m-%d %H:%M"
KEY = re.compile(r"[a-z][a-z0-9_]*")
# already a name in the board's address (board.py), so not free for a platform
TAKEN = ("yt", "fb", "tt", "q", "series", "stage", "format", "kind", "date", "from", "to", "video", "mine", "reason", "creature", "hook", "sort", "view")


@dataclass(frozen=True)
class State:
    name: str
    date: str = ""               # as in the note: YYYY-MM-DD, with HH:MM when known
    url: str = ""
    text: str = ""

    @property
    def public(self) -> bool:
        return self.name in PUBLIC


@dataclass(frozen=True)
class Extra:
    name: str
    start: day | None = None     # its from setting


def read_extras(project: Project) -> tuple[dict[str, Extra], list[str]]:
    """The platforms of [posting.extra], and what is wrong with the lines that are left out."""
    listed = project.settings.get("posting", {}).get("extra", {})
    if not isinstance(listed, dict):
        return {}, ["[posting.extra] must be a table of key = { name = \"...\" }."]
    found, wrong = {}, []
    for key, given in listed.items():
        name, start = (given.get("name"), given.get("from")) if isinstance(given, dict) else (None, None)
        if not KEY.fullmatch(key) or key in PLATFORMS or key in TAKEN:
            wrong.append(f"[posting.extra] {key}: this key cannot be used. Use small letters, digits and _, and not a name the studio has already.")
        elif not isinstance(name, str) or not name.strip():
            wrong.append(f"[posting.extra] {key} needs a name, as in {key} = {{ name = \"{key.capitalize()}\" }}.")
        else:
            try:
                found[key] = Extra(name.strip(), day.fromisoformat(str(start)) if start is not None else None)
            except ValueError:
                wrong.append(f"[posting.extra] {key}: from = \"{start}\" is not YYYY-MM-DD.")
    return found, wrong


def extras(project: Project) -> dict[str, Extra]:
    return read_extras(project)[0]


def problems(project: Project) -> list[str]:
    """For the Settings page; everywhere else a wrong line counts as not there."""
    return read_extras(project)[1]


def names(project: Project) -> dict[str, str]:
    """Every platform a short can be marked on, with its name."""
    return PLATFORMS | {key: extra.name for key, extra in extras(project).items()}


def clock(project: Project) -> tuple[tzinfo, datetime]:
    """The [youtube] time zone, and now in it."""
    from kpstudio.upload import youtube      # youtube imports this module
    tz = youtube.zone(youtube.settings(project))
    return tz, youtube.now().astimezone(tz)


def when(value: str) -> datetime | None:
    """YYYY-MM-DD or YYYY-MM-DD HH:MM, without a zone; None for anything else."""
    if not re.fullmatch(r"\d{4}-\d\d-\d\d( \d\d:\d\d)?", value):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def said(value: str) -> str:
    """'Sun 27 Dec 2026, 12:00', without the time when the note has none."""
    at = when(value)
    return f"{at:%a %d %b %Y}" + (f", {at:%H:%M}" if ":" in value else "") if at else value


def valid(value: str) -> bool:
    return value.lower() == "yes" or when(value) is not None


def skipped(note: dict[str, str]) -> list[str]:
    return vault.items(note.get("skip_platforms", ""))


def link(note: dict[str, str], platform: str) -> str:
    if own := note.get(f"{platform}_url", ""):
        return own if own.startswith("https://") else ""
    found = note.get(f"{platform}_id", "")
    return ID_URL[platform] + found if found and platform in ID_URL else ""


def passed(project: Project, at: str, now: datetime | None) -> bool:
    try:
        tz, current = clock(project)
    except UploadError:
        return False                             # an unreadable time zone must not make a video look posted
    then = when(at)
    return then is not None and then.replace(tzinfo=tz) <= (now or current)


def on_platform(project: Project, note: dict[str, str], platform: str, now: datetime | None = None) -> State:
    """The state without a look at skip_platforms."""
    url = link(note, platform)
    posted, status = note.get(f"posted_{platform}", ""), note.get(f"{platform}_status", "")
    if posted and valid(posted):
        date = "" if posted.lower() == "yes" else posted
        return State(POSTED, date, url, f"Posted on {said(date)}" if date else "Posted, date not known")
    if platform not in PLATFORMS:
        return State(NOT_UPLOADED, "", url, "Not posted")
    if status == "scheduled":
        at = note.get(f"{platform}_publish_at", "")
        if at and passed(project, at, now):
            return State(BY_SCHEDULE, at, url, f"Posted by schedule on {said(at)}")
        return State(SCHEDULED, at, url, f"Scheduled for {said(at)}" if at else "Scheduled, time not known")
    sent = note.get(SENT_AT[platform], "")
    if platform == "tiktok" and status in TIKTOK_SENT:
        return State(UPLOADED, sent, url, TIKTOK_SENT[status] + ", not marked as posted")
    if platform != "tiktok" and note.get(f"{platform}_id"):
        return State(UPLOADED, sent, url, f"Uploaded{f' on {said(sent)}' if sent else ''}, not marked as posted")
    return State(NOT_UPLOADED, "", url, "Not uploaded")


def state(project: Project, note: dict[str, str], platform: str, now: datetime | None = None) -> State:
    if platform in skipped(note):
        return State(SKIPPED, text="Not posting here")
    found, start = on_platform(project, note, platform, now), starts(project, platform)
    if start and not found.public and not meant(note, start):
        return State(NOT_MEANT, text=f"Only for shorts planned from {said(start.isoformat())}")
    return found


def starts(project: Project, platform: str) -> day | None:
    return extras(project)[platform].start if platform not in PLATFORMS else None


def meant(note: dict[str, str], start: day) -> bool:
    planned = when(note.get("planned_date", ""))
    return planned is not None and planned.date() >= start


def platforms(project: Project) -> list[str]:
    """The ones a short goes to: [posting] platforms, then every extra one."""
    wanted = project.settings.get("posting", {}).get("platforms", DEFAULT)
    return [*(p for p in wanted if p in PLATFORMS), *extras(project)]


def in_order(project: Project) -> list[str]:
    """The same platforms, always in the order the pages show them."""
    return [p for p in names(project) if p in platforms(project)]


def targets(project: Project, note: dict[str, str]) -> list[str]:
    leave = skipped(note)
    return [p for p in platforms(project) if p not in leave and (not (start := starts(project, p)) or meant(note, start))]


def still_open(project: Project, note: dict[str, str]) -> dict[str, State]:
    """The targets that are not posted. Those with a schedule come last: they go out by themselves."""
    states = {p: state(project, note, p) for p in targets(project, note)}
    return dict(sorted(((p, s) for p, s in states.items() if not s.public), key=lambda x: x[1].name == SCHEDULED))


def started(project: Project, note: dict[str, str]) -> bool:
    return any(on_platform(project, note, p).public for p in names(project))


def done(project: Project, note: dict[str, str]) -> bool:
    """Skipping every platform is not posting: at least one has to have the short."""
    return not still_open(project, note) and started(project, note)


def brief(project: Project, note: dict[str, str]) -> dict[str, str]:
    """A few words per platform for a table: {'YT': 'posted 2026-12-25', 'FB': 'scheduled 2026-12-27 10:00', 'TT': 'open'}."""
    words = {SKIPPED: "skipped", POSTED: "posted", BY_SCHEDULE: "posted", SCHEDULED: "scheduled", UPLOADED: "uploaded", NOT_UPLOADED: "open", NOT_MEANT: "-"}
    out = {}
    for p in in_order(project):
        s = state(project, note, p)
        out[SHORT.get(p) or names(project)[p]] = " ".join(x for x in (words[s.name], s.date if s.name in (*PUBLIC, SCHEDULED) else "") if x)
    return out


def kept(project: Project, note: dict[str, str], platform: str) -> dict[str, str]:
    """What a second copy must not wipe out: that the first one is public, since when, and its link."""
    s = on_platform(project, note, platform)
    if not s.public:
        return {}
    return {f"posted_{platform}": vault.scalar(s.date or "yes"), **({f"{platform}_url": vault.scalar(s.url)} if s.url else {})}


def cleared(note: dict[str, str], *keys: str) -> dict[str, str]:
    """Empty values for the keys the note has, so that clearing adds no new lines to it."""
    return {k: "" for k in keys if k in note}


def save(project: Project, short: shorts.Short, values: dict[str, str], message: str, report: Report) -> list[str]:
    """Write the fields, move status when that finishes or reopens the short, and commit the note. Returns the changed keys."""
    was = done(project, vault.fields(vault.read(short.note)))
    changed = vault.set_fields(short.note, values, extras(project))
    now = done(project, vault.fields(vault.read(short.note)))
    status = "posted" if now and short.status != "posted" else "animated" if was and not now and short.status == "posted" else ""
    if status:
        changed += vault.set_fields(short.note, {"status": status})
        report.add(f"status {status}")
    if changed and project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [short.note], message))
    return changed


def moment(project: Project, date: str, time: str) -> str:
    """The value for posted_<platform>; today without a date. Raises VaultError for a wrong or future one."""
    now = clock(project)[1]
    value = " ".join(x for x in (date.strip() or f"{now:%Y-%m-%d}", time.strip()) if x)
    at = when(value)
    if at is None:
        raise vault.VaultError(f"'{value}' must look like 2026-12-27, with a time like 18:00")
    if at.replace(tzinfo=now.tzinfo) > now:
        raise vault.VaultError(f"{value} has not come yet; mark it once it is posted")
    return value


def mark(project: Project, ref: str, platform: str, date: str = "", time: str = "", url: str = "",
         undo: bool = False, skip: bool | None = None) -> Report:
    """Say that a short is posted on a platform, take that back, or skip the platform for this short. Nothing is sent anywhere."""
    known = names(project)
    if platform not in known:
        return Report().fail(f"error: platform must be one of {', '.join(known)}")
    if (undo or skip is not None) and (date or time or url or (undo and skip is not None)):
        return Report().fail("error: undo, skip and unskip each go alone, without a date, time or link")
    if url and not re.fullmatch(r"https://\S+", url.strip()):
        return Report().fail("error: the link must start with https://")
    short, name = shorts.resolve(project, ref), known[platform]
    note = vault.fields(vault.read(short.note))
    leave, before = skipped(note), on_platform(project, note, platform)
    if skip is not None:
        some = [p for p in dict.fromkeys((*known, *leave)) if (skip if p == platform else p in leave)]
        values = {"skip_platforms": f"[{', '.join(some)}]"} if some else cleared(note, "skip_platforms")
        what = f"not posting on {name}" if skip else f"posting on {name} after all"
    elif undo:
        if before.name == BY_SCHEDULE:
            return Report().fail(f"error: {name} counts as posted because its schedule passed on {said(before.date)}; there is no mark to undo")
        values = cleared(note, f"posted_{platform}", f"{platform}_url")
        what = f"{name} no longer marked as posted"
    else:
        value = moment(project, date, time)
        values = {f"posted_{platform}": vault.scalar(value), **({f"{platform}_url": vault.scalar(url.strip())} if url else {})}
        if platform in leave:
            rest = [p for p in leave if p != platform]
            values["skip_platforms"] = f"[{', '.join(rest)}]" if rest else ""
        what = f"posted on {name}, {said(value)}"
    report = Report(lines=[f"{rel(project, short.note)}: {what}"])
    if not save(project, short, values, f"docs: {short.slug} {what}", report):
        report.lines[0] += " (unchanged)"
    left = still_open(project, vault.fields(vault.read(short.note)))
    report.add(f"still open: {', '.join(known[p] + (' (scheduled)' if s.name == SCHEDULED else '') for p, s in left.items())}" if left else "nothing is open")
    return report


def pips(project: Project, note: dict[str, str]) -> list[dict[str, str]]:
    """One mark per platform for a card, none where the short is not meant to go. The page has a colour for each of the
    five looks; a passed schedule looks posted. letters: what an extra platform shows, as it has no icon."""
    out, known = [], names(project)
    for p in in_order(project):
        s = state(project, note, p)
        if s.name != NOT_MEANT:
            out.append({"platform": p, "look": POSTED if s.public else s.name, "text": f"{known[p]}: {s.text[0].lower()}{s.text[1:]}",
                        "letters": "" if p in PLATFORMS else known[p][:2].upper()})
    return out


def planned_chip(project: Project, note: dict[str, str]) -> tuple[str, bool]:
    """(planned date in short, overdue). Overdue: the day is over and a platform is still neither posted, scheduled nor skipped."""
    planned = note.get("planned_date", "")
    try:
        on, today = day.fromisoformat(planned), clock(project)[1].date()
    except (ValueError, UploadError):
        return planned, False
    waiting = any(s.name != SCHEDULED for s in still_open(project, note).values())
    return f"{on.day} {on:%b}" + (f" {on.year}" if on.year != today.year else ""), on < today and waiting


def due(project: Project, note: dict[str, str]) -> bool:
    """The planned day has come and a platform is open. One with a schedule goes out by itself, so it does not count."""
    if all(s.name == SCHEDULED for s in still_open(project, note).values()):
        return False
    try:
        return day.fromisoformat(note.get("planned_date", "")) <= clock(project)[1].date()
    except (ValueError, UploadError):
        return False
