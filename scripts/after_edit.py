"""Claude Code runs this after each edit (.claude/settings.json): lint and types for the edited Python file.
Prints nothing when all is well. Exit code 2 shows the problems to Claude."""

from __future__ import annotations

import importlib.util
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from tools import ROOT, run

FOLDERS = ("kpstudio", "tests", "scripts", "deploy")
MAX_CHARS = 3000


def main() -> int:
    raw = json.loads(sys.stdin.buffer.read()).get("tool_input", {}).get("file_path", "")
    path = (ROOT / raw).resolve()
    if path.suffix != ".py" or not path.is_file() or not path.is_relative_to(ROOT) or path.relative_to(ROOT).parts[0] not in FOLDERS:
        return 0
    if missing := [m for m in ("ruff", "pyright") if not importlib.util.find_spec(m)]:
        print(f"not checked, {' and '.join(missing)} missing: pip install -e \".[dev]\"", file=sys.stderr)
        return 1
    with ThreadPoolExecutor() as pool:
        jobs = {name: pool.submit(run, name, str(path)) for name in ("lint", "types")}
        problems = [f"{name} failed\n{job.result()[1]}" for name, job in jobs.items() if not job.result()[0]]
    if problems:
        print("\n\n".join(problems).replace(str(ROOT), ".")[:MAX_CHARS], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
