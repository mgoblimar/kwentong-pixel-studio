"""Command line: kpstudio <command> <short>. A short is 'series/NN-slug' or 'NN-slug'."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from kpstudio import __version__, make
from kpstudio.audio import AudioError
from kpstudio.encode import EncodeError
from kpstudio.config import ProjectError, find_project, load_project
from kpstudio.schema import SceneError

COMMANDS = {
    "validate": ("Check scene.json without rendering", lambda p, s: make.check(p, s)[1]),
    "frames": ("Validate, render native frames and the contact sheet", make.frames),
    "make": ("Frames, contact sheet, audio mix, MP4, GIF, export", make.make),
    "golden": ("Store this short's current output as its golden.json", make.save_golden),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kpstudio", description="Kwentong Pixel Studio")
    parser.add_argument("--version", action="version", version=f"kpstudio {__version__}")
    parser.add_argument("--project", type=Path, help="content project folder (default: KP_PROJECT or search upward)")
    sub = parser.add_subparsers(dest="command")
    for name, (help_text, _) in COMMANDS.items():
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("short", help="series/NN-slug or NN-slug")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    try:
        project = load_project(args.project) if args.project else find_project()
        report = COMMANDS[args.command][1](project, args.short)
    except (ProjectError, SceneError, AudioError, EncodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(report.text())
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
