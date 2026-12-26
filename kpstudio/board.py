"""The Shorts board: one Row per short, and the filters that the page keeps in its address.

A row is worked out from the short's files and kept in memory until one of them changes, or until a scheduled upload in it
goes public or its planned day comes, because those change the row without any file changing.
Address: repeated names widen (stage=idea&stage=scripted), different names narrow. yt, fb and tt are the built-in platforms;
an extra platform goes by its own key. Settings: [board] formats (series.py) and [posting] (posting.py).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode

from kpstudio import dance, gallery, posting, review, series, shorts, vault, workflow
from kpstudio.config import CONFIG_NAME, Project
from kpstudio.golden import GOLDEN_FILE
from kpstudio.hook import HOOK_FILE
from kpstudio.shorts import Short
from kpstudio.upload import UploadError

STAGES = ("idea", "scripted", "animated", "posting", "archived")
SHORT_KEYS = {"yt": "youtube", "fb": "facebook", "tt": "tiktok"}
Values = tuple[str, ...]


# ---------- rows

@dataclass(frozen=True)
class Row:
    short: Short
    series: str
    part: int | None
    title: str
    hook: str
    stage: str
    formats: Values
    kind: str                         # trailer, dance or story
    planned: date | None
    time: str                         # planned_time
    states: dict[str, posting.State]  # by platform
    done: bool                        # posted wherever it goes
    video: str                        # idea, script, made or approved
    has_post: bool                    # post.md is written
    reasons: tuple[review.Reason, ...]      # why it waits on the owner
    creatures: Values
    hook_level: str
    flow: workflow.Flow
    out_on: str                       # newest day it was posted, else the planned one; "" when neither is known
    changed: float
    gif: int                          # when the preview was made, 0 without one
    meta: dict[str, str]              # the note's frontmatter

    @property
    def mine(self) -> bool:
        return bool(self.reasons)

    @property
    def words(self) -> str:
        """What the search looks through."""
        return " ".join((self.title, self.hook, self.short.slug, *self.creatures, *self.formats)).lower()


@dataclass(frozen=True)
class Kept:
    note: tuple
    files: tuple
    until: datetime | None            # when a scheduled upload in the row goes public, or its planned day starts
    row: Row


_kept: dict[Path, tuple[tuple, dict[Path, Kept]]] = {}      # project folder -> stamp of kpstudio.toml, rows by note


def stamp(path: Path) -> tuple[int, int]:
    try:
        found = path.stat()
    except OSError:
        return 0, 0
    return found.st_mtime_ns, found.st_size


def stamps(project: Project, short: Short) -> tuple:
    """Everything a row is made from, except the note."""
    named = [short.folder / name for name in ("scene.json", "effects.py", GOLDEN_FILE, HOOK_FILE)]
    return tuple((p.name, *stamp(p)) for p in (*named, *dance.files(short.folder), *shorts.media(project, short).values()))


def waiting_stamps(short: Short, runs: list[Path]) -> tuple:
    """What only the reasons are made from. A folder's own time changes when a file in it is added, replaced or removed."""
    return tuple((str(p), *stamp(p)) for p in (short.folder / "ref", *(p for run in runs for p in (run, run / gallery.REVIEW_FILE))))


def stage_of(row_states: Iterable[posting.State], done: bool, status: str) -> str:
    if done:
        return "archived"
    if status == "posted" or any(s.public or s.name == posting.SCHEDULED for s in row_states):
        return "posting"
    return status if status in STAGES else "idea"


