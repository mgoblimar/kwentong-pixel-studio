"""Where a short stands: idea, script, art, animate, review, ready to post, posted.

Worked out from the files each time; nothing is stored. The web page shows the steps
and offers the first unfinished one as the next thing to do.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from kpstudio import dance, golden, hook, posting
from kpstudio.config import Project
from kpstudio.golden import GOLDEN_FILE
from kpstudio.shorts import Details


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    done: bool
    detail: str


@dataclass(frozen=True)
class Flow:
    steps: list[Step]
    now: str        # key of the step to work on; empty once posted
    todo: str       # what to do next, a short phrase
    action: str     # the action behind the main button: a web action name, "art", or "" for work done elsewhere


def hook_level(details: Details) -> str:
    """The saved verdict, only while it is about the hook line the note has now."""
    try:
        saved = json.loads((details.short.folder / hook.HOOK_FILE).read_text(encoding="utf-8"))
        return saved["level"] if saved["hook"] == details.brief["hook"] else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def empty_shots(scene) -> list[str]:
    return [s.id for s in scene.shots if not s.actors and not s.background]


def newer(path: Path, than: Path) -> bool:
    return path.is_file() and path.stat().st_mtime > than.stat().st_mtime


def sources(folder: Path) -> list[Path]:
    """The files a render is made from; an older video or contact sheet is out of date."""
    return [folder / "scene.json", folder / "effects.py", *dance.files(folder)]


def outdated(folder: Path, video: Path) -> bool:
    """A source changed after this video was made. An approved video is compared by content, because git pull dates every
    file it writes to now; any other video by file times."""
    made_from = golden.approved_sources(folder)
    if made_from and golden.approved_video(folder) == golden.video_hash(video):
        return made_from != golden.sources_hash(sources(folder))
    return any(newer(p, video) for p in sources(folder))


def open_text(left: dict[str, posting.State], names: dict[str, str]) -> str:
    """'Open: TikTok, Facebook. YouTube is scheduled for Sun 27 Dec 2026, 09:00.'"""
    waiting = [names[p] for p, s in left.items() if s.name != posting.SCHEDULED]
    timed = [f"{names[p]}: {s.text[0].lower()}{s.text[1:]}" for p, s in left.items() if s.name == posting.SCHEDULED]
    return ". ".join([*([f"Open: {', '.join(waiting)}"] if waiting else []), *timed]) or "Every platform is skipped"


def approved(details: Details) -> bool:
    """golden.json was saved from this video, or the last make matched it."""
    saved, video = details.short.folder / GOLDEN_FILE, details.files.get("mp4")
    if not video or not saved.is_file():
        return False
    if details.last_render.endswith("golden match"):
        return True
    known = golden.approved_video(details.short.folder)
    return not newer(video, saved) if known is None else known == golden.video_hash(video)    # None: an older golden.json, so go by file times


def flow(project: Project, details: Details, drafts: int = 0) -> Flow:
    short, scene, files = details.short, details.scene, details.files
    left, posted, level = posting.still_open(project, details.meta), posting.done(project, details.meta), hook_level(details)
    out = short.status == "posted" or posting.started(project, details.meta)      # published somewhere, so only posting is left
    video = files.get("mp4")
    changed = video is not None and not out and outdated(short.folder, video)
    empty = empty_shots(scene) if scene else []
    drawn = bool(scene) and not empty
    ok = approved(details)

    hook_text = f"hook check: {level}" if level else "hook not checked"
    script = f"{len(scene.shots)} shots, {scene.length_s:g} s, {hook_text}" if scene else hook_text.capitalize()
    if details.scene_error:
        script = "scene.json has an error"
    draft_text = f"{drafts} draft{'' if drafts == 1 else 's'}" if drafts else "No drafts linked"
    art = draft_text + (f"; nothing in {', '.join(empty)} yet" if empty else "")
    if changed:
        animate = "The scene changed after this video"
    elif video:
        animate = "Video made" if short.status in ("animated", "posted") else "Video made, status not set yet"
    else:
        animate = "Frames made, no video yet" if "contact" in files else "Not rendered yet"
    review = "Approved" if ok else ("Not approved yet" if video else "Needs a video first")
    steps = [Step("idea", "Idea", bool(details.brief["hook"]), "Hook line written" if details.brief["hook"] else "No hook line in the note"),
             Step("script", "Script", bool(scene), script),
             Step("art", "Art", drawn, art),
             Step("animate", "Animate", bool(video) and not changed and short.status in ("animated", "posted"), animate),
             Step("review", "Review", ok, review),
             Step("ready", "Ready to post", ok and "post" in files, "Post text written" if "post" in files else "No post text yet"),
             Step("posted", "Posted", posted, "Posted" if posted else open_text(left, posting.names(project)))]
    if posted:
        return Flow(steps, "", "Posted", "")
    now = "posted" if out else next(s.key for s in steps if not s.done)
    if now == "idea":
        todo, action = "Write the hook line in the note", ""
    elif now == "script":
        if details.scene_error:
            todo, action = "Fix scene.json", "validate"
        elif not level:
            todo, action = "Check the hook", "hook"
        elif level == "fail":
            todo, action = "Improve the hook line in the note", "hook"
        elif short.status == "idea":
            todo, action = "Set to scripted", "status:scripted"
        else:
            todo, action = "Create the scene", "new"
    elif now == "art":
        todo, action = "Choose the art and fill the scene", "art"
    elif now == "animate":
        if video and not changed:
            todo, action = "Set to animated", "status:animated"
        elif "contact" not in files or any(newer(p, files["contact"]) for p in sources(short.folder)):
            todo, action = "Render the frames", "frames"
        else:
            todo, action = "Make the video", "make"
    elif now == "review":
        todo, action = "Watch and approve", "golden"
    elif now == "ready":
        todo, action = "Write the post text", "post"
    else:
        first = next((p for p, s in left.items() if s.name != posting.SCHEDULED), "")
        todo = "Ready to post" if first and not out else f"Post on {posting.names(project)[first]}" if first else "Scheduled" if left else "Every platform is skipped"
        action = f"posted:{first}" if first else ""
    return Flow(steps, now, todo, action)
