"""The owner's own drafts, written from the web page: a new idea note, or a note's text.

Everything stays inside the vault. A new note never replaces a file (it is opened with
exclusive create), and a text edit keeps the frontmatter lines exactly as they are and is
refused when the note changed after it was opened, so a tablet and the laptop cannot
silently overwrite each other.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from kpstudio import gitops, shorts, vault
from kpstudio.config import Project, ProjectError
from kpstudio.make import Report, rel

MAX_CHARS = 100_000
TITLE_MAX = 80
BAD_TITLE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
NUMBERED = re.compile(r"^\s*\d+\.\s+")


def version(text: str) -> str:
    """A short fingerprint of a note's exact text, for the 'changed since you opened it' check."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def series_folders(project: Project) -> dict[str, tuple[str, Path]]:
    """series slug -> (display name, folder that holds its short notes), from the notes already there."""
    out: dict[str, tuple[str, Path]] = {}
    for s in shorts.all_shorts(project):
        folder = s.note.parent
        name = folder.parent.name if folder.name == "Shorts" else folder.name
        out.setdefault(s.series, (name.removesuffix(" Series"), folder))
    return dict(sorted(out.items()))


def reserved_numbers(project: Project, series: str) -> set[int]:
    """Numbers the owner keeps for shorts still being planned, which have no note yet:
    [vault] reserved = { tikbalang = "41-51, 60" } in kpstudio.toml."""
    table = project.settings.get("vault", {}).get("reserved", {})
    text = table.get(series, "") if isinstance(table, dict) else None
    out: set[int] = set()
    for part in text.split(",") if isinstance(text, str) else ["?"]:
        if not part.strip():
            continue
        m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", part)
        if not m:
            raise ProjectError(f'[vault] reserved in kpstudio.toml: write {series} = "41-51" or "41, 43"')
        out.update(range(int(m[1]), int(m[2] or m[1]) + 1))
    return out


def next_number(project: Project, series: str) -> str:
    """The next free two-digit number in a series ('01' for a new one), past any reserved ones."""
    used = [int(s.number) for s in shorts.all_shorts(project) if s.series == series and s.number.isdigit()]
    reserved, number = reserved_numbers(project, series), max(used, default=0) + 1
    while number in reserved:
        number += 1
    return f"{number:02d}"


def clean_title(title: str) -> str:
    title = " ".join(title.split())
    if not title:
        raise ProjectError("give the idea a title")
    if BAD_TITLE.search(title) or title.startswith(".") or ".." in title:
        raise ProjectError('a title cannot use < > : " / \\ | ? * or start with a dot')
    if len(title) > TITLE_MAX:
        raise ProjectError(f"keep the title under {TITLE_MAX} characters")
    return title


def scene_lines(text: str) -> list[str]:
    """One scene per line; lines without a number get '1. ', '2. ' in order."""
    rows = [l.strip() for l in text.replace("\r\n", "\n").split("\n") if l.strip()]
    return [l if NUMBERED.match(l) else f"{n}. {l}" for n, l in enumerate(rows, 1)]


def idea_text(series_name: str, heading: str, hook: str, scenes: list[str], catch: str) -> str:
    """The same layout as the notes written by hand, so every other step reads it unchanged."""
    lines = ["---", f"series: {vault.scalar(series_name)}", "status: idea", "---", f"# {heading}", "",
             f"**Hook (first second):** {hook.strip()}", "", "## Scenes", *scenes, "", "## The catch",
             *[l.strip() for l in catch.replace("\r\n", "\n").split("\n") if l.strip()], ""]
    return "\n".join(lines)