def build(project: Project, short: Short, runs: list[Path], changed: float = 0) -> Row:
    d = shorts.details_of(project, short, strict=False)
    meta, flow = d.meta, workflow.flow(project, d)
    states = {p: posting.state(project, meta, p) for p in posting.in_order(project)}
    done, planned = posting.done(project, meta), posting.when(meta.get("planned_date", ""))
    video = "approved" if workflow.approved(d) else "made" if "mp4" in d.files else "script" if short.scene.is_file() else "idea"
    kind = "trailer" if meta.get("kind") == "trailer" else "dance" if dance.files(short.folder) else "story"
    days = [s.date[:10] for s in states.values() if s.public and s.date]
    return Row(short=short, series=short.series, part=series.position(meta, short), title=short.title, hook=d.brief["hook"],
               stage=stage_of((states[p] for p in posting.targets(project, meta)), done, short.status),
               formats=tuple(vault.items(meta.get("format", ""))), kind=kind,
               planned=planned.date() if planned else None, time=meta.get("planned_time", ""), states=states, done=done,
               video=video, has_post="post" in d.files,
               reasons=tuple(review.look(project, d, runs).reasons),
               creatures=tuple(vault.items(meta.get("creature", ""))), hook_level=workflow.hook_level(d), flow=flow,
               out_on=max(days) if days else f"{planned:%Y-%m-%d}" if planned else "", changed=changed,
               gif=int(d.files["gif"].stat().st_mtime) if "gif" in d.files else 0, meta=meta)


def now_of(project: Project) -> datetime | None:
    try:
        return posting.clock(project)[1]
    except UploadError:                    # a wrong utc_offset; Connections says so
        return None


def today_of(project: Project) -> date:
    now = now_of(project)
    return now.date() if now else date.today()


def next_change(row: Row, now: datetime | None) -> datetime | None:
    if not now:
        return None
    times = [posting.when(s.date) for s in row.states.values() if s.name == posting.SCHEDULED]
    if row.planned and row.planned > now.date():
        times.append(datetime.combine(row.planned, time()))
    return min((t.replace(tzinfo=now.tzinfo) for t in times if t), default=None)


def rows(project: Project) -> list[Row]:
    """Every short. Only one whose files changed since the last call is read again."""
    settings, now = stamp(project.root / CONFIG_NAME), now_of(project)
    before, old = _kept.get(project.root, (None, {}))
    if before != settings:
        old = {}
    fresh: dict[Path, Kept] = {}
    found = []
    for note in vault.notes(project):
        known, written = old.get(note), stamp(note)
        found.append((note, known, written, known.row.short if known and known.note == written else shorts.from_note(project, note)))
    runs = review.linked_runs(project, [short.slug for *_, short in found])
    for note, known, written, short in found:
        own = runs.get(short.slug, [])
        made = stamps(project, short)
        files = (made, waiting_stamps(short, own))
        if not known or (known.note, known.files) != (written, files) or (known.until and now and known.until <= now):
            row = build(project, short, own, max(written[0], *(f[1] for f in made)) / 1e9)
            known = Kept(written, files, next_change(row, now), row)
        fresh[note] = known
    _kept[project.root] = settings, fresh
    return [k.row for k in fresh.values()]


# ---------- filters

LABELS: dict[str, dict[str, str]] = {
    "stage": {s: s.capitalize() for s in STAGES},
    "kind": {"story": "Story", "dance": "Dance", "trailer": "Trailer"},
    "date": {"today": "Today", "tomorrow": "Tomorrow", "week": "This week", "next7": "Next 7 days", "month": "This month",
             "overdue": "Overdue", "none": "No date"},
    "video": {"idea": "No scene yet", "script": "Script only", "made": "Video made", "approved": "Approved", "ready": "Ready to post"},
    "mine": {"yes": "Waiting on me"},
    "reason": review.KEYS,
    "hook": {"pass": "Hook: pass", "warn": "Hook: warn", "fail": "Hook: fail", "none": "Hook not checked"},
}
STATE_LABELS = {"missing": "Missing", "behind": "Missing, posted elsewhere", posting.NOT_UPLOADED: "Not uploaded", posting.UPLOADED: "Uploaded",
                posting.SCHEDULED: "Scheduled", posting.POSTED: "Posted", posting.SKIPPED: "Not posting there"}
