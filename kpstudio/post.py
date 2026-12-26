"""post.md: title, description and hashtags written by Haiku from the vault note.

Runs `claude -p` lean: from an empty temp folder, no tools, no MCP servers, no
settings, no slash commands, no saved session. If claude is missing or fails, a
template with TODO lines is written instead, so make never stops on it.
Settings: [post] in kpstudio.toml (enabled, model, timeout_s, tags, audio).
"""

from __future__ import annotations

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
REQUIRED = ("**Title:**", "**Description:**", "**Hashtags:**")

Runner = Callable[[str, dict], str]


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


def add_credit(path: Path, line: str) -> bool:
    """Put the dance credit into an existing post.md. A credit that is already filled in is left alone."""
    text = path.read_text(encoding="utf-8")
    old = next((l for l in text.splitlines() if l.startswith("**Dance credit:**")), "")
    if not line or old == line or (old and "TODO" not in old):
        return False
    path.write_text(text.replace(old, line) if old else f"{text.rstrip()}\n\n{line}\n", encoding="utf-8")
    return True


def write(project: Project, scene: Scene, out: Path, force: bool = True, runner: Runner = run_claude) -> tuple[bool, str]:
    """Write out/post.md. Returns (ok, one line for the report). Without force an existing file is kept."""
    cfg = settings(project)
    path = out / "post.md"
    label = path.relative_to(project.root).as_posix() if path.is_relative_to(project.root) else str(path)
    credit = dance.credit_line(scene.folder)
    if path.is_file() and not force:
        done = "; dance credit line updated" if add_credit(path, credit) else ""
        return True, f"post.md kept ({label}); write_post rewrites it{done}"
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
