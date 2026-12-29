"""Series: a vault note with `kind: series` and the shorts whose `series` matches it.

A part's position is its note's `part:` field, else `number:`, else the number in the
note's file name. Episode fields (creature, teaser, planned_date, pinned_*, lore_check)
and format are written only through set_fields, line by line, like set_status.
The finale's teaser is the season 2 one: the series note's `finale_creature` with its
`finale_line`. A note with `kind: trailer` is the series trailer, not a part; its date is the
series note's `trailer:` field.
Settings: [vault] series (glob for series notes, default "*/*.md"), [series] label_y,
label_band (output pixels from the top of the frame the part label must sit in),
trailer_lead_days (fewest days between the trailer and Part 1, default 2). [board] formats, the values format: may hold.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from kpstudio import gitops, posting, vault, workflow
from kpstudio.config import Project, ProjectError
from kpstudio.make import Report, rel
from kpstudio.schema import SceneError, load_scene
from kpstudio.shorts import Short, all_shorts, details_of, resolve, slugify

DEFAULT_LABEL = "Part {n}/{parts}"
LABEL_Y = 27                 # native px: with the 1 px outline, 208-280 px of the 1920 px frame
LABEL_BAND = (200, 300)
TEASER = re.compile(r"^(?:auto|none|(?:[\w-]+/)?[\w-]+)$")
TRAILER_LEAD_DAYS = 2
FORMATS = ("comedy", "legend", "inspirational", "motivational", "lesson")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass(frozen=True)
class Series:
    note: Path
    key: str              # slug, as in shorts/<series>/
    title: str
    parts: int
    label: str
    follow_line: str
    finale_line: str
    trailer: str
    playlist_youtube: str
    finale_creature: str = ""

    def label_for(self, part: int) -> str:
        return self.label.replace("{n}", str(part)).replace("{parts}", str(self.parts))


@dataclass(frozen=True)
class Episode:
    short: Short
    part: int | None
    meta: dict
    creature: list[str]


@dataclass(frozen=True)
class Trailer:
    day: date | None          # the series note's trailer: date
    raw: str
    part1: date | None        # Part 1's planned_date
    short: Short | None       # the note with kind: trailer, once written

    @property
    def lead_days(self) -> int | None:
        return (self.part1 - self.day).days if self.day and self.part1 else None


@dataclass
class Overview:
    series: Series
    episodes: list[Episode]          # sorted by part; parts that are not numbers come last
    warnings: list[str] = field(default_factory=list)
    trailer: Trailer | None = None


def weekday(day: date) -> str:
    return f"{DAYS[day.weekday()]} {day.isoformat()}"


def parse_day(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def label_settings(project: Project) -> tuple[int, tuple[int, int]]:
    cfg = project.settings.get("series", {})
    band = cfg.get("label_band", LABEL_BAND)
    return int(cfg.get("label_y", LABEL_Y)), (int(band[0]), int(band[1]))


def series_notes(project: Project) -> list[Series]:
    pattern = project.settings.get("vault", {}).get("series", "*/*.md")
    found = []
    for note in sorted(project.path("vault").glob(pattern)):
        meta = vault.fields(vault.read(note))
        if meta.get("kind") != "series":
            continue
        key = slugify(meta.get("series") or note.parent.name.removesuffix(" Series"))
        try:
            parts = int(meta.get("parts") or 0)
        except ValueError:
            parts = 0
        found.append(Series(note=note, key=key, title=meta.get("title") or key.capitalize(), parts=parts,
                            label=meta.get("label") or DEFAULT_LABEL, follow_line=meta.get("follow_line", ""),
                            finale_line=meta.get("finale_line", ""), trailer=meta.get("trailer", ""),
                            playlist_youtube=meta.get("playlist_youtube", ""),
                            finale_creature=meta.get("finale_creature", "")))
    return found


def find_series(project: Project, name: str) -> Series:
    key = slugify(name)
    found = [s for s in series_notes(project) if key in (s.key, slugify(s.title))]
    if len(found) == 1:
        return found[0]
    if not found:
        known = ", ".join(s.key for s in series_notes(project)) or "none"
        raise ProjectError(f"no series note for '{name}' (a vault note with 'kind: series'); known: {known}")
    raise ProjectError(f"'{name}' matches {len(found)} series notes: {', '.join(rel(project, s.note) for s in found)}")


def position(meta: dict, short: Short) -> int | None:
    for value in (meta.get("part"), meta.get("number"), short.number):
        if value and str(value).isdigit():
            return int(value)
    return None


def series_shorts(project: Project, series: Series) -> list[tuple[Short, str, dict]]:
    """The series' notes (not the series note itself) with their text and frontmatter."""
    out = []
    for s in all_shorts(project):
        if s.series != series.key or s.note == series.note:
            continue
        text = vault.read(s.note)
        out.append((s, text, vault.fields(text)))
    return out


