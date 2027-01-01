"""Bring idea notes from an agent's inbox repo into the vault. It commits nothing and never writes to the inbox.

.venv/Scripts/python scripts/pull_inbox.py --project ../kwentong-pixel                     pull, then list the new notes
.venv/Scripts/python scripts/pull_inbox.py --project ../kwentong-pixel add 2026-12-31-wallow.md \\
    --art carabao-sprite-1.png=assets/characters/animals/carabao_stand.png                 add one of them

The inbox is [inbox] repo in kpstudio.toml, cloned next to the content project with the normal git login:
notes/YYYY-MM-DD-slug.md and art/<slug>/*.png. `add` makes the note with status idea and the next free number
(past [vault] reserved, the numbers of shorts still being planned), a cleaned
sprite per --art (the original goes to raw/<name>_raw.png beside it), and scene.json from the note's scenes. It never replaces a file.
The note names the inbox file it came from; that line is how the next pull knows it is already in the vault.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

from kpstudio import art, drafts, shorts, vault
from kpstudio.config import ProjectError, find_project, load_project

GRID = 48       # sprite width; the Tikbalang is about 36 px wide and 47 tall, so pick a size that fits beside him
CHECKLIST = ["Script and scenes final", "Lore sources checked", "Assets drawn", "Animated (Claude Code)", "Sound added",
             "Reviewed on a phone", "Posted on YouTube Shorts", "Posted on TikTok"]


def inbox_dir(project) -> Path:
    repo = project.settings.get("inbox", {}).get("repo", "")
    if not repo:
        raise ProjectError("set [inbox] repo in kpstudio.toml")
    return project.root.parent / repo.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")


def pull(project) -> None:
    folder = inbox_dir(project)
    command = ["git", "-C", str(folder), "pull", "-q", "--ff-only"] if folder.exists() else \
              ["git", "clone", "-q", project.settings["inbox"]["repo"], str(folder)]
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise ProjectError(f"git {'pull' if 'pull' in command else 'clone'} failed: {done.stderr.strip()[-300:]}")


def source_name(inbox: Path, note: Path) -> str:
    return f"{inbox.name}/notes/{note.name}"


def new_notes(project, inbox: Path) -> list[Path]:
    known = "\n".join(vault.read(n) for n in vault.notes(project))
    return [n for n in sorted((inbox / "notes").glob("*.md")) if source_name(inbox, n) not in known]


def art_of(inbox: Path, note: Path) -> list[Path]:
    slug = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", note.stem)
    return sorted((inbox / "art" / slug).glob("*.png"))


def heading(text: str) -> str:
    found = re.search(r"^# (.+)$", text, re.M)
    if not found:
        raise ProjectError("the inbox note has no '# Title' line")
    return re.sub(r"^\d+\s+", "", found.group(1).strip())      # the number is ours to give


TIMED = re.compile(r"^(\d+\.\s+)(.*?)\s*(\(\d+(?:\.\d+)?\s*-\s*\d+(?:\.\d+)?\s*s\))\s*:\s*(.+)$")


def our_layout(text: str) -> str:
    """Hermes also writes 'Script beats' with the time in mid-line, and the catch as a bold line. The vault, and so
    scene.json, want '## Scenes' with '1. Text (0-3 s)' and '## The catch'. The words stay the same."""
    lines = text.replace("\r\n", "\n").split("\n")
    out, in_scenes = [], False
    for line in lines:
        if line.startswith("## "):
            in_scenes = bool(re.match(r"## (Script beats|Scenes)\b", line))
            line = "## Scenes" if in_scenes else line
        elif in_scenes and (m := TIMED.match(line)):
            line = f"{m[1]}{m[2]}: {m[4].rstrip().rstrip('.')} {m[3]}"
        elif m := re.match(r"\*\*The catch:\*\*\s*(.+)", line):
            line, in_scenes = f"## The catch\n{m[1]}\n\n## Notes", False
        out.append(line)
    return "\n".join(out)


def note_body(text: str, title: str, source: str, placed: dict[str, str]) -> str:
    """The inbox note's own text under our heading, then where its art went, where it came from and our checklist."""
    _, lines, _ = vault.split_frontmatter(text.replace("\r\n", "\n"))
    body = re.sub(r"^# .+$", lambda _: f"# {title}", "\n".join(lines).strip(), count=1, flags=re.M)
    assets = ["", "## Assets", "**From the inbox:** " + ", ".join(f"`{to}` (from `{name}`)" for name, to in placed.items())] if placed else []
    return "\n".join([body, *assets, "", "## Source", f"Idea from `{source}`. Its lore and sources are not checked yet.",
                      "", "## Checklist", *(f"- [ ] {item}" for item in CHECKLIST), ""])