MANY = ("series", "stage", "format", "kind", "date", "video", "mine", "reason", "creature", "hook")
SORTS = {"planned": "Planned date", "part": "Series and part", "title": "Title", "changed": "Last changed"}
VIEWS = ("board", "list", "archive")


def valid_day(value: str) -> str:
    found = series.parse_day(value)
    return found.isoformat() if found else ""


SINGLE: dict[str, tuple[str, Callable[[str], str]]] = {      # name in the address -> field, and what makes a value valid
    "q": ("q", str.strip), "from": ("start", valid_day), "to": ("end", valid_day),
    "sort": ("sort", lambda v: v if v in SORTS else ""), "view": ("view", lambda v: v if v in VIEWS else "board")}


@dataclass(frozen=True)
class Filters:
    q: str = ""
    series: Values = ()
    stage: Values = ()
    format: Values = ()
    kind: Values = ()
    date: Values = ()
    start: str = ""                   # from in the address: Python keeps that word
    end: str = ""
    platforms: dict[str, Values] = field(default_factory=dict)      # by the name in the address
    video: Values = ()
    mine: Values = ()
    reason: Values = ()               # keys of review.KEYS
    creature: Values = ()
    hook: Values = ()
    sort: str = ""                    # "": by planned date, and the archive by the day it was posted
    view: str = "board"

    @classmethod
    def from_query(cls, query: str, platforms: Iterable[str] = tuple(SHORT_KEYS)) -> Filters:
        """platforms: their names in the address (address_keys). Names nobody knows are left out."""
        known = set(platforms)
        given: dict[str, dict[str, None]] = {}
        found: dict[str, Any] = {}
        for name, value in parse_qsl(query):
            if name in SINGLE:
                place, check = SINGLE[name]
                found[place] = check(value)
            elif name in MANY or name in known:
                if (name, value) == ("mine", "1"):            # what the old /review address leads to
                    value = "yes"
                given.setdefault(name, {})[value] = None      # a dict keeps the order and drops doubles
        found |= {k: tuple(v) for k, v in given.items() if k in MANY}
        return cls(platforms={k: tuple(v) for k, v in given.items() if k not in MANY}, **found)

    def to_query(self) -> str:
        pairs = [(name, getattr(self, place)) for name, (place, _) in SINGLE.items() if getattr(self, place) != getattr(Filters, place)]
        many = [*((name, getattr(self, name)) for name in MANY), *self.platforms.items()]
        return urlencode([*((name, value) for name, values in many for value in values), *pairs])

    def values(self, name: str) -> Values:
        if name in SINGLE:
            value = getattr(self, SINGLE[name][0])
            return (value,) if value else ()
        return getattr(self, name) if name in MANY else self.platforms.get(name, ())

    def toggle(self, name: str, value: str) -> Filters:
        """The same filters with one value more, or without it when it is on. A name with one value takes the new one."""
        if name in SINGLE:
            place, check = SINGLE[name]
            return replace(self, **{place: getattr(Filters, place) if getattr(self, place) == value else check(value)})
        now = self.values(name)
        values = tuple(v for v in now if v != value) if value in now else (*now, value)
        if name in MANY:
            return replace(self, **{name: values})
        rest = {k: v for k, v in self.platforms.items() if k != name}
        return replace(self, platforms=rest | ({name: values} if values else {}))

    def cleared(self) -> Filters:
        return Filters(sort=self.sort, view=self.view)

    @property
    def active(self) -> list[tuple[str, str]]:
        """(name, value) of every filter that is on."""
        return [(name, v) for name in ("q", *MANY, "from", "to", *self.platforms) for v in self.values(name)]


assert {f.name for f in fields(Filters)} == {*MANY, "platforms", *(place for place, _ in SINGLE.values())}


