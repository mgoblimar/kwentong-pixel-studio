"""Hook check: Haiku judges the note's one-line frame 1 against the vault's hook rules.

It reads the written line, not the rendered picture, so it works before scene.json exists.
The hooks of the best posted shorts (note field `views:`) go along as advice only. The
verdict is kept in the short's hook.json until the hook line, rules or model change, so
repeat renders are fast and get the same answer. Settings: [hook] in kpstudio.toml.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from kpstudio import golden, post, vault
from kpstudio.config import Project, ProjectError

HOOK_FILE = "hook.json"
MODES = ("off", "warn", "block")
DEFAULTS = {"mode": "off", "model": "haiku", "timeout_s": 120, "rules": "vault/04 Hook Rules.md",
            "section": "First second", "best": 3}
LEVELS = ("pass", "warn", "fail")
SYSTEM = ("You check the opening frame of silent pixel-art shorts against fixed rules. "
          "Strict but fair, plain, brief. Follow the format exactly and output nothing else.")
ANSWER = re.compile(r"^\W*(\d+)\W+(pass|warn|fail)\b\W*(.*)$", re.IGNORECASE)


@dataclass(frozen=True)
class Verdict:
    level: str          # pass, warn, fail, or unchecked (Haiku or the note is not available)
    lines: list[str]


def settings(project: Project) -> dict:
    cfg = {**DEFAULTS, **project.settings.get("hook", {})}
    if cfg["mode"] not in MODES:
        raise ProjectError(f"[hook] mode must be one of {', '.join(MODES)}")
    return cfg


def rules(project: Project, cfg: dict) -> list[str]:
    from kpstudio.shorts import section   # shorts imports make, which imports this module
    path = project.root / cfg["rules"]
    if not path.is_file():
        raise ProjectError(f"no hook rules at {cfg['rules']}")
    found = [l.strip()[2:].strip() for l in section(vault.read(path), cfg["section"]) if l.strip().startswith("- ")]
    if not found:
        raise ProjectError(f"no '- ' rules under '## {cfg['section']}' in {cfg['rules']}")
    return found


def best_openings(project: Project, skip: Path, count: int) -> list[tuple[int, str, str]]:
    """(views, title, hook) of the most viewed posted shorts, without the one being checked."""
    from kpstudio.shorts import bold_line
    rows = []
    for note in vault.notes(project):
        text = vault.read(note)
        meta = vault.fields(text)
        views = re.sub(r"[,_ ]", "", meta.get("views", ""))
        line = bold_line(text, "Hook")
        if note != skip and meta.get("status") == "posted" and views.isdigit() and line:
            rows.append((int(views), note.stem, line))
    return sorted(rows, reverse=True)[:count]


def build_prompt(line: str, rule_list: list[str], best: list[tuple[int, str, str]]) -> str:
    out = ["Frame 1 and the first second of a new short, as written by its author:", line, "", "Rules:",
           *[f"{n}. {r}" for n, r in enumerate(rule_list, 1)], ""]
    if best:
        out += ["Openings of this channel's most viewed shorts, for taste only. Never warn or fail a line for being different:",
                *[f"- {title} ({views} views): {text}" for views, title, text in best], ""]
    return "\n".join(out + [
        "Judge the line against each rule:",
        "- pass: the line meets the rule, or says nothing against it. A named subject counts as on screen and readable; "
        "do not ask for size, framing or design details. 'He' is the series' main character.",
        "- warn: the line only partly meets the rule.",
        "- fail: the line breaks the rule, such as a title card, a fade-in, an empty place, or a subject that only stands there.",
        f"Write exactly {len(rule_list)} lines, one per rule, then one rewrite line:",
        "<rule number>. <pass|warn|fail> - <reason, at most 15 words>",
        "Rewrite: <the same moment, made more active, at most 35 words. Keep the characters, place and joke; add no new people, objects or events>"])


def parse(reply: str, rule_count: int) -> Verdict:
    found: dict[int, tuple[str, str]] = {}
    for raw in reply.splitlines():
        m = ANSWER.match(raw.strip())
        if m:
            found.setdefault(int(m.group(1)), (m.group(2).lower(), m.group(3).strip().strip("*").strip()))
    if set(found) != set(range(1, rule_count + 1)):
        raise RuntimeError("reply did not follow the format")
    level = max((lv for lv, _ in found.values()), key=LEVELS.index)
    lines = [f"  {n}. {lv}: {why}" for n, (lv, why) in sorted(found.items())]
    rewrite = re.search(r"^\W*Rewrite\W*:\W*(.+)$", reply, re.IGNORECASE | re.MULTILINE)
    if rewrite and level != "pass":
        lines.append(f"  suggested: {rewrite.group(1).strip()}")
    return Verdict(level, lines)


def judge(project: Project, note: Path, folder: Path, runner=None) -> Verdict:
    """The verdict for one note, from hook.json when nothing it depends on has changed."""
    from kpstudio.shorts import bold_line
    cfg = settings(project)
    line = bold_line(vault.read(note), "Hook")
    if not line:
        return Verdict("fail", ["  the note has no '**Hook (first second):**' line that describes frame 1"])
    rule_list = rules(project, cfg)
    key = hashlib.sha256(json.dumps([line, rule_list, cfg["model"], build_prompt("", [], [])]).encode()).hexdigest()[:16]
    saved = folder / HOOK_FILE
    try:
        old = json.loads(saved.read_text(encoding="utf-8"))
        if old["key"] == key and old["level"] in LEVELS:
            return Verdict(old["level"], list(old["lines"]))
    except (OSError, ValueError, KeyError, TypeError):
        pass   # none yet, or damaged: ask again
    prompt = build_prompt(line, rule_list, best_openings(project, note, int(cfg["best"])))
    try:
        reply = runner(prompt, cfg) if runner else post.run_claude(prompt, cfg, SYSTEM)
        verdict = parse(reply, len(rule_list))
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        return Verdict("unchecked", [f"  {exc}"])
    folder.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps({"key": key, "hook": line, "level": verdict.level, "lines": verdict.lines},
                                ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return verdict


def check_hook(project: Project, ref: str, runner=None):
    """The action behind CLI, MCP and web: always runs, whatever the mode; needs only the note."""
    from kpstudio import shorts
    from kpstudio.make import Report
    short = shorts.resolve(project, ref)
    verdict = judge(project, short.note, short.folder, runner)
    return Report(ok=verdict.level in ("pass", "warn"),
                  lines=[f"hook {short.slug}: {verdict.level}", *verdict.lines])


def gate(project: Project, scene, report, block: bool) -> bool:
    """Before rendering: add the verdict to the report. False means stop (mode block, make, fail)."""
    cfg = settings(project)
    if cfg["mode"] == "off" or (scene.folder / golden.GOLDEN_FILE).is_file():   # approved shorts are not judged again
        return True
    try:
        verdict = judge(project, vault.find_note(project, scene), scene.folder)
    except (vault.VaultError, ProjectError) as exc:
        verdict = Verdict("unchecked", [f"  {exc}"])
    report.add(f"hook: {verdict.level}")
    if verdict.level != "pass":
        report.lines += verdict.lines
    if verdict.level == "fail" and block and cfg["mode"] == "block":
        report.fail("nothing rendered: fix the note's hook line, or make again with skip-hook")
        return False
    return True
