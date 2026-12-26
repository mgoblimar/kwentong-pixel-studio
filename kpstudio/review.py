"""What is waiting on the owner, per short: a preview to watch, a script to approve, a hook warning, drafts to pick from,
a dance to check, a day to post on and open checklist items; and the art batches nobody ran. Worked out from the files each time;
nothing is stored. A posted short can only wait for posting, since nothing else about it can still change.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

from kpstudio import art, dance_check, gallery, hook, posting, shorts, vault, workflow
from kpstudio.config import Project
from kpstudio.make import rel

OPEN_ITEM = re.compile(r"^\s*[-*] \[ \]\s+(.+?)\s*$")
# what the filters call each reason; a badge may be shorter
KEYS = {"watch": "Watch", "script": "Approve script", "hook": "Hook warning", "art": "Pick art", "dance": "Dance to check", "post": "Post", "checklist": "Checklist"}


@dataclass(frozen=True)
class Reason:
    key: str                     # one of KEYS
    label: str                   # on the badge
    tab: str                     # where that step is done: a tab of the short's page, or "art" for the Art tab


@dataclass(frozen=True)
class Waiting:
    """One short's reasons, with what its page shows about them."""
    reasons: list[Reason]
    shot_list: list[list[str]]   # rows of the note's '## Shot list' table, header first
    hook_level: str
    hook_lines: list[str]
    open_items: list[str]
    outdated: bool               # the scene was edited after the video was made

    @property
    def keys(self) -> set[str]:
        return {r.key for r in self.reasons}


@dataclass(frozen=True)
class Batch:
    file: str
    rows: list[dict]             # label, count, prompt
    images: int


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


def undecided(run: Path) -> bool:
    """No image is kept and some are not looked at yet. No image is opened."""
    marks = gallery.read_marks(run)
    given = [marks.get(p.name.removesuffix("_raw.png"), "") for p in run.glob("*_raw.png")]
    return "keep" not in given and "" in given


def linked_runs(project: Project, slugs: list[str]) -> dict[str, list[Path]]:
    """Slug -> its art run folders. slugs has to hold every short, as a run goes to the longest name that fits."""
    root, out = art.out_dir(project), {}
    for name in sorted(art.run_sizes(project)):
        out.setdefault(art.run_short(name, slugs), []).append(root / name)
    return out


def batches(project: Project, active: set[str]) -> list[Batch]:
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


def look(project: Project, d: shorts.Details, runs: list[Path] | None = None) -> Waiting:
    """runs: the short's art run folders when the caller has them (linked_runs)."""
    s, video, level = d.short, d.files.get("mp4"), workflow.hook_level(d)
    if runs is None:
        runs = linked_runs(project, [x.slug for x in shorts.all_shorts(project)]).get(s.slug, [])
    text = vault.read(s.note)
    open_items = [m.group(1) for l in shorts.section(text, "Checklist") if (m := OPEN_ITEM.match(l))]
    to_approve = workflow.flow(project, d).action == "status:scripted"
    found: list[Reason] = []
    if s.status != "posted":
        if video and not workflow.approved(d):
            found.append(Reason("watch", KEYS["watch"], "steps"))
        if to_approve:
            found.append(Reason("script", KEYS["script"], "steps"))
        if level in ("warn", "fail"):
            found.append(Reason("hook", f"Hook: {level}", "steps"))
        if not video and any(undecided(run) for run in runs):      # a video means the art was chosen
            found.append(Reason("art", KEYS["art"], "art"))
        if any(not i.approved for i in dance_check.items(project, s)):
            found.append(Reason("dance", "Dance", "dance"))
    if posting.due(project, d.meta):
        found.append(Reason("post", KEYS["post"], "upload"))
    if s.status != "posted" and open_items and (s.status != "idea" or to_approve):      # not ideas nobody started
        found.append(Reason("checklist", f"{KEYS['checklist']} {len(open_items)}", "note"))
    return Waiting(reasons=found, shot_list=table(shorts.section(text, "Shot list")), hook_level=level, hook_lines=hook_reasons(d), open_items=open_items,
                   outdated=bool(video) and any(workflow.newer(p, video) for p in workflow.sources(s.folder)))


def reasons(project: Project, short: shorts.Short) -> list[Reason]:
    """Why a short waits on the owner; empty when it does not."""
    return look(project, shorts.details_of(project, short, strict=False)).reasons


def link(short: shorts.Short, reason: Reason) -> str:
    """The page where that step is done."""
    return "/art?" + urlencode({"short": short.slug, "review": "none"}) if reason.tab == "art" else f"/short/{short.ref}#{reason.tab}"