def on_day(row: Row, preset: str, today: date) -> bool:
    if preset == "overdue":
        return row.planned is not None and row.planned < today and not row.done
    if row.planned is None or preset == "none":
        return row.planned is None and preset == "none"
    monday = today - timedelta(days=today.weekday())
    spans = {"today": (today, today), "tomorrow": (today + timedelta(days=1),) * 2, "week": (monday, monday + timedelta(days=6)),
             "next7": (today, today + timedelta(days=6))}
    if preset == "month":
        return (row.planned.year, row.planned.month) == (today.year, today.month)
    return preset in spans and spans[preset][0] <= row.planned <= spans[preset][1]


def in_state(row: Row, key: str, wanted: str) -> bool:
    platform = SHORT_KEYS.get(key, key)
    at = row.states.get(platform)
    if at is None:
        return False
    missing = not at.public and at.name not in (posting.SKIPPED, posting.NOT_MEANT)
    if wanted == "missing":
        return missing
    if wanted == "behind":
        return missing and any(s.public for p, s in row.states.items() if p != platform)
    return at.public if wanted == posting.POSTED else at.name == wanted


def has_video(row: Row, wanted: str) -> bool:
    return row.video == "approved" and row.has_post and not row.done if wanted == "ready" else row.video == wanted


def in_view(row: Row, f: Filters) -> bool:
    """Archived shorts have a view of their own; elsewhere they show only when that stage is asked for."""
    return row.stage == "archived" if f.view == "archive" else row.stage != "archived" or "archived" in f.stage


def matches(row: Row, f: Filters, today: date) -> bool:
    def one(wanted: Values, test: Callable[[str], bool]) -> bool:
        return not wanted or any(map(test, wanted))

    return (in_view(row, f)
            and all(word in row.words for word in f.q.lower().split())
            and one(f.series, lambda v: row.series == v)
            and one(f.stage, lambda v: row.stage == v)
            and one(f.format, lambda v: v in row.formats or v == "none" and not row.formats)
            and one(f.kind, lambda v: row.kind == v)
            and one(f.date, lambda v: on_day(row, v, today))
            and (not f.start or row.planned is not None and row.planned.isoformat() >= f.start)
            and (not f.end or row.planned is not None and row.planned.isoformat() <= f.end)
            and all(one(wanted, lambda v, key=key: in_state(row, key, v)) for key, wanted in f.platforms.items())
            and one(f.video, lambda v: has_video(row, v))
            and one(f.mine, lambda v: v == "yes" and row.mine)
            and one(f.reason, lambda v: any(r.key == v for r in row.reasons))
            and one(f.creature, lambda v: v in row.creatures)
            and one(f.hook, lambda v: (row.hook_level or "none") == v))


def apply(every: list[Row], f: Filters, today: date) -> list[Row]:
    """The rows that match, in the order asked for."""
    found = sorted((r for r in every if matches(r, f, today)), key=lambda r: (r.series, r.part is None, r.part or 0, r.short.slug))
    if f.sort == "title":
        return sorted(found, key=lambda r: r.title.lower())
    if f.sort == "changed":
        return sorted(found, key=lambda r: -r.changed)
    if f.sort == "part":
        return found
    if f.view == "archive" and not f.sort:
        return sorted(found, key=lambda r: r.out_on, reverse=True)
    return sorted(found, key=lambda r: (r.planned is None, r.planned or date.max, r.time))


# ---------- what the page shows

@dataclass(frozen=True)
class Choice:
    name: str                         # in the address
    value: str
    label: str
    on: bool
    href: str                         # the address with this one switched
    count: int = 0                    # quick chips: what a click would show, or what shows now when it is on


def address(f: Filters) -> str:
    query = f.to_query()
    return f"/?{query}" if query else "/"


def address_keys(project: Project) -> dict[str, str]:
    """The platforms' names in the address, with what the page calls them."""
    short, known = {p: key for key, p in SHORT_KEYS.items()}, posting.names(project)
    return {short.get(p, p): known[p] for p in posting.in_order(project)}