def new_idea(project: Project, form: dict, commit: bool | None = None) -> Report:
    """Write '<Series> Series/Shorts/NN Title.md' with status idea. Never overwrites."""
    title = clean_title(form.get("title", ""))
    hook = " ".join(form.get("hook", "").split())
    if not hook:
        raise ProjectError("write the hook line: what happens in the first second")
    known = series_folders(project)
    picked = form.get("series", "").strip()
    if picked and picked != "new":
        if picked not in known:
            raise ProjectError(f"no series '{picked}' in the vault")
        name, folder = known[picked]
        key = picked
    else:
        name = clean_title(form.get("new_series", ""))
        key = shorts.slugify(name)
        if not key:
            raise ProjectError("give the new series a name with letters or digits")
        if key in known:
            name, folder = known[key]
        else:
            folder = project.path("vault") / f"{name} Series" / "Shorts"
    number = form.get("number", "").strip() or next_number(project, key)
    if not number.isdigit() or len(number) > 3:
        raise ProjectError("the number is one to three digits, such as 07")
    number = f"{int(number):02d}"
    taken = [s for s in shorts.all_shorts(project) if s.series == key and s.number.isdigit() and int(s.number) == int(number)]
    if taken:
        raise ProjectError(f"{key} already has a part {number}: {taken[0].title}; pick another number")
    heading = f"{number} {title}"
    note = folder / f"{heading}.md"
    text = idea_text(name, heading, hook, scene_lines(form.get("scenes", "")), form.get("catch", ""))
    if len(text) > MAX_CHARS:
        raise ProjectError(f"the idea is longer than {MAX_CHARS} characters")
    vault_root = project.path("vault").resolve()
    if not note.resolve().is_relative_to(vault_root):
        raise ProjectError("that note would land outside the vault")
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with note.open("x", encoding="utf-8", newline="") as f:
            f.write(text)
    except FileExistsError:
        return Report().fail(f"{rel(project, note)} already exists; open it instead")
    report = Report(lines=[f"wrote {rel(project, note)} (status idea)"])
    if note not in vault.notes(project):
        report.add("note: [vault] notes in kpstudio.toml does not match this folder, so the board will not list it")
    else:
        s = shorts.from_note(project, note)
        report.link = f"/write/{s.series}/{s.slug}"
    report.add("next: check the hook, or keep writing the scenes")
    return finish(project, report, note, f"docs: new idea {heading}", commit)


@dataclass(frozen=True)
class Draft:
    short: shorts.Short
    front: list[str]   # frontmatter lines, shown read-only
    body: str          # what the owner edits, with \n line endings
    version: str


def open_note(project: Project, ref: str) -> Draft:
    s = shorts.resolve(project, ref)
    text = vault.read(s.note)
    front, body, _ = vault.split_frontmatter(text)
    return Draft(short=s, front=front, body="\n".join(body), version=version(text))


def save_note(project: Project, ref: str, form: dict, commit: bool | None = None) -> Report:
    """Replace the note's text below the frontmatter, if nobody changed the note since `version`."""
    s = shorts.resolve(project, ref)
    text = vault.read(s.note)
    if form.get("version", "") != version(text):
        return Report().fail("the note changed somewhere else after you opened it (Obsidian, Syncthing or another tab). "
                             "Nothing was saved. Copy your text, reload the page, then paste it back in.")
    body = form.get("body", "").replace("\r\n", "\n").replace("\r", "\n")
    if len(body) > MAX_CHARS:
        return Report().fail(f"the note is longer than {MAX_CHARS} characters; nothing was saved")
    front, _, nl = vault.split_frontmatter(text)
    rows = text.split(nl)
    had_front = rows[0].strip() == "---" and any(r.strip() == "---" for r in rows[1:])
    if not had_front and body.lstrip("\n").startswith("---"):
        return Report().fail("the frontmatter is set by the studio's buttons, not here; remove the --- block and save again")
    lines = body.rstrip("\n").split("\n")
    out = nl.join((["---", *front, "---"] if had_front else []) + lines)
    if text.endswith(nl):
        out += nl
    if out == text:
        return Report(lines=["no changes to save"])
    s.note.write_text(out, encoding="utf-8", newline="")
    report = Report(lines=[f"saved {rel(project, s.note)}"])
    report.link = f"/write/{s.series}/{s.slug}"
    return finish(project, report, s.note, f"docs: edit {s.title}", commit)


def finish(project: Project, report: Report, note: Path, message: str, commit: bool | None) -> Report:
    if commit is None:
        commit = project.settings.get("git", {}).get("commit", True)
    if commit:
        report.add(gitops.commit_paths(project.root, [note], message))
    return report