def raw_path(sprite: Path) -> Path:
    """Not the sprite's own name: the sprite index would see that name twice."""
    return sprite.parent / "raw" / f"{sprite.stem}_raw.png"


def check_art(project, files: list[Path], targets: dict[str, str]) -> dict[Path, Path]:
    """Inbox picture -> sprite path. Every picture needs a target, so none is left behind unnoticed."""
    names = {f.name for f in files}
    if names != set(targets):
        raise ProjectError(f"give one --art FILE=assets/... for each of: {', '.join(sorted(names)) or 'none (this note has no art)'}")
    assets, out = project.path("assets").resolve(), {}
    for file in files:
        to = (project.root / targets[file.name]).resolve()
        if not to.is_relative_to(assets) or not re.fullmatch(r"[a-z0-9_]+\.png", to.name):
            raise ProjectError(f"{targets[file.name]}: use a .png in assets/ with a-z, 0-9 and _ in its name")
        for path in (to, raw_path(to)):
            if path.exists() or path in out.values():
                raise ProjectError(f"{path.name} already exists in {path.parent.name}/; pick another name")
        out[file] = to
    return out


def add(project, inbox: Path, name: str, targets: dict[str, str], grid: int = GRID, number: str = "") -> list[str]:
    note = next((n for n in new_notes(project, inbox) if n.name == name), None)
    if note is None:
        raise ProjectError(f"{name} is not a new note in the inbox")
    text = our_layout(vault.read(note))
    sprites = check_art(project, art_of(inbox, note), targets)
    palette = art.load_palette(project)
    clean = {to: art.proper_pixelize(Image.open(file), grid, palette=palette) for file, to in sprites.items()}   # fails before anything is written
    shorts.scene_shots(text)

    parts, title = shorts.brief(text), heading(text)
    form = {"series": shorts.slugify(vault.fields(text).get("series", "")) or "-", "title": title, "hook": parts["hook"],
            "scenes": "\n".join(shorts.section(text, "Scenes")), "catch": parts["catch"], "number": number}
    made = drafts.new_idea(project, form, commit=False)
    if not made.ok or not made.link:
        raise ProjectError(made.text())
    ref = made.link.removeprefix("/write/")

    done = [made.lines[0]]
    for file, to in sprites.items():
        raw = raw_path(to)
        raw.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, raw)
        clean[to].save(to)
        done.append(f"wrote {to.relative_to(project.root).as_posix()} ({clean[to].width}x{clean[to].height}) and raw/{raw.name}")
    draft = drafts.open_note(project, ref)
    placed = {file.name: to.relative_to(project.root).as_posix() for file, to in sprites.items()}
    body = note_body(text, draft.short.title, source_name(inbox, note), placed)
    saved = drafts.save_note(project, ref, {"version": draft.version, "body": body}, commit=False)
    if not saved.ok:
        raise ProjectError(saved.text())
    return [*done, *shorts.new_short(project, ref, commit=False).lines, "nothing committed"]


def listing(inbox: Path, notes: list[Path]) -> list[str]:
    out = []
    for note in notes:
        text = our_layout(vault.read(note))
        out += [f"{note.name}: {vault.fields(text).get('series', '?')}, {heading(text)}", f"  hook: {shorts.brief(text)['hook'] or '-'}",
                f"  art: {', '.join(f.name for f in art_of(inbox, note)) or 'none'}"]
    return [*out, f"{len(notes)} new note(s) in {inbox.name}"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Bring idea notes from the inbox repo into the vault")
    parser.add_argument("--project", type=Path, help="the content project, when not run from inside it")
    commands = parser.add_subparsers(dest="command")
    one = commands.add_parser("add")
    one.add_argument("note")
    one.add_argument("--art", action="append", default=[], metavar="FILE=PATH")
    one.add_argument("--grid", type=int, default=GRID, help="sprite width in pixels")
    one.add_argument("--number", default="", help="instead of the next free one")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # pyright: ignore[reportAttributeAccessIssue]
    try:
        project = load_project(args.project) if args.project else find_project()
        inbox = inbox_dir(project)
        if args.command == "add":
            targets = dict(a.split("=", 1) for a in args.art if "=" in a)
            print("\n".join(add(project, inbox, args.note, targets, args.grid, args.number)))
        else:
            pull(project)
            print("\n".join(listing(inbox, new_notes(project, inbox))))
    except (ProjectError, art.ArtError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
