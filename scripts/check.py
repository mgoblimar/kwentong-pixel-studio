"""Everything that must pass before a commit, side by side: .venv/Scripts/python scripts/check.py"""

from __future__ import annotations

import re
import sys
from concurrent.futures import ThreadPoolExecutor

from tools import ROOT, run

SLOW = "tests/test_dance.py"    # more than half of the test time, so it runs in two parts


def test_groups() -> list[list[str]]:
    names = list(dict.fromkeys(re.findall(r"^def (test_\w+)", (ROOT / SLOW).read_text(encoding="utf-8"), re.M)))
    ids = [f"{SLOW}::{n}" for n in names]
    return [ids[::2], ids[1::2], ["tests", f"--ignore={SLOW}"]]


def main() -> int:
    jobs = [("types", []), ("lint", ["."]), *(("tests", group) for group in test_groups())]
    with ThreadPoolExecutor(len(jobs)) as pool:
        results = list(pool.map(lambda job: run(job[0], *job[1]), jobs))
    for (name, _), (passed, output) in zip(jobs, results, strict=True):
        print(f"{'PASS' if passed else 'FAIL'}  {name}  {output.splitlines()[-1] if output else ''}" if passed else f"FAIL  {name}\n{output}")
    return 0 if all(passed for passed, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
