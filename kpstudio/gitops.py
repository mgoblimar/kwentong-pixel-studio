"""Commit only the files kpstudio touched, never the whole working tree."""

from __future__ import annotations

import subprocess
from pathlib import Path


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def commit_moves(root: Path, moves: dict[str, str], changed: list[str], message: str) -> str:
    """One commit of files that `git mv` moved and of files that changed. The names go in through stdin: they can be too long for a command line."""
    if run(root, "add", "--", *changed).returncode != 0:
        return "git add failed; the moves are staged, not committed"
    names = "\0".join([*moves, *moves.values(), *changed])
    done = subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", message, "--pathspec-from-file=-", "--pathspec-file-nul"],
                          input=names, capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        return f"git commit failed: {done.stderr.strip()[-200:]}"
    return "git: " + run(root, "log", "--oneline", "-1").stdout.strip()


def commit_paths(root: Path, paths: list[Path], message: str) -> str:
    """Stage and commit just these paths. Returns a one-line result for the report."""
    if run(root, "rev-parse", "--is-inside-work-tree").returncode != 0:
        return "git: not a repository, nothing committed"
    rels = [p.relative_to(root).as_posix() for p in paths if p.exists()]
    if not rels:
        return "git: nothing to commit"
    added = run(root, "add", "--", *rels)
    if added.returncode != 0:
        return f"git add failed: {added.stderr.strip()[-200:]}"
    if run(root, "diff", "--cached", "--quiet", "--", *rels).returncode == 0:
        return "git: no changes to commit"
    done = run(root, "commit", "-q", "-m", message, "--", *rels)
    if done.returncode != 0:
        return f"git commit failed: {done.stderr.strip()[-200:]}"
    return "git: " + run(root, "log", "--oneline", "-1").stdout.strip()
