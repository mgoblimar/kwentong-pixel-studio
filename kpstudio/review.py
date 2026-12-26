"""What is waiting on the owner: scripts to approve, hook warnings, art batches to start, drafts to
pick from, previews to watch and open checklist items. Worked out from the files each time; nothing
is stored. Posted shorts are left out, since nothing about them can still change; only To post lists them, while a platform is open.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from kpstudio import art, dance_check, gallery, hook, posting, shorts, vault, workflow
from kpstudio.make import rel

OPEN_ITEM = re.compile(r"^\s*[-*] \[ \]\s+(.+?)\s*$")


@dataclass(frozen=True)
class Waiting:
    """One short with what its sections of the page show."""
    short: shorts.Short
    details: shorts.Details
    note: str                    # path inside the project
    note_url: str                # opens the note in Obsidian
    shot_list: list[list[str]]   # rows of the note's '## Shot list' table, header first
    hook_level: str
    hook_lines: list[str]
    open_items: list[str]
    runs: list[gallery.Run]      # runs with no kept image and some not looked at yet
    outdated: bool               # the scene was edited after the video was made


@dataclass(frozen=True)
class Batch:
    file: str
    rows: list[dict]             # label, count, prompt
    images: int


@dataclass(frozen=True)
class ToPost:
    short: shorts.Short
    planned: str
    states: dict[str, str]       # YT, FB, TT in a few words


@dataclass(frozen=True)
class Review:
    to_post: list[ToPost] = field(default_factory=list)
    scripts: list[Waiting] = field(default_factory=list)
    hooks: list[Waiting] = field(default_factory=list)
    batches: list[Batch] = field(default_factory=list)
    art: list[Waiting] = field(default_factory=list)
    previews: list[Waiting] = field(default_factory=list)
    checklists: list[Waiting] = field(default_factory=list)
    dances: list[dance_check.Item] = field(default_factory=list)
    takers: list[shorts.Short] = field(default_factory=list)    # shorts a dance video can be added to
    danced: list[dance_check.Item] = field(default_factory=list)    # approved ones, to reopen


def table(lines: list[str]) -> list[list[str]]:
    rows = [[c.strip() for c in l.strip().strip("|").split("|")] for l in lines if l.strip().startswith("|")]
    return [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r)]


def hook_reasons(details: shorts.Details) -> list[str]:
    """The saved warn and fail lines; workflow.hook_level has checked that they are about the current hook."""
    try:
        lines = json.loads((details.short.folder / hook.HOOK_FILE).read_text(encoding="utf-8"))["lines"]
        return [l.strip() for l in lines if not re.match(r"\s*\d+\. pass\b", l)]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def undecided(run: gallery.Run) -> bool:
    marks = [i.mark for i in run.items]
    return "keep" not in marks and "" in marks


def batches(project, active: set[str]) -> list[Batch]:
    """Batch files for unposted shorts that have no run at all yet. A file that cannot be read is left
    to `art-batch --dry-run`, which says what is wrong with it."""
    ran = {re.sub(r"^\d{8}-\d{6}-", "", name) for name in art.run_sizes(project)}
    default, found = art.settings(project)["count"], []
    for path in sorted(project.path("shorts").rglob("art-*.toml")):
        try:
            rows = [{"short": r.get("short", ""), "label": art.slug(f"{r.get('short', '')} {r.get('name', '')}"),
                     "count": int(r.get("count", default)), "prompt": " ".join(r.get("prompt", "").split())}
                    for r in tomllib.loads(path.read_text(encoding="utf-8")).get("art", [])]
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if any(r["short"] in active for r in rows) and not any(r["label"] in ran for r in rows):
            found.append(Batch(rel(project, path), rows, sum(r["count"] for r in rows)))
    return found


def to_post(project, every: list[shorts.Short]) -> list[ToPost]:
    """Shorts with an open platform whose day has come, or without a day but finished. The oldest day first, then those without one."""
    found = []
    for s in every:
        d = shorts.details_of(project, s, strict=False)
        if posting.due(project, d.meta, workflow.approved(d) and "post" in d.files):
            planned = " ".join(x for x in (d.meta.get("planned_date"), d.meta.get("planned_time")) if x)
            found.append(ToPost(s, planned, posting.brief(project, d.meta)))
    return sorted(found, key=lambda t: (not t.planned, t.planned))


def waiting(project) -> Review:
    every = shorts.all_shorts(project)
    linked: dict[str, list[gallery.Run]] = {}
    for run in gallery.runs(project, [s.slug for s in every]):
        linked.setdefault(run.short, []).append(run)
    active = [s for s in every if s.status != "posted"]
    out = Review(to_post=to_post(project, every), batches=batches(project, {s.slug for s in active}))
    for s in active:
        d = shorts.details_of(project, s, strict=False)
        flow = workflow.flow(project, d)
        if dance_check.takes_video(s):
            out.takers.append(s)
        for item in dance_check.items(project, s):
            (out.danced if item.approved else out.dances).append(item)
        video = d.files.get("mp4")
        level = workflow.hook_level(d)
        text = vault.read(s.note)
        w = Waiting(short=s, details=d, note=rel(project, s.note),
                    note_url="obsidian://open?path=" + quote(str(Path(s.note).resolve()), safe=""),
                    shot_list=table(shorts.section(text, "Shot list")), hook_level=level, hook_lines=hook_reasons(d),
                    open_items=[m.group(1) for l in shorts.section(text, "Checklist") if (m := OPEN_ITEM.match(l))],
                    runs=[r for r in linked.get(s.slug, []) if undecided(r)],
                    outdated=bool(video) and any(workflow.newer(p, video) for p in workflow.sources(s.folder)))
        if flow.action == "status:scripted":
            out.scripts.append(w)
        if level in ("warn", "fail"):
            out.hooks.append(w)
        if w.runs and not video:      # a video means the art was chosen
            out.art.append(w)
        if video and not workflow.approved(d):
            out.previews.append(w)
        if w.open_items and (s.status != "idea" or flow.action == "status:scripted"):   # not ideas nobody started
            out.checklists.append(w)
    return out
