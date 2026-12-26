"""Runs this project's own ruff, pyright and pytest and collects what they print."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES = {"lint": ["ruff", "check", "--quiet", "--output-format", "concise"], "types": ["pyright"], "tests": ["pytest", "-q", "-p", "no:cacheprovider"]}


def run(name: str, *args: str) -> tuple[bool, str]:
    """(passed, output) of one tool."""
    done = subprocess.run([sys.executable, "-m", *MODULES[name], *args], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "NO_COLOR": "1", "PYTHONUTF8": "1", "PYRIGHT_PYTHON_IGNORE_WARNINGS": "1"})
    return done.returncode == 0, (done.stdout + done.stderr).strip()
