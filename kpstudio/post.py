"""post.md: title, description and hashtags written by Haiku from the vault note.

Runs `claude -p` lean: from an empty temp folder, no tools, no MCP servers, no
settings, no slash commands, no saved session. If claude is missing or fails, a
template with TODO lines is written instead, so make never stops on it.
Settings: [post] in kpstudio.toml (enabled, model, timeout_s, tags, audio).

The Upload panel edits the title, caption and hashtags. An edited file gets a MARK line, and from then on it is
only rewritten when the owner says so on the web page: these are their own words.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from collections.abc import Callable

from kpstudio import dance, vault
from kpstudio.config import Project
from kpstudio.schema import Scene

SYSTEM = ("You write post drafts for silent pixel-art shorts on YouTube Shorts and TikTok. "
          "Plain, warm, brief. Follow the format exactly and output nothing else.")
DEFAULTS = {"enabled": True, "model": "haiku", "timeout_s": 120, "tags": ["#pixelart", "#shorts"],
            "audio": "original music and sound effects (made for this short). Swap in a platform sound if you like."}
EDITED = ("Title", "Description", "Hashtags")      # what the Upload panel may change
MARK = "<!-- edited by the owner on the Upload panel -->"
LABEL = re.compile(r"^\s*\*\*([^*:]+):\*\*[ \t]*(.*)$")
TITLE_MAX, CAPTION_MAX = 100, 4000               # YouTube takes 100 and 5000; the credit and hashtags follow the caption
REQUIRED = ("**Title:**", "**Description:**", "**Hashtags:**")

Runner = Callable[[str, dict], str]


class PostError(Exception):
    """post.md cannot be saved like this."""


def settings(project: Project) -> dict:
    return {**DEFAULTS, **project.settings.get("post", {})}


def captions(scene: Scene) -> list[str]:
    return [s.text if isinstance(s.text, str) else s.text.get("text", "") for s in scene.shots if s.text]


def build_prompt(scene: Scene, note_text: str, cfg: dict) -> str:
    from kpstudio.shorts import brief, section   # shorts imports make, which imports this module
    b = brief(note_text)
    legend = scene.series == "legend"
    facts = section(note_text, "Fact check") + section(note_text, "Sources")
    lines = [f"Short: {scene.title} ({scene.series} series, {scene.length_s:g}s, silent, loops)",
             f"Hook: {b['hook']}", "Scenes:", *[f"- {s.note}" for s in scene.shots if s.note],
             f"The catch: {b['catch']}"]
    if captions(scene):
        lines.append("On-screen captions: " + " / ".join(captions(scene)))
    if legend:
        lines += ["Fact check notes from the vault:", *(facts or ["(none written)"])]
    lines += ["", "Hashtags describe this video: its subject, culture and humor or mood. No game or app tags.",
              "Write exactly these lines:",
              "**Title:** <at most 60 characters, a hook, may end with one emoji; do not give away the catch>",
              "**Description:** <one sentence>",
              f"**Hashtags:** <3 to 5 hashtags, must include {' '.join(cfg['tags'])}>" if cfg["tags"]
              else "**Hashtags:** <3 to 5 hashtags>"]
    if legend:
        lines.append("**Source note:** <the source and region from the fact check notes, crediting the culture; "
                     "if no source is written there, write exactly: TODO, fact check not done. Never invent a source.>")
    return "\n".join(lines)


def run_claude(prompt: str, cfg: dict, system: str = SYSTEM) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("claude CLI not found on PATH")
    cmd = [exe, "-p", "--model", cfg["model"], "--tools", "", "--strict-mcp-config", "--setting-sources", "",
           "--disable-slash-commands", "--no-session-persistence", "--system-prompt", system]
    with tempfile.TemporaryDirectory(prefix="kpstudio-post-") as cwd:
        done = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                              cwd=cwd, timeout=float(cfg["timeout_s"]))
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout).strip()[-200:] or f"exit {done.returncode}")
    return done.stdout


def clean(reply: str) -> str:
    """Keep only the bold-labelled lines; reject replies without the required ones."""
    keep = [l.strip() for l in reply.splitlines() if l.strip().startswith("**")]
    if not all(any(l.startswith(r) for l in keep) for r in REQUIRED):
        raise RuntimeError("reply did not follow the format")
    return "\n\n".join(keep)


def template(scene: Scene) -> str:
    body = ["**Title:** TODO", "**Description:** TODO", "**Hashtags:** TODO"]
    if scene.series == "legend":
        body.append("**Source note:** TODO, fact check not done.")
    return "\n\n".join(body)


def parts(text: str) -> dict[str, str]:
    """{label: text} of the '**Label:** text' blocks. A text runs until the next label, so it may have several lines."""
    found: dict[str, list[str]] = {}
    lines: list[str] = []
    for line in text.replace(MARK, "").splitlines():
        if m := LABEL.match(line):
            lines = found.setdefault(m.group(1).strip(), [])
            line = m.group(2)
        lines.append(line.rstrip())
    return {label: "\n".join(some).strip() for label, some in found.items()}


def caption(text: str) -> str:
    """The title, description and hashtags of post.md without their labels, one empty line apart. A part that is missing or still TODO is left out."""
    found = parts(text)
    return "\n\n".join(v for label in EDITED if (v := found.get(label, "")) and not v.startswith("TODO"))


def version(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def hashtags(text: str) -> str:
    """'pixelart, #shorts' -> '#pixelart #shorts', each once."""
    return " ".join(dict.fromkeys(f"#{t}" for t in re.split(r"[\s,#]+", text) if t))


def save(path: Path, seen: str, title: str, caption: str, tags: str) -> bool:
    """Put the owner's title, caption and hashtags into post.md; every other line stays. False when nothing changed.
    seen is the version() the page showed, so an old page cannot undo a newer text."""
    text = path.read_text(encoding="utf-8")
    title, caption = " ".join(title.split()), "\n".join(l.rstrip() for l in caption.strip().splitlines())
    new = dict(zip(EDITED, (title, caption, hashtags(tags)), strict=True))
    old = parts(text)
    if all(old.get(k, "") == v for k, v in new.items()):
        return False
    if seen != version(text):
        raise PostError("post.md was changed somewhere else meanwhile; check the text and try again")
    if not title or not caption:
        raise PostError("the title and the caption cannot be empty")
    if len(title) > TITLE_MAX or len(caption) > CAPTION_MAX:
        raise PostError(f"the title may have {TITLE_MAX} characters and the caption {CAPTION_MAX}; now {len(title)} and {len(caption)}")
    if any(LABEL.match(l) or MARK in l for l in caption.splitlines()) or MARK in title:
        raise PostError("a caption line cannot look like **Label:**; that is how post.md is divided")
    out: list[str] = []
    skip, left = False, dict(new)
    for line in text.replace(MARK, "").rstrip().splitlines():
        m = LABEL.match(line)
        label = m.group(1).strip() if m else ""
        if label in left:
            out += [f"**{label}:** {left.pop(label)}", ""]
            skip = True
        elif m or not skip:
            skip = False
            out.append(line)
    for label, value in left.items():
        out += ["", f"**{label}:** {value}"]
    part = path.with_name("post.md.part")
    part.write_text("\n".join(out).rstrip() + f"\n\n{MARK}\n", encoding="utf-8")
    os.replace(part, path)
    return True


def add_credit(path: Path, line: str) -> bool:
    """Put the dance credit into an existing post.md. A credit that is already filled in is left alone."""
    text = path.read_text(encoding="utf-8")
    old = next((l for l in text.splitlines() if l.startswith("**Dance credit:**")), "")
    if not line or old == line or (old and "TODO" not in old):
        return False
    path.write_text(text.replace(old, line) if old else f"{text.rstrip()}\n\n{line}\n", encoding="utf-8")
    return True


def write(project: Project, scene: Scene, out: Path, force: bool = True, runner: Runner = run_claude,
          replace: bool = False) -> tuple[bool, str]:
    """Write out/post.md. Returns (ok, one line for the report). Without force an existing file is kept;
    the owner's own edits are kept unless replace is set."""
    cfg = settings(project)
    path = out / "post.md"
    label = path.relative_to(project.root).as_posix() if path.is_relative_to(project.root) else str(path)
    credit = dance.credit_line(scene.folder)
    if path.is_file() and not force:
        done = "; dance credit line updated" if add_credit(path, credit) else ""
        return True, f"post.md kept ({label}); write_post rewrites it{done}"
    if path.is_file() and not replace and MARK in path.read_text(encoding="utf-8"):
        return False, f"post.md has your own edits, so it was not rewritten ({label}). To replace them, use Rewrite post on the web page"
    if not cfg["enabled"]:
        return True, "post.md: off in kpstudio.toml"
    ok = True
    try:
        note_text = vault.read(vault.find_note(project, scene))
        body, how = clean(runner(build_prompt(scene, note_text, cfg), cfg)), f"by {cfg['model']}"
    except (vault.VaultError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        body, how, ok = template(scene), f"template only ({exc})", False
    if scene.series != "legend":
        body += "\n\n**Source note:** not needed."
    if credit:                                       # from dance.json, never from Haiku, so a name cannot be made up
        body += f"\n\n{credit}"
    out.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {scene.title}: post draft\n\n{body}\n\n**Audio:** {cfg['audio']}\n", encoding="utf-8")
    return ok, f"post.md {how}: {label}"