def trailer_short(project: Project, series: Series) -> Short | None:
    return next((s for s, _, meta in series_shorts(project, series) if meta.get("kind") == "trailer"), None)


def episodes(project: Project, series: Series) -> list[Episode]:
    out = []
    for s, text, meta in series_shorts(project, series):
        if meta.get("kind") in ("trailer", "series"):
            continue
        out.append(Episode(short=s, part=position(meta, s), meta=meta, creature=vault.list_field(text, "creature")))
    return sorted(out, key=lambda e: (e.part is None, e.part or 0, e.short.slug))


def episode_for(project: Project, series_key: str, slug: str) -> tuple[Series, Episode] | None:
    """The series note and episode of one short, or None when its series has no note."""
    for s in series_notes(project):
        if s.key == slugify(series_key):
            for e in episodes(project, s):
                if e.short.slug == slug:
                    return s, e
    return None


def overview(project: Project, name: str) -> Overview:
    s = find_series(project, name)
    eps = episodes(project, s)
    return Overview(series=s, episodes=eps, warnings=warnings(project, s, eps), trailer=trailer_of(project, s, eps))


def trailer_of(project: Project, s: Series, eps: list[Episode]) -> Trailer | None:
    """The trailer's date and short, or None when the series note has no trailer: and no trailer note exists."""
    short = trailer_short(project, s)
    if not s.trailer and not short:
        return None
    first = next((e for e in eps if e.part == 1), None)
    return Trailer(day=parse_day(s.trailer), raw=s.trailer, part1=parse_day(first.meta.get("planned_date", "")) if first else None,
                   short=short)


def trailer_warnings(project: Project, s: Series, eps: list[Episode]) -> list[str]:
    t = trailer_of(project, s, eps)
    if not t:
        return []
    if not t.raw:
        return ["the trailer has no date; set trailer: YYYY-MM-DD in the series note"]
    if not t.day:
        return [f"trailer date '{t.raw}' is not YYYY-MM-DD"]
    lead = int(project.settings.get("series", {}).get("trailer_lead_days", TRAILER_LEAD_DAYS))
    if t.part1 and t.lead_days is not None and t.lead_days < lead:
        when = f"{t.lead_days} day(s) before" if t.lead_days >= 0 else f"{-t.lead_days} day(s) after"
        return [f"trailer {weekday(t.day)} is {when} Part 1 ({weekday(t.part1)}); post it at least {lead} days before"]
    return []


def shot_ids(short: Short) -> set[str] | None:
    try:
        return {shot.id for shot in load_scene(short.scene).shots} if short.scene.is_file() else None
    except SceneError:
        return None