def label(name: str, value: str, platforms: dict[str, str]) -> str:
    if name in platforms:
        return f"{platforms[name]}: {STATE_LABELS.get(value, value).lower()}"
    if name == "q":
        return f"“{value}”"
    if name in ("from", "to"):
        return f"{name.capitalize()} {posting.said(value)}"
    if name == "format" and value == "none":
        return "No format yet"
    return LABELS.get(name, {}).get(value) or value.replace("-", " ").capitalize()


def quick(every: list[Row], f: Filters, today: date, platforms: dict[str, str]) -> list[Choice]:
    """The chips above the board: those that are on, and those that would still find something. The two dates take each other's place.
    The reasons show once Waiting on me or one of them is on."""
    wanted = [("date", "week"), ("date", "overdue"), ("mine", "yes"), *(("reason", k) for k in review.KEYS if f.mine or f.reason), *((k, "missing") for k in ("fb", "tt") if k in platforms),
              ("video", "script"), ("kind", "dance"), ("format", "none"), *((k, "missing") for k in platforms if k not in SHORT_KEYS)]
    out = []
    for name, value in wanted:
        on = value in f.values(name)
        other = replace(f, date=(value,)) if name == "date" and not on else f.toggle(name, value)
        text = f"Missing on {platforms[name]}" if name in platforms else label(name, value, platforms)
        if (count := len(apply(every, f if on else other, today))) or on:
            out.append(Choice(name, value, text, on, address(other), count))
    return out


def active(f: Filters, platforms: dict[str, str]) -> list[Choice]:
    return [Choice(name, value, label(name, value, platforms), True, address(f.toggle(name, value))) for name, value in f.active]


def groups(project: Project, every: list[Row], f: Filters, platforms: dict[str, str]) -> list[tuple[str, list[Choice]]]:
    """The checkbox groups of the drawer. A value that is on always has a box, even when no short has it any more."""
    listed = [("Series", "series", sorted({r.series for r in every})),
              *([("Stage", "stage", STAGES)] if f.view != "archive" else []),
              ("Format", "format", [*series.formats(project), "none"]),
              ("Kind", "kind", list(LABELS["kind"])), ("Planned", "date", list(LABELS["date"])),
              ("Video", "video", list(LABELS["video"])), ("Next step", "mine", ["yes"]), ("Waiting for", "reason", list(LABELS["reason"])),
              *((name, key, list(STATE_LABELS)) for key, name in platforms.items()),
              ("Hook", "hook", list(LABELS["hook"])), ("Creature", "creature", sorted({c for r in every for c in r.creatures}))]
    out = []
    for title, name, values in listed:
        now = f.values(name)
        boxes = [Choice(name, v, STATE_LABELS.get(v, v) if name in platforms else label(name, v, platforms), v in now, "")
                 for v in dict.fromkeys((*values, *now))]
        if boxes:
            out.append((title, boxes))
    return out


def views(platforms: dict[str, str]) -> list[tuple[str, str]]:
    """The built-in views: name and address."""
    found = [("Waiting on me", "mine=yes"), ("Posting this week", "date=week&view=list"), ("Overdue", "date=overdue"),
             ("Ready to post", "video=ready"), ("Catch up on Facebook", "fb=behind"), ("Scripts to animate", "video=script")]
    return [(name, f"/?{query}") for name, query in found if "fb" in platforms or not query.startswith("fb=")]


def columns(found: list[Row], f: Filters) -> dict[str, list[Row]]:
    """The board's columns. The archive is one only when that stage is asked for."""
    return {s: [r for r in found if r.stage == s] for s in STAGES if (s in f.stage if f.stage else s != "archived")}


def waiting(project: Project) -> int:
    """How many shorts wait on the owner, for the header."""
    return sum(r.mine for r in rows(project))


def by_month(found: list[Row]) -> dict[str, list[Row]]:
    """'December 2026' -> its rows, in the order they come."""
    out: dict[str, list[Row]] = {}
    for r in found:
        out.setdefault(f"{date.fromisoformat(r.out_on):%B %Y}" if r.out_on else "Date not known", []).append(r)
    return out
