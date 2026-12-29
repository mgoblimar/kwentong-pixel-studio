"""The short's Obsidian note: find it, set allowed frontmatter fields, keep a render log.

Edits are line-based so Obsidian sees no reformatting: key order, quoting and line
endings stay as they were. Only FIELDS may be written, plus the "## Render log" section.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from kpstudio.config import Project
from kpstudio.schema import Scene

EPISODE_FIELDS = ("creature", "teaser", "planned_date", "planned_time", "facebook_date", "facebook_time", "tiktok_date", "tiktok_time", "pinned_youtube", "pinned_tiktok", "lore_check", "format")
UPLOAD_FIELDS = ("youtube_id", "youtube_status", "uploaded_at")      # written by an upload
FACEBOOK_FIELDS = ("facebook_id", "facebook_status", "facebook_at")
POSTING_FIELDS = ("posted_youtube", "posted_facebook", "posted_tiktok", "youtube_url", "facebook_url", "tiktok_url", "youtube_publish_at", "facebook_publish_at",
                  "tiktok_status", "tiktok_at", "skip_platforms", "n8n_copied")      # read by posting.py
ANSWER_FIELDS = ("made_for_kids", "ai_content", "upload_sound", "facebook_ai", "facebook_sound")      # what the owner answered at the last upload
FIELDS = ("status", "series", "number", "slug", *POSTING_FIELDS, *UPLOAD_FIELDS, *FACEBOOK_FIELDS, *ANSWER_FIELDS, *EPISODE_FIELDS)
STATUSES = ("idea", "scripted", "animated", "posted")
LOG_HEADING = "## Render log"
LOG_KEEP = 12


class VaultError(Exception):
    """The note is missing, ambiguous, or the change is not allowed."""


def read(path: Path) -> str:
    """Raw text with line endings untouched (read_text would turn CRLF into LF)."""
    return path.read_bytes().decode("utf-8")


def split_frontmatter(text: str) -> tuple[list[str], list[str], str]:
    """(frontmatter lines without the --- fences, body lines, newline). No frontmatter -> []."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return lines[1:i], lines[i + 1:], nl
    return [], lines, nl


KEY = re.compile(r"^([A-Za-z_][\w-]*):\s*(.*)$")


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) > 1 and value[0] == value[-1] == '"':
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value.strip('"\'')


def fields(text: str) -> dict[str, str]:
    """Every field as one line. Obsidian writes a list as a block of '- a' lines, which reads here as '[a, b]'."""
    front, _, _ = split_frontmatter(text)
    out = {}
    for i, line in enumerate(front):
        m = KEY.match(line)
        if m:
            block = [] if m.group(2).strip() else block_items(front, i)
            out[m.group(1)] = f"[{', '.join(block)}]" if block else unquote(m.group(2))
    return out


def items(value: str) -> list[str]:
    """'[a, b]' or 'a, b' as a list."""
    return [v for v in (unquote(x) for x in value.strip().strip("[]").split(",")) if v]


def list_field(text: str, key: str) -> list[str]:
    """A list in frontmatter: 'key: [a, b]', 'key: a, b' or a block of '  - a' lines."""
    front, _, _ = split_frontmatter(text)
    for i, line in enumerate(front):
        m = KEY.match(line)
        if not m or m.group(1) != key:
            continue
        value = m.group(2).strip()
        return items(value) if value else block_items(front, i)
    return []


def block_items(front: list[str], i: int) -> list[str]:
    return [v for v in (unquote(x.strip()[1:]) for x in continuation(front, i) if x.strip().startswith("-")) if v]


def continuation(front: list[str], i: int) -> list[str]:
    """The lines after front[i] that belong to its value (indented, or '- ' list items)."""
    out = []
    for line in front[i + 1:]:
        if not line.strip() or not (line[0] in " \t" or line.startswith("- ")):
            break
        out.append(line)
    return out


def scalar(value: str) -> str:
    """A one-line YAML value: plain when safe, else double-quoted."""
    if "\n" in value or "\r" in value:
        raise VaultError("a field value must be one line")
    if value and (value != value.strip() or re.search(r"[:#\[\]{}\"',&*!|>%@`]", value) or value[0] in "-?"):
        return json.dumps(value, ensure_ascii=False)
    return value


def notes(project: Project) -> list[Path]:
    pattern = project.settings.get("vault", {}).get("notes", "**/Shorts/*.md")
    return sorted(project.path("vault").glob(pattern))


def find_note(project: Project, scene: Scene) -> Path:
    """By frontmatter slug; else by number prefix ('01 ...md') inside a folder or
    series field matching the scene's series."""
    candidates = notes(project)
    exact = [p for p in candidates if fields(p.read_text(encoding="utf-8")).get("slug") == scene.id]
    if len(exact) == 1:
        return exact[0]
    number = scene.id.split("-", 1)[0]
    series = scene.series.lower()
    loose = [p for p in candidates if p.name.startswith(number + " ")
             and (series in p.as_posix().lower() or fields(p.read_text(encoding="utf-8")).get("series", "").lower() == series)]
    if len(loose) == 1:
        return loose[0]
    found = ", ".join(p.name for p in exact or loose) or "none"
    raise VaultError(f"note for {scene.series}/{scene.id}: expected one, found {found}; set 'slug: {scene.id}' in its frontmatter")


def set_fields(path: Path, values: dict[str, str], platforms: Iterable[str] = ()) -> list[str]:
    """Set frontmatter fields in place; returns the keys that changed. platforms: the extra ones of [posting.extra],
    which add posted_<key> and <key>_url to FIELDS."""
    allowed = (*FIELDS, *(f for p in platforms for f in (f"posted_{p}", f"{p}_url")))
    bad = [k for k in values if k not in allowed]
    if bad:
        raise VaultError(f"not allowed to edit: {', '.join(bad)} (allowed: {', '.join(allowed)})")
    if "status" in values and values["status"] not in STATUSES:
        raise VaultError(f"status must be one of {', '.join(STATUSES)}")
    text = read(path)
    front, body, nl = split_frontmatter(text)
    if not front and not text.startswith("---"):
        front = []
    changed, front = [], list(front)
    for key, value in values.items():
        line = f"{key}: {value}" if value else f"{key}:"
        idx = next((i for i, l in enumerate(front) if re.match(rf"^{re.escape(key)}:", l)), None)
        if idx is None:
            front.append(line)
            changed.append(key)
            continue
        extra = len(continuation(front, idx))   # a block list's '  - item' lines go with the key
        if front[idx] != line or extra:
            front[idx:idx + 1 + extra] = [line]
            changed.append(key)
    if changed:
        path.write_text(nl.join(["---", *front, "---", *body]), encoding="utf-8", newline="")
    return changed


def add_log(path: Path, entry: str, keep: int = LOG_KEEP) -> None:
    """Append '- entry' to the Render log section (created at the end if missing);
    only the newest `keep` entries stay."""
    text = read(path)
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    while lines and not lines[-1].strip():
        lines.pop()
    if LOG_HEADING not in lines:
        lines += ["", LOG_HEADING, ""]
    start = lines.index(LOG_HEADING) + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("#")), len(lines))
    entries = [l for l in lines[start:end] if l.startswith("- ")] + [f"- {entry}"]
    section = ["", *entries[-keep:], ""]
    out = lines[:start] + section + lines[end:]
    while out and not out[-1].strip():
        out.pop()
    path.write_text(nl.join(out) + nl, encoding="utf-8", newline="")


def stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")
