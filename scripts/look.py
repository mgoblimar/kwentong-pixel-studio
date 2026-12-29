"""Shows whether the app and a video really work, without reading a diff:

  .venv/Scripts/python scripts/look.py                 the web tabs
  .venv/Scripts/python scripts/look.py 39-regift ...   the web tabs and the exported video of each short
  .venv/Scripts/python scripts/look.py --no-web 39-regift
  .venv/Scripts/python scripts/look.py --only shorts   the web tabs whose picture name starts with that
  .venv/Scripts/python scripts/look.py --theme shark   the web tabs in that theme, in look/web-shark/

Web: starts the app on a free port and saves look/web/<laptop|tablet|phone>-<page>.png in the installed Edge or Chrome.
It only looks: anything but a GET is refused. Fails on a page error, a failed request or a page wider than the screen.
Video: compares the exported MP4 with scene.json and kpstudio.toml (size, frames, seconds, loudness), then saves
look/<short>/preview.gif and frames.png, the same moments side by side. It never renders; run make first.
A studio-sound copy next to it is checked too: the same picture, 48 kHz stereo and the loudness; its GIF is preview_studio.gif."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Browser, Page, Playwright, sync_playwright
from playwright.sync_api import Error as BrowserError
from tools import ROOT

from kpstudio import dance_check, series, shorts
from kpstudio.config import Project, ProjectError, find_project, load_project
from kpstudio.schema import SceneError, load_scene
from kpstudio.upload import sound
from kpstudio.web import themes

OUT = ROOT / "look"
SIBLING = ROOT.parent / "kwentong-pixel"
SCREENS = {"laptop": {"viewport": {"width": 1440, "height": 900}},
           "tablet": {"viewport": {"width": 800, "height": 1180}, "has_touch": True, "is_mobile": True},
           "phone": {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}}
BROWSERS = 2             # at a time; each takes a few hundred MB
LOUDNESS_SLACK = 1.0     # LUFS; AAC moves the level a little after the loudness pass
GIF_FPS, GIF_WIDTH = 10, 270
SHEET = 12               # moments in frames.png


def content() -> Project:
    try:
        return find_project()
    except ProjectError:
        return load_project(SIBLING)


def command(*args: str) -> str:
    done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise RuntimeError(f"{args[0]} failed: {done.stderr.strip()[-300:]}")
    return done.stdout + done.stderr


@contextmanager
def web_app(project: Project):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k not in ("KP_WEB_HOST", "ALLOWED_LOGIN")}
    app = subprocess.Popen([sys.executable, "-c", "import sys; from kpstudio.cli import main; sys.exit(main())", "--project", str(project.root),
                            "web", "--port", str(port)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"{url}/status", timeout=2).close()
                break
            except OSError:
                if app.poll() is not None:
                    raise RuntimeError("the web app stopped while starting") from None
                time.sleep(0.2)
        else:
            raise RuntimeError("the web app did not start")
        yield url
    finally:
        app.terminate()
        app.wait(10)


def open_browser(play: Playwright) -> Browser:
    for channel in ("msedge", "chrome", None):
        try:
            return play.chromium.launch(channel=channel)
        except BrowserError:
            continue
    raise RuntimeError("no Edge or Chrome found; run: playwright install chromium")


def pages(project: Project, short: str) -> dict[str, str]:
    """Name and address of what is worth a picture. The short is the one asked for, else one with a video."""
    known = shorts.all_shorts(project)
    one = shorts.resolve(project, short) if short else next((s for s in known if (project.path("exports") / s.series / s.slug / f"{s.slug}.mp4").is_file()), None)
    found = {"shorts": "/", "shorts-filters": "/#filters", "shorts-waiting": "/?mine=yes", "shorts-list": "/?view=list", "shorts-archive": "/?view=archive", "schedule": "/schedule", "write": "/write", "series": "/series", "art-make": "/art?view=make", "art-drafts": "/art?view=drafts", "art-grouped": "/art?view=drafts&group=kind", "art-batches": "/art?view=batches", "art-new-batch": "/art?view=batches&new=1", "assets": "/assets", "assets-filters": "/assets#filters", "assets-animated": "/assets?motion=animated", "assets-open": "/assets?open=assets/characters/tikbalang/tikbalang_strut_0.png", "connections": "/connections", "settings": "/settings"}
    if notes := series.series_notes(project):
        found["one-series"] = f"/series/{notes[0].key}"
    if one:
        found |= {"short": f"/short/{one.ref}", "upload": f"/short/{one.ref}#upload", "note": f"/short/{one.ref}#note", "details": f"/short/{one.ref}#details", "edit-note": f"/write/{one.ref}"}
    if dancing := next((s for s in ([one] if one else []) + known if dance_check.items(project, s)), None):
        found["dance"] = f"/short/{dancing.ref}#dance"
    return found


def look_at(page: Page, url: str, out: Path) -> list[str]:
    """Saves a picture of the page and returns what is wrong with it."""
    problems: list[str] = []
    page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
    page.on("response", lambda r: problems.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    page.route("**/*", lambda route: route.continue_() if route.request.method == "GET" else route.abort())
    page.goto(url, wait_until="load")
    # a lazy image below the fold, in a column beside the screen or in a closed tab never loads
    page.wait_for_function("[...document.images].every(i => i.complete || !i.checkVisibility() || i.getBoundingClientRect().top > innerHeight || i.getBoundingClientRect().left >= innerWidth)", timeout=10_000)
    wide = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    if wide > 0:
        problems.append(f"{wide} px wider than the screen")
    page.screenshot(path=out)
    return problems


def check_screen(screen: str, addresses: dict[str, str], folder: Path, theme: str) -> tuple[bool, str]:
    """Every page at one size, in a browser of its own, so that sizes can run side by side."""
    ok, lines = True, []
    with sync_playwright() as play:
        browser = open_browser(play)
        context = browser.new_context(**SCREENS[screen])
        if theme:
            context.add_init_script(f'localStorage.setItem("kpstudio:theme", "{theme}")')
        for name, address in addresses.items():
            page = context.new_page()
            try:
                problems = look_at(page, address, folder / f"{screen}-{name}.png")
            except BrowserError as exc:
                problems = [str(exc).splitlines()[0]]
            page.close()
            ok = ok and not problems
            lines.append(f"{'FAIL' if problems else 'PASS'}  {screen} {name}" + "".join(f"\n      {p}" for p in problems))
        browser.close()
    return ok, "\n".join(lines)


def check_web(project: Project, short: str, theme: str, only: str = "") -> bool:
    folder = OUT / (f"web-{theme}" if theme else "web")
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    with web_app(project) as url, ThreadPoolExecutor(BROWSERS) as pool:
        addresses = {name: url + address for name, address in pages(project, short).items() if name.startswith(only)}
        results = list(pool.map(lambda screen: check_screen(screen, addresses, folder, theme), SCREENS))
    print("\n".join(text for _, text in results))
    return all(ok for ok, _ in results)


def loudness(movie: Path) -> tuple[float, float]:
    """(LUFS, true peak in dB) of the finished file."""
    text = command("ffmpeg", "-hide_banner", "-nostats", "-i", str(movie), "-vn", "-af", "loudnorm=print_format=json", "-f", "null", "-")
    found = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", text)
    if not found:
        raise RuntimeError("ffmpeg gave no loudness")
    data = json.loads(found.group(0))
    return float(data["input_i"]), float(data["input_tp"])


def picture(movie: Path) -> str:
    return command("ffmpeg", "-v", "error", "-i", str(movie), "-map", "0:v", "-c", "copy", "-f", "md5", "-").strip()


def preview(movie: Path, out: Path) -> None:
    command("ffmpeg", "-y", "-v", "error", "-i", str(movie), "-vf", f"fps={GIF_FPS},scale={GIF_WIDTH}:-2:flags=neighbor,split[a][b];[a]palettegen=max_colors=64[p];[b][p]paletteuse=dither=none",
            "-loop", "0", str(out))


def check_studio(project: Project, movie: Path, copy: Path) -> list[tuple[bool, str]]:
    voice = command("ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=sample_rate,channels", "-of", "csv=p=0", str(copy)).strip()
    level, peak = loudness(copy)
    target = sound.target_of(project)
    return [(picture(movie) == picture(copy), "studio copy: the same picture as the export"),
            (voice == "48000,2", f"studio copy: sound {voice}, want 48000,2"),
            (abs(level - target) <= sound.SLACK and peak < 0, f"studio copy: loudness {level:.1f} LUFS, want {target:g} within {sound.SLACK:g} (peak {peak:.1f} dB)")]


def check_short(project: Project, ref: str) -> tuple[bool, str]:
    short = shorts.resolve(project, ref)
    scene = load_scene(short.scene)
    movie = project.path("exports") / short.series / short.slug / f"{short.slug}.mp4"
    if not movie.is_file():
        return False, f"FAIL  {short.slug}: no exported MP4; run kpstudio make {short.slug}"
    probe = json.loads(command("ffprobe", "-v", "error", "-count_packets", "-show_entries", "stream=codec_type,width,height,nb_read_packets:format=duration",
                               "-of", "json", str(movie)).split("\n}\n")[0] + "\n}")
    video = next(s for s in probe["streams"] if s["codec_type"] == "video")
    seconds, frames = float(probe["format"]["duration"]), int(video["nb_read_packets"])
    size, want = (video["width"], video["height"]), tuple(scene.canvas.output)
    rows = [(size == want, f"size {size[0]}x{size[1]}, want {want[0]}x{want[1]}"),
            (frames == scene.frame_count, f"frames {frames}, want {scene.frame_count}"),
            (abs(seconds - scene.length_s) <= 1.5 / scene.canvas.fps, f"seconds {seconds:.2f}, want {scene.length_s:g}")]
    if any(s["codec_type"] == "audio" for s in probe["streams"]):
        level, peak = loudness(movie)
        target = project.settings.get("audio", {}).get("loudness_lufs", -14)
        if target is None or target is False:
            rows.append((True, f"loudness {level:.1f} LUFS, no target set (peak {peak:.1f} dB)"))
        else:
            rows.append((abs(level - target) <= LOUDNESS_SLACK, f"loudness {level:.1f} LUFS, want {target} within {LOUDNESS_SLACK:g} (peak {peak:.1f} dB)"))
    else:
        rows.append((False, "no sound"))

    folder = OUT / short.slug
    folder.mkdir(parents=True, exist_ok=True)
    small = f"scale={GIF_WIDTH}:-2:flags=neighbor"
    preview(movie, folder / "preview.gif")
    copy = movie.with_name(f"{short.slug}_studio.mp4")
    if copy.is_file():
        rows += check_studio(project, movie, copy)
        preview(copy, folder / "preview_studio.gif")
    command("ffmpeg", "-y", "-v", "error", "-i", str(movie), "-vf", f"fps={SHEET / seconds:.6f},{small},tile={SHEET // 2}x2:padding=4", "-frames:v", "1",
            str(folder / "frames.png"))
    lines = [f"{'PASS' if ok else 'FAIL'}  {short.slug} {text}" for ok, text in rows]
    if short.scene.stat().st_mtime > movie.stat().st_mtime:
        lines.append(f"NOTE  {short.slug}: scene.json changed after this video was made")
    return all(ok for ok, _ in rows), "\n".join([*lines, f"      look/{short.slug}/preview.gif, frames.png"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Screenshots of the web tabs, and checks on exported videos.")
    parser.add_argument("shorts", nargs="*", help="NN-slug or series/NN-slug")
    parser.add_argument("--no-web", action="store_true", help="only check the videos")
    parser.add_argument("--theme", choices=list(themes.every()), default="", help="the web tabs in this theme, not the default one")
    parser.add_argument("--only", default="", help="only the web tabs whose picture name starts with this")
    args = parser.parse_args()
    try:
        project = content()
        with ThreadPoolExecutor(2) as pool:
            videos = [pool.submit(check_short, project, ref) for ref in args.shorts]
            ok = args.no_web or check_web(project, args.shorts[0] if args.shorts else "", args.theme, args.only)
            for job in videos:
                passed, text = job.result()
                print(text)
                ok = ok and passed
    except (ProjectError, SceneError, RuntimeError) as exc:
        print(f"FAIL  {exc}")
        return 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
