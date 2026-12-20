"""Command line: kpstudio <command> ... A short is 'series/NN-slug' or 'NN-slug'.
Every command prints a few lines of plain text, the same text the MCP tools return."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from kpstudio import __version__, audio, make, sprites
from kpstudio.audio import AudioError
from kpstudio.config import ProjectError, find_project, load_project
from kpstudio.encode import EncodeError
from kpstudio.schema import SceneError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kpstudio", description="Kwentong Pixel Studio")
    parser.add_argument("--version", action="version", version=f"kpstudio {__version__}")
    parser.add_argument("--project", type=Path, help="content project folder (default: KP_PROJECT or search upward)")
    sub = parser.add_subparsers(dest="command")
    for name, help_text in (("validate", "check scene.json without rendering"),
                            ("frames", "validate, render native frames and the contact sheet"),
                            ("golden", "store the short's current output as its golden.json")):
        sub.add_parser(name, help=help_text).add_argument("short")
    cmd = sub.add_parser("make", help="frames, mix, loudness, MP4, GIF, export, render log, git commit")
    cmd.add_argument("short")
    cmd.add_argument("--no-commit", action="store_true", help="skip the git commit")
    cmd = sub.add_parser("status", help="set the short's status in its vault note")
    cmd.add_argument("short")
    cmd.add_argument("value", choices=make.vault.STATUSES)
    sub.add_parser("sprites", help="search the sprite index").add_argument("query", nargs="?", default="")
    sub.add_parser("sounds", help="list sound files and generated presets").add_argument("query", nargs="?", default="")
    return parser


def dispatch(project, args) -> make.Report:
    if args.command == "validate":
        return make.check(project, args.short)[1]
    if args.command == "frames":
        return make.frames(project, args.short)
    if args.command == "golden":
        return make.save_golden(project, args.short)
    if args.command == "make":
        return make.make(project, args.short, commit=not args.no_commit)
    if args.command == "status":
        return make.set_status(project, args.short, args.value)
    if args.command == "sprites":
        return make.Report(lines=sprites.load(project.root, project.settings).search(args.query))
    return make.Report(lines=audio.library(project.root, args.query))


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    try:
        project = load_project(args.project) if args.project else find_project()
        report = dispatch(project, args)
    except (ProjectError, SceneError, AudioError, EncodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(report.text())
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
