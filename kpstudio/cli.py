"""Command line: kpstudio <command> ... A short is 'series/NN-slug' or 'NN-slug'.
Every command prints a few lines of plain text, the same text the MCP tools return."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from kpstudio import __version__, art, audio, dance, dance_check, gallery, hook, make, posting, schedule, series, shorts, sprites, teaser, tidy
from kpstudio.art import ArtError
from kpstudio.audio import AudioError
from kpstudio.config import ProjectError, find_project, load_project
from kpstudio.encode import EncodeError
from kpstudio.schema import SceneError
from kpstudio.upload import UploadError, migrate, panel
from kpstudio.vault import VaultError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kpstudio", description="Kwentong Pixel Studio")
    parser.add_argument("--version", action="version", version=f"kpstudio {__version__}")
    parser.add_argument("--project", type=Path, help="content project folder (default: KP_PROJECT or search upward)")
    sub = parser.add_subparsers(dest="command")
    cmd = sub.add_parser("shorts", help="list shorts from the vault")
    cmd.add_argument("--status", default="")
    cmd.add_argument("--series", default="")
    for name, help_text in (("show", "one short: note, scene.json, exports, last render"),
                            ("upload-status", "what the short's note says about its uploads (reads only)"),
                            ("new", "scaffold scene.json from the vault note"),
                            ("hook", "check the note's hook line against the hook rules (Haiku)"),
                            ("post", "rewrite post.md with Haiku"),
                            ("validate", "check scene.json without rendering"),
                            ("frames", "validate, render native frames and the contact sheet"),
                            ("golden", "store the short's current output as its golden.json")):
        sub.add_parser(name, help=help_text).add_argument("short")
    cmd = sub.add_parser("make", help="frames, mix, loudness, MP4, GIF, export, render log, git commit")
    cmd.add_argument("short")
    cmd.add_argument("--no-commit", action="store_true", help="skip the git commit")
    cmd.add_argument("--skip-hook", action="store_true", help="render even if the hook check fails")
    cmd = sub.add_parser("status", help="set the short's status in its vault note")
    cmd.add_argument("short")
    cmd.add_argument("value", choices=make.vault.STATUSES)
    cmd = sub.add_parser("posted", help="mark a short as posted on one platform, take that back, or skip the platform")
    cmd.add_argument("short")
    cmd.add_argument("platform", help=f"{', '.join(posting.PLATFORMS)}, or a key of [posting.extra]")
    cmd.add_argument("--date", default="", help="YYYY-MM-DD (default: today)")
    cmd.add_argument("--time", default="", help="HH:MM")
    cmd.add_argument("--url", default="", help="link to the post")
    only = cmd.add_mutually_exclusive_group()
    only.add_argument("--undo", action="store_true", help="clear the date and the link")
    only.add_argument("--skip", action="store_true", default=None, help="this short does not go to the platform")
    only.add_argument("--unskip", action="store_false", dest="skip", default=None, help="it does after all")
    cmd = sub.add_parser("migrate-posting", help="one time: fill the posting fields of notes from before them; asks Facebook, reads only")
    cmd.add_argument("--write", action="store_true", help="apply the table and commit the notes; without it nothing is written")
    cmd = sub.add_parser("set", help="set episode fields in the short's vault note: key=value ...")
    cmd.add_argument("short")
    cmd.add_argument("pairs", nargs="+", metavar="key=value",
                     help=f"keys: {', '.join(make.vault.EPISODE_FIELDS)}; creature and format take 'a, b'; an empty value clears")
    sub.add_parser("series", help="series notes, or one series part by part with warnings").add_argument("name", nargs="?", default="")
    cmd = sub.add_parser("teaser", help="add the next creature's silhouette and the follow line as the last shot")
    cmd.add_argument("short")
    cmd = sub.add_parser("trailer", help="write the series trailer note and scene.json from series data; never overwrites")
    cmd.add_argument("name")
    cmd.add_argument("--dry-run", action="store_true", help="show the note and the shots, write nothing")
    sub.add_parser("sprites", help="search the sprite index").add_argument("query", nargs="?", default="")
    sub.add_parser("sounds", help="list sound files and generated presets").add_argument("query", nargs="?", default="")
    cmd = sub.add_parser("assets-tidy", help="files in assets/ that break the format, with their new path and who names them (docs/assets.md)")
    cmd.add_argument("--only", default="", metavar="FOLDER", help="one folder, such as props or audio/music")
    cmd.add_argument("--write", action="store_true", help="do the moves, validate every short and commit; without it nothing is written")
    cmd = sub.add_parser("art", help="new pixel art: Modal GPU images, cleaned up into [art] out")
    cmd.add_argument("prompt")
    cmd.add_argument("--count", type=int, default=0, help="images, 1 to 8 (default: [art] count)")
    cmd.add_argument("--seed", type=int, default=-1, help="first seed; the rest follow (default: random)")
    cmd.add_argument("--grid", type=int, default=0, help="width in pixels (default: [art] grid, or kwentong's own pixels)")
    cmd.add_argument("--scene", action="store_true", help="backgrounds: keep the background, no crop")
    cmd.add_argument("--model", choices=list(art.MODELS), help="default: [art] model")
    cmd.add_argument("--raw-prompt", action="store_true", help="send the prompt as is, no template")
    cmd.add_argument("--strength", type=int, default=0, help="percent of a trained style, 10 to 150 (default: 100)")
    cmd.add_argument("--lock-scene", action="store_true", help="lock a scene to the palette too; props always are")
    cmd.add_argument("--ref", action="append", default=[], help="a sprite name or image path to match; up to 4 times, not for sdxl")
    cmd.add_argument("--dry-run", action="store_true", help="show the prompt and an estimate, no GPU")
    cmd = sub.add_parser("art-batch", help="many prompts for many shorts in one Modal run, from a .toml file")
    cmd.add_argument("file", help="path in the project, see docs/art.md")
    cmd.add_argument("--dry-run", action="store_true", help="check the file and list the prompts, no GPU")
    cmd = sub.add_parser("pixelize", help="redo the cleanup of a raw image (no GPU), next to it")
    cmd.add_argument("image", type=Path)
    cmd.add_argument("--grid", type=int, default=0)
    cmd.add_argument("--scene", action="store_true", help="keep the background, no crop")
    cmd.add_argument("--no-clean", action="store_true", help="keep lone pixels")
    cmd.add_argument("--bg-tol", type=int, default=40, help="how close a colour must be to count as background")
    cmd.add_argument("--lock-scene", action="store_true", help="lock a scene to the palette too; props always are")
    cmd = sub.add_parser("art-copy", help="copy a cleaned draft into a short's art/ folder; never overwrites")
    cmd.add_argument("image", help="<run folder>/<seedN>")
    cmd.add_argument("short")
    cmd.add_argument("--name", default="", help="file name (default: from the run's name)")
    cmd = sub.add_parser("dance", help="copy the moves of a dancer in the short's ref/ video into dance.json (docs/dance.md)")
    cmd.add_argument("short")
    cmd.add_argument("--video", default="", help="file name in ref/, when it holds more than one")
    cmd.add_argument("--person", type=int, default=0, help="which dancer, as numbered in ref/people.png")
    cmd.add_argument("--counts", type=int, default=0, help="the clip loops and one round holds this many beats; gives the tempo")
    cmd.add_argument("--bpm", type=float, default=0, help="tempo of the video (default: guessed from its sound)")
    cmd.add_argument("--start", type=float, help="second of beat 1 in the video")
    cmd.add_argument("--beats", type=int, default=0, help="beats to take when the clip does not loop (default 32)")
    cmd.add_argument("--post-bpm", type=float, default=0, help="tempo of the sound the short is posted with")
    cmd.add_argument("--mirror", action=argparse.BooleanOptionalAction, help="swap left and right")
    cmd.add_argument("--rig", default="", help="characters in the sheet: tikbalang,kuya (default: [dance] rigs)")
    cmd.add_argument("--bold", type=float, default=0, help="size of the moves, 1 is as in the video (default: the rig's, 1.6)")
    cmd.add_argument("--name", default="", help="write dance-<name>.json, for a second dance")
    for key, help_text in (("dancer", "name of the dancer"), ("handle", "@name on the platform"), ("link", "the original post"),
                           ("choreographer", "who made the routine, if known"), ("uploader", "who posted this copy, if not the dancer")):
        cmd.add_argument(f"--{key}", default="", help=f"credit: {help_text}")
    cmd.add_argument("--pose", choices=dance.POSE, default="", help="tracker: local (MediaPipe, default) or dwpose (on Modal, for a hard clip)")
    cmd.add_argument("--send", action="store_true", help="with --pose dwpose: the owner said yes to sending this clip to Modal")
    only = cmd.add_mutually_exclusive_group()
    only.add_argument("--preview", action="store_true", help="only make ref/preview.mp4 again, after editing dance.json by hand")
    only.add_argument("--approve", action="store_true", help="only approve the dance its current preview shows")
    cmd.add_argument("--asked", choices=("yes", "no"), default="", help="credit: was the dancer asked")
    sub.add_parser("sheet-backup", help="save the n8n Sheet as CSV in exports/sheet-backup; the web page does it daily")
    sub.add_parser("connections", help="make the secrets folder and show the YouTube sign-in; connecting is on the web page")
    sub.add_parser("mcp", help="run the MCP server on stdio")
    cmd = sub.add_parser("web", help="serve the local web page on 127.0.0.1")
    cmd.add_argument("--port", type=int, help="default: [web] port in kpstudio.toml, else 8765")
    cmd.add_argument("--open", action="store_true", help="open the page in the browser")
    return parser


def dispatch(project, args) -> make.Report:
    if args.command == "shorts":
        return shorts.list_shorts(project, args.status, args.series)
    if args.command == "show":
        return shorts.get_short(project, args.short)
    if args.command == "new":
        return shorts.new_short(project, args.short)
    if args.command == "hook":
        return hook.check_hook(project, args.short)
    if args.command == "post":
        return make.write_post(project, args.short)
    if args.command == "validate":
        return make.check(project, args.short)[1]
    if args.command == "frames":
        return make.frames(project, args.short)
    if args.command == "golden":
        return make.save_golden(project, args.short)
    if args.command == "sheet-backup":
        return schedule.backup(project)
    if args.command == "make":
        return make.make(project, args.short, commit=not args.no_commit, skip_hook=args.skip_hook)
    if args.command == "status":
        return make.set_status(project, args.short, args.value)
    if args.command == "posted":
        return posting.mark(project, args.short, args.platform, args.date, args.time, args.url, args.undo, args.skip)
    if args.command == "migrate-posting":
        return migrate.migrate(project, args.write)
    if args.command == "set":
        bad = [p for p in args.pairs if "=" not in p]
        if bad:
            return make.Report().fail(f"expected key=value, got: {' '.join(bad)}")
        return series.set_fields(project, args.short, dict(p.split("=", 1) for p in args.pairs))
    if args.command == "series":
        return series.get_series(project, args.name) if args.name else series.list_series(project)
    if args.command == "teaser":
        return teaser.add_teaser(project, args.short)
    if args.command == "trailer":
        return teaser.write_trailer(project, args.name, args.dry_run)
    if args.command == "art":
        return art.gen_art(project, args.prompt, args.count, args.seed, args.grid, args.scene, args.model or "", args.raw_prompt,
                           args.strength, args.lock_scene, args.ref, dry_run=args.dry_run)
    if args.command == "art-batch":
        return art.gen_batch(project, args.file, args.dry_run)
    if args.command == "pixelize":
        return art.pixelize_file(project, args.image, args.grid, args.scene, not args.no_clean, args.bg_tol, args.lock_scene)
    if args.command == "art-copy":
        return gallery.copy_draft(project, args.image, args.short, args.name)
    if args.command == "dance" and (args.preview or args.approve):
        return (dance_check.make_preview if args.preview else dance_check.approve)(project, args.short, args.name)
    if args.command == "dance":
        return dance.extract(project, args.short, args.name, args.video, args.person, args.bpm, args.start, args.counts, args.beats,
                             args.post_bpm, args.mirror, args.rig, args.bold, {k: getattr(args, k) for k in dance.CREDIT if getattr(args, k)},
                             pose=args.pose, send=args.send)
    if args.command == "upload-status":
        return panel.status(project, args.short)
    if args.command == "connections":
        return panel.setup(project)
    if args.command == "assets-tidy":
        return tidy.tidy(project, args.only, args.write)
    if args.command == "sprites":
        return make.Report(lines=sprites.load(project.root, project.settings).search(args.query))
    return make.Report(lines=audio.library(project.root, args.query))


def main(argv: list[str] | None = None) -> int:
    if reconfigure := getattr(sys.stdout, "reconfigure", None):
        reconfigure(errors="replace")   # a note's emoji must not crash a cp1252 console
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    if args.command == "mcp":
        from kpstudio import mcp_server   # loads the mcp package only when serving
        mcp_server.main()
        return 0
    if args.command == "web":
        try:
            project = load_project(args.project) if args.project else find_project()
        except ProjectError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        from kpstudio.web.app import serve   # loads fastapi and uvicorn only when serving
        try:
            serve(project.root, args.port or int(project.settings.get("web", {}).get("port", 8765)), args.open)
        except ProjectError as exc:   # a bad KP_WEB_HOST or a missing ALLOWED_LOGIN
            print(f"error: {exc}", file=sys.stderr)
            return 2
        return 0
    try:
        project = load_project(args.project) if args.project else find_project()
        report = dispatch(project, args)
    except (ProjectError, SceneError, AudioError, EncodeError, VaultError, ArtError, UploadError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(report.text())
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