def warnings(project: Project, s: Series, eps: list[Episode]) -> list[str]:
    out = []
    if s.parts < 1:
        out.append(f"series note has no 'parts:' count ({rel(project, s.note)})")
    by_part: dict[int, list[Episode]] = {}
    for e in eps:
        if e.part is None:
            out.append(f"{e.short.slug}: no part or number")
        else:
            by_part.setdefault(e.part, []).append(e)
    for n, same in sorted(by_part.items()):
        if len(same) > 1:
            out.append(f"part {n}: {len(same)} notes ({', '.join(e.short.slug for e in same)})")
        if s.parts and not 1 <= n <= s.parts:
            out.append(f"part {n}: outside 1-{s.parts}")
    missing = [str(n) for n in range(1, s.parts + 1) if n not in by_part]
    if missing:
        out.append(f"no note for part(s) {', '.join(missing)}")

    last: tuple[int, date] | None = None
    for n, same in sorted(by_part.items()):
        e = same[0]
        raw = e.meta.get("planned_date", "")
        if not raw:
            if e.short.status != "posted":
                out.append(f"part {n}: no planned_date")
            continue
        try:
            day = date.fromisoformat(raw)
        except ValueError:
            out.append(f"part {n}: planned_date '{raw}' is not YYYY-MM-DD")
            continue
        if last and day < last[1]:
            out.append(f"part {n}: planned {day}, before part {last[0]} ({last[1]})")
        last = (n, day) if not last or day >= last[1] else last

    for n, same in sorted(by_part.items()):
        out += teaser_warnings(s, n, same[0], by_part.get(n + 1, [None])[0])
    return out + trailer_warnings(project, s, eps)


def teaser_warnings(s: Series, n: int, e: Episode, nxt: Episode | None) -> list[str]:
    teaser = e.meta.get("teaser", "")
    if teaser in ("", "none"):
        return []
    if s.parts and n >= s.parts:          # the finale's teaser is the season 2 one
        if teaser != "auto":
            return [f"part {n}: the finale's teaser is auto (season 2: finale_creature) or none, not {teaser}"]
        return [] if s.finale_creature else [f"part {n}: teaser auto, but the series note has no finale_creature"]
    if teaser == "auto":
        return [] if nxt else [f"part {n}: teaser auto, but part {n + 1} has no note"]
    if not nxt:
        return [f"part {n}: teaser {teaser}, but part {n + 1} has no note"]
    slug, _, shot = teaser.rpartition("/")
    if slug and slug != nxt.short.slug:
        return [f"part {n}: teaser points at {slug}; part {n + 1} is {nxt.short.slug}"]
    ids = shot_ids(nxt.short)
    if ids is not None and shot not in ids:
        return [f"part {n}: teaser shot {shot} is not in part {n + 1} ({nxt.short.slug}: {', '.join(sorted(ids))})"]
    return []


def dash(value: str) -> str:
    return value or "-"


def row(project: Project, e: Episode) -> dict:
    """One part as the CLI, MCP and web table show it."""
    d = details_of(project, e.short, strict=False)
    m = e.meta
    states = posting.brief(project, m)
    pinned = "+".join(k for k, p in (("yt", "youtube"), ("tt", "tiktok")) if m.get(f"pinned_{p}"))
    return {"part": e.part, "slug": e.short.slug, "series": e.short.series, "title": e.short.title,
            "creature": ", ".join(e.creature), "status": e.short.status, "hook": workflow.hook_level(d),
            "lore": m.get("lore_check", ""), "teaser": m.get("teaser", ""), "planned": m.get("planned_date", ""),
            "states": states, "posted": ", ".join(f"{k} {v}" for k, v in states.items()), "pinned": pinned}


def trailer_text(t: Trailer, s: Series) -> str:
    """'Sat 2027-01-02, 3 days before Part 1 (Tue 2027-01-05); short 00-trailer (scripted)'."""
    when = weekday(t.day) if t.day else (t.raw or "no date")
    if t.part1 and t.lead_days is not None:
        when += f", {t.lead_days} day(s) before Part 1 ({weekday(t.part1)})"
    short = f"short {t.short.slug} ({t.short.status})" if t.short else f"no trailer short yet (kpstudio trailer {s.key})"
    return f"{when}; {short}"


def get_series(project: Project, name: str) -> Report:
    o = overview(project, name)
    s = o.series
    report = Report(lines=[f"{s.key}: {s.title}, {s.parts or '?'} parts, label '{s.label}', note {rel(project, s.note)}"])
    if o.trailer:
        report.add("trailer: " + trailer_text(o.trailer, s))
    if o.warnings:
        report.add(f"{len(o.warnings)} warning(s):")
        report.lines += [f"  WARNING {w}" for w in o.warnings]
    for e in o.episodes:
        r = row(project, e)
        report.add(f"{dash(str(r['part'] or '')):>3} {r['slug']:<28} {r['status']:<9} creature {dash(r['creature'])}; "
                   f"hook {dash(r['hook'])}; lore {dash(r['lore'])}; teaser {dash(r['teaser'])}; "
                   f"planned {dash(r['planned'])}; posted {dash(r['posted'])}; pinned {dash(r['pinned'])}")
    if not o.episodes:
        report.add(f"no shorts with series: {s.key} yet")
    return report


def list_series(project: Project) -> Report:
    report = Report()
    for s in series_notes(project):
        eps = episodes(project, s)
        done = sum(e.short.status == "posted" for e in eps)
        report.add(f"{s.key:<16} {s.title:<24} {len(eps)}/{s.parts or '?'} parts, {done} posted, "
                   f"{len(warnings(project, s, eps))} warning(s)")
    report.add(f"{len(report.lines)} series" if report.lines else "no series notes (a vault note with 'kind: series')")
    return report


def formats(project: Project) -> list[str]:
    return [str(f) for f in project.settings.get("board", {}).get("formats", FORMATS)]


def clean(project: Project, key: str, value: str) -> str:
    """The frontmatter text for an episode field, or VaultError."""
    value = value.strip()
    if key == "format":
        given, known = list(dict.fromkeys(vault.items(value))), formats(project)
        if bad := [v for v in given if v not in known]:
            raise vault.VaultError(f"format has no '{', '.join(bad)}'; choose from {', '.join(known)}")
        return f"[{', '.join(vault.scalar(v) for v in given)}]" if given else ""
    if key == "creature":
        items = [v.strip().strip("'\"") for v in value.strip("[]").split(",")]
        return "[" + ", ".join(vault.scalar(v) for v in items if v) + "]"
    if key == "teaser":
        if not TEASER.match(value):
            raise vault.VaultError("teaser is auto, none, a shot id of the next part, or <NN-slug>/<shot>")
        return value
    if key in ("planned_date", "facebook_date", "tiktok_date") and value:
        try:
            date.fromisoformat(value)
        except ValueError:
            raise vault.VaultError(f"{key} '{value}' is not YYYY-MM-DD") from None
    if key in ("planned_time", "facebook_time", "tiktok_time") and value and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise vault.VaultError(f"{key} '{value}' must look like 18:00")
    return vault.scalar(value)


def set_fields(project: Project, ref: str, values: dict[str, str], commit: bool = True) -> Report:
    """Write episode fields in the short's note (only vault.EPISODE_FIELDS), then commit the note."""
    if not values:
        return Report().fail(f"nothing to set; fields: {', '.join(vault.EPISODE_FIELDS)}")
    bad = [k for k in values if k not in vault.EPISODE_FIELDS]
    if bad:
        return Report().fail(f"not an episode field: {', '.join(bad)} (allowed: {', '.join(vault.EPISODE_FIELDS)})")
    short = resolve(project, ref)
    try:
        changed = vault.set_fields(short.note, {k: clean(project, k, v) for k, v in values.items()})
    except vault.VaultError as exc:
        return Report().fail(f"vault: {exc}")
    report = Report(lines=[f"{rel(project, short.note)}: " + (f"set {', '.join(changed)}" if changed else "unchanged")])
    if changed and commit and project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [short.note], f"docs: {short.slug} {', '.join(changed)}"))
    return report
