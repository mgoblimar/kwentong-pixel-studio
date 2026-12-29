"""FastAPI app for the local web page. Pages read the vault and exports; each button calls
the same function as the CLI and returns the same text. One action runs at a time.

Only loopback Host headers are served, and a POST whose Origin is another site is refused,
so a web page elsewhere cannot trigger make or a git commit (or read files via DNS rebinding).

Two environment variables open it to one tailnet through `tailscale serve`, which adds the
Tailscale-User-Login header and strips fake copies: KP_WEB_HOST is the one extra https host
name, ALLOWED_LOGIN the only login served. With ALLOWED_LOGIN set, every request needs it.
"""

from __future__ import annotations

import io
import logging
import math
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import Path
from collections.abc import Callable
from dataclasses import replace
from urllib.parse import quote, urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image, ImageDraw
from starlette.concurrency import run_in_threadpool

from kpstudio import art, artmake, assetformat, assets, assetview, board, dance, dance_check, drafts, gallery, hook, make, post, posting, review, schedule, series, sheet, shorts, vault, workflow
from kpstudio.art import ArtError
from kpstudio.artmake import number
from kpstudio.audio import AudioError
from kpstudio.config import Project, ProjectError, load_project
from kpstudio.encode import EncodeError
from kpstudio.review import batches as unrun
from kpstudio.schema import SceneError
from kpstudio.series import formats as series_formats
from kpstudio.upload import UploadError, facebook, panel, tiktok, youtube
from kpstudio.vault import STATUSES, VaultError
from kpstudio.web import themes

ERRORS = (ProjectError, SceneError, AudioError, EncodeError, VaultError, ArtError, UploadError)
HERE = Path(__file__).parent
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
ICON_SIZES = (192, 512)        # what Android asks for
log = logging.getLogger("kpstudio.web")


def set_status(project: Project, ref: str, form: dict) -> make.Report:
    status = form.get("status", "")
    if status not in STATUSES:
        return make.Report().fail(f"error: status must be one of {', '.join(STATUSES)}")
    return make.set_status(project, ref, status)


def set_planned(project: Project, ref: str, form: dict) -> make.Report:
    """planned_date and planned_time, only those that changed: an empty box must not add an empty line to the note."""
    short = shorts.resolve(project, ref)
    note = vault.fields(vault.read(short.note))
    values = {k: form[k].strip() for k in ("planned_date", "planned_time") if k in form and form[k].strip() != note.get(k, "")}
    if not values:
        return make.Report(lines=[f"{make.rel(project, short.note)}: unchanged"])
    return series.set_fields(project, ref, values)


def set_format(project: Project, ref: str, form: dict) -> make.Report:
    """Turns one format on or off. The rest of the note's list stays as it is."""
    now, value = vault.items(vault.fields(vault.read(shorts.resolve(project, ref).note)).get("format", "")), form.get("format", "")
    return series.set_fields(project, ref, {"format": ", ".join([*(v for v in now if v != value), *([value] if form.get("on") == "on" else [])])})


def real(form: dict, key: str) -> float | None:
    value = form.get(key, "").strip().replace(",", ".")
    try:
        found = float(value) if value else None
    except ValueError:
        raise ArtError(f"{key} must be a number") from None
    if found is not None and not math.isfinite(found):
        raise ArtError(f"{key} must be a number")
    return found


def set_dance(project: Project, ref: str, form: dict) -> make.Report:
    return dance.extract(project, ref, form.get("name", ""), form.get("video", ""), number(form, "person", 0), real(form, "bpm") or 0,
                         real(form, "start"), number(form, "counts", 0), number(form, "beats", 0), real(form, "post_bpm") or 0,
                         form.get("mirror") == "on", form.get("rigs", ""), real(form, "bold") or 0,
                         {k: form.get(k, "").strip() for k in dance.CREDIT},
                         pose=form.get("pose", ""), send=form.get("send") == "on")


ACTIONS: dict[str, Callable[[Project, str, dict], make.Report]] = {
    "new": lambda p, ref, form: shorts.new_short(p, ref),
    "validate": lambda p, ref, form: make.check(p, ref)[1],
    "frames": lambda p, ref, form: make.frames(p, ref),
    "make": lambda p, ref, form: make.make(p, ref, commit=form.get("commit") == "on",
                                         skip_hook=form.get("skip_hook") == "on"),
    "hook": lambda p, ref, form: hook.check_hook(p, ref),
    "post": lambda p, ref, form: make.write_post(p, ref, replace=form.get("replace") == "on"),
    "post-text": panel.save_text,
    "golden": lambda p, ref, form: make.save_golden(p, ref),
    "status": set_status,
    "planned": set_planned,
    "format": set_format,
    "posted": lambda p, ref, form: posting.mark(p, ref, form.get("platform", ""), form.get("date", ""), form.get("time", ""), form.get("url", "")),
    "posted-undo": lambda p, ref, form: posting.mark(p, ref, form.get("platform", ""), undo=True),
    "skip": lambda p, ref, form: posting.mark(p, ref, form.get("platform", ""), skip=True),
    "unskip": lambda p, ref, form: posting.mark(p, ref, form.get("platform", ""), skip=False),
    "check-facebook": lambda p, ref, form: facebook.check(p, ref),
    "tiktok-shared": lambda p, ref, form: tiktok.shared(p, ref),
    "dance": set_dance,
    "dance-preview": lambda p, ref, form: dance_check.make_preview(p, ref, form.get("name", "")),
    "dance-approve": lambda p, ref, form: dance_check.approve(p, ref, form.get("name", ""), form.get("seen", "")),
    "thumbnail": lambda p, ref, form: youtube.set_thumbnail(p, ref),
    "forget-upload": lambda p, ref, form: youtube.forget(p, ref, form.get("video", "")),
    "forget-facebook": lambda p, ref, form: facebook.forget(p, ref, form.get("video", "")),
    "dance-reopen": lambda p, ref, form: dance_check.reopen(p, ref, form.get("name", "")),
}


def querystring(values: dict) -> str:
    """'?a=1&b=2' from the values that are set, or ''."""
    query = urlencode({k: v for k, v in values.items() if v})
    return f"?{query}" if query else ""


def viewer_items(listed: list) -> list[dict]:
    """What the large view needs per image, as JSON in the page."""
    return [{"id": i.id, "run": run.name, "image": i.stem, "raw": i.raw, "rawSize": i.raw_size, "cleaned": i.cleaned,
             "cleanedSize": i.cleaned_size, "preview": f"/art/media/{quote(run.name)}/{quote(i.preview)}" if i.preview else "", "mark": i.mark, "seed": i.seed, "style": run.model, "kind": run.kind,
             "strength": run.strength, "width": run.width, "short": run.short, "day": run.day, "prompt": run.prompt, "label": run.label,
             "copyName": gallery.copy_name(run.name, run.short), "made": run.made, "assetName": assetformat.clean(gallery.copy_name(run.name, run.short))}
            for run, i in listed]


@lru_cache(maxsize=64)
def still_png(gif: Path, mtime: float) -> bytes:
    """One frame of a preview GIF at its own size, so the board does not decode dozens of animations."""
    with Image.open(gif) as im:
        im.seek(min(getattr(im, "n_frames", 1) - 1, 10))
        out = io.BytesIO()
        im.convert("RGB").save(out, format="PNG")
    return out.getvalue()


def app_icon(project: Project, size: int) -> bytes:
    """The studio's icon: [web] icon, else the watermark logo, else a plain play sign."""
    name = project.settings.get("web", {}).get("icon") or project.settings.get("watermark", {}).get("logo")
    try:
        with Image.open(project.root / str(name)) as im:
            icon = im.convert("RGBA").resize((size, size), Image.Resampling.NEAREST)
    except OSError:
        icon = Image.new("RGBA", (16, 16), "#193c3e")
        ImageDraw.Draw(icon).polygon([(5, 3), (5, 12), (12, 8)], fill="#f3b43f")
        icon = icon.resize((size, size), Image.Resampling.NEAREST)
    out = io.BytesIO()
    icon.save(out, format="PNG")
    return out.getvalue()


def host_name(host: str) -> str:
    """'127.0.0.1:8765' -> '127.0.0.1'; '[::1]:8765' -> '[::1]'."""
    return host.rsplit(":", 1)[0] if host.count(":") == 1 or host.startswith("[") and "]:" in host else host


def access() -> tuple[str, str]:
    """(extra https host, allowed Tailscale login) from the environment; "" means not set."""
    host = os.environ.get("KP_WEB_HOST", "").strip().lower()
    login = os.environ.get("ALLOWED_LOGIN", "").strip().lower()
    if host and not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host):
        raise ProjectError("KP_WEB_HOST must be a bare host name, without https:// or a port")
    if host and not login:
        raise ProjectError("KP_WEB_HOST needs ALLOWED_LOGIN, the Tailscale login that may open the page")
    return host, login


def create_app(root: Path) -> FastAPI:
    """root is the content project; its kpstudio.toml is re-read on every request."""
    web_host, allowed_login = access()
    app = FastAPI(title="Kwentong Pixel Studio", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    pages = Jinja2Templates(directory=HERE / "templates", context_processors=[lambda request: {"look": themes.look(project()), "waiting": waiting_count(), "scheduled": sheet.enabled(project())}])
    pages.env.filters.update(querystring=querystring, viewer_items=viewer_items,
                             options=lambda values, names={}: [(v, names.get(v, v)) for v in values])
    pages.env.globals["assets_version"] = int(max(f.stat().st_mtime for f in (HERE / "static").rglob("*")))
    pages.env.globals["where"] = "VM" if web_host else "Laptop"     # only the VM's setup sets it
    busy = threading.Lock()        # held by the one action in progress
    job: dict = {}                 # what /status shows: running, stage, platform, since, last
    failed: dict[str, dict[str, str]] = {}      # short -> platform -> why its last upload stopped, until the next try or a restart
    signed: dict = {}              # how the last sign-in went, shown once on Connections

    def project() -> Project:
        return load_project(root)

    def waiting_count() -> int:
        """For the header of every page. A note that cannot be read is the board's to report, so the other pages still open."""
        try:
            return board.waiting(project())
        except (OSError, ValueError, *ERRORS):
            log.warning("the waiting count could not be made", exc_info=True)
            return 0

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.headers.get("host", "").lower()
        remote = bool(web_host) and host in (web_host, f"{web_host}:443")
        if not remote and host_name(host) not in LOCAL_HOSTS:
            return PlainTextResponse("This page is served on localhost only.", status_code=403)
        if allowed_login and request.headers.get("tailscale-user-login", "").strip().lower() != allowed_login:
            return PlainTextResponse("This page is not open to this login.", status_code=403)
        origin = request.headers.get("origin")
        if request.method != "GET" and origin and origin != (f"https://{web_host}" if remote else f"http://{host}"):
            return PlainTextResponse("Cross-site request refused.", status_code=403)
        return await call_next(request)

    def short_or_404(series: str, slug: str) -> shorts.Details:
        try:
            p = project()
            return shorts.details_of(p, shorts.resolve(p, f"{series}/{slug}"), strict=False)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc

    def tiktok_connection(p: Project) -> youtube.Connection | None:
        """None while the setting is off: the pages then show nothing of it."""
        return tiktok.connection(p) if tiktok.settings(p)["enabled"] is True else None

    def draft_counts(p: Project, every: list[shorts.Short]) -> dict[str, int]:
        """Art images per short slug, from the names of the run folders."""
        slugs = [s.slug for s in every]
        counts: dict[str, int] = {}
        for name, images in art.run_sizes(p).items():
            slug = art.run_short(name, slugs)
            counts[slug] = counts.get(slug, 0) + images
        return counts

    @app.get("/")
    def index(request: Request):
        p = project()
        platforms, every, today = board.address_keys(p), board.rows(p), board.today_of(p)
        f = board.Filters.from_query(request.url.query, platforms)
        found, archive = board.apply(every, f, today), replace(f, view="archive", stage=(), sort="")
        quick = board.quick(every, f, today, platforms)
        return pages.TemplateResponse(request, "index.html", {
            "f": f, "total": len(every), "shown": len(found), "platforms": platforms, "labels": board.LABELS["stage"], "sorts": board.SORTS,
            "columns": board.columns(found, f) if f.view == "board" else {}, "rows": found, "months": board.by_month(found),
            "quick": quick, "shown_quick": {(c.name, c.value) for c in quick}, "active": board.active(f, platforms),
            "groups": board.groups(p, every, f, platforms), "views": board.views(platforms), "clear": board.address(f.cleared()),
            "tabs": {"board": board.address(replace(f, view="board")), "list": board.address(replace(f, view="list")), "archive": board.address(archive)},
            "archived": len(board.apply(every, archive, today)), "sort_links": {s: board.address(replace(f, sort=s)) for s in board.SORTS},
            "pips": lambda r: posting.pips(p, r.meta), "badge_link": review.link, "planned": lambda r: posting.planned_chip(p, r.meta)})

    @app.get("/icon-{size}.png")
    def icon(size: int):
        if size not in ICON_SIZES:
            raise HTTPException(404, "no such icon")
        return Response(app_icon(project(), size), media_type="image/png", headers={"Cache-Control": "max-age=86400"})

    @app.get("/app.webmanifest")
    def manifest():
        """Lets Android keep the page on the home screen as an app with its own icon."""
        colors = themes.chosen(project()).colors
        return JSONResponse({
            "name": "Kwentong Pixel Studio", "short_name": "KP Studio", "id": "/", "start_url": "/", "scope": "/",
            "display": "standalone", "background_color": colors["bg"], "theme_color": colors["frame"],
            "icons": [{"src": f"/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png"} for n in ICON_SIZES]},
            media_type="application/manifest+json")

    @app.get("/settings")
    def settings_page(request: Request):
        return pages.TemplateResponse(request, "settings.html", {
            "themes": list(themes.every().values()), "swatches": themes.SWATCHES, "problems": themes.problems(project()) + posting.problems(project())})

    @app.get("/mascot/{theme}")
    def mascot(theme: str):
        sprite = themes.mascot(project(), theme)
        if sprite is None:
            raise HTTPException(404, "no mascot for this theme")
        return Response(sprite[0], media_type="image/png", headers={"Cache-Control": "no-cache"})

    @app.get("/review")
    def old_review_page():
        """The To check tab that was. board.js sends its old #sections on to the board with their reason."""
        return RedirectResponse("/?mine=1")

    @app.get("/short/{series}/{slug}")
    def short_page(request: Request, series: str, slug: str):
        d = short_or_404(series, slug)
        p = project()
        mtime = {k: int(path.stat().st_mtime) for k, path in d.files.items()}
        post_text = d.files["post"].read_text(encoding="utf-8", errors="replace") if "post" in d.files else ""
        drafts = draft_counts(p, shorts.all_shorts(p)).get(d.short.slug, 0)
        stages = {job["platform"]: job.get("stage", "")} if job.get("platform") and job.get("running") == f"upload {d.short.ref}" else {}
        note = vault.fields(vault.read(d.short.note))
        given = vault.items(note.get("format", ""))
        dances = dance_check.items(p, d.short)
        return pages.TemplateResponse(request, "short.html", {
            "d": d, "s": d.short, "w": review.look(p, d), "dances": dances, "takes_video": dance_check.takes_video(d.short), "limits": dance.settings(p),
            "note_url": "obsidian://open?path=" + quote(str(d.short.note.resolve()), safe=""), "mtime": mtime, "post": post_text, "caption": post.caption(post_text), "statuses": STATUSES, "drafts": drafts,
            "youtube": youtube.connection(p), "facebook": facebook.connection(p), "tiktok": tiktok_connection(p), "panel": panel.view(p, d, stages, failed.get(d.short.ref)), "uploads": youtube.settings(p)["enabled"],
            "approved": workflow.approved(d), "thumbnail": any((d.short.folder / n).is_file() for n in youtube.THUMBNAIL_FILES), "folder": make.rel(p, d.short.folder),
            "youtube_id": note.get("youtube_id", ""), "facebook_id": note.get("facebook_id", ""), "planned": (note.get("planned_date", ""), note.get("planned_time", "")),
            "flow": workflow.flow(p, d, drafts), "names": posting.names(p), "formats": list(dict.fromkeys((*series_formats(p), *given))), "given": given, "out": d.short.status == "posted" or posting.started(p, note), "shots": [shorts.shot_line(shot) for shot in d.scene.shots] if d.scene else [],
            "note": make.rel(p, d.short.note), "commit": p.settings.get("git", {}).get("commit", True)})

    @app.get("/still/{series}/{slug}")
    def still(series: str, slug: str):
        d = short_or_404(series, slug)
        if "gif" not in d.files:
            raise HTTPException(404, "no gif yet")
        return Response(still_png(d.files["gif"], d.files["gif"].stat().st_mtime), media_type="image/png",
                        headers={"Cache-Control": "max-age=31536000"})   # the page adds ?v=<mtime>

    @app.get("/media/{series}/{slug}/{kind}")
    def media(series: str, slug: str, kind: str):
        if kind not in shorts.MEDIA:
            raise HTTPException(404, "unknown media")
        d = short_or_404(series, slug)
        if kind not in d.files:
            raise HTTPException(404, f"no {kind} yet")
        media_type = "text/plain; charset=utf-8" if kind == "post" else None
        return FileResponse(d.files[kind], media_type=media_type, headers={"Cache-Control": "no-cache"})

    @app.get("/dance/media/{series}/{slug}/{file}")
    def dance_media(series: str, slug: str, file: str):
        path = dance_check.media_file(short_or_404(series, slug).short.folder, file)
        if path is None:
            raise HTTPException(404, "no such file")
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    async def run_action(request: Request, label: str, fn: Callable[[Project, dict], make.Report]):
        form = {k: str(v) for k, v in (await request.form()).items()}
        if not busy.acquire(blocking=False):
            return JSONResponse({"ok": False, "text": f"busy: {job.get('running', 'an action')} is still running"}, status_code=409)
        job.update(running=label, stage="", platform="", since=time.monotonic())

        def work() -> dict:   # frees the lock itself, so a closed page cannot free it while the work goes on
            try:
                report = fn(project(), form)
                result = {"ok": report.ok, "text": report.text(), **({"url": report.link} if report.link else {})}
            except ERRORS as exc:
                result = {"ok": False, "text": f"error: {exc}"}
            except Exception as exc:   # show it on the page too, not only in the server log
                log.exception("%s failed", label)
                result = {"ok": False, "text": f"error: {type(exc).__name__}: {exc} (traceback in the server window)"}
            job.update(running="", stage="", platform="", last={"name": label, **result})
            busy.release()
            return result

        if form.get("background") == "on":       # the page follows /status, so a tablet may sleep or leave
            threading.Thread(target=work, daemon=True).start()
            return {"ok": True, "text": "started", "started": True}
        return await run_in_threadpool(work)

    @app.post("/dance/add")
    async def dance_upload(request: Request):
        """A reference video for a short. The size is checked before the body is read."""
        size, most = request.headers.get("content-length", ""), dance.settings(project())["upload_mb"]
        if not size.isdigit() or int(size) > (most + 1) * 1_000_000:
            return JSONResponse({"ok": False, "text": f"error: the video is over {most} MB; cut it to the dance"}, status_code=413)
        video = (await request.form()).get("video")
        name, file = getattr(video, "filename", ""), getattr(video, "file", None)
        if not name:
            return {"ok": False, "text": "error: choose a video first"}
        return await run_action(request, "add video", lambda p, form: dance.upload(p, form.get("short", ""), name, file))

    @app.get("/status")
    def status():
        """The action in progress and the last result, for a page opened or reloaded meanwhile."""
        now = job.get("running", "")
        return {"running": now, "seconds": round(time.monotonic() - job["since"]) if now else 0, "last": job.get("last"),
                **{k: job[k] for k in ("stage", "platform") if job.get(k)}}

    @app.post("/action/{series}/{slug}/{name}")
    async def action(request: Request, series: str, slug: str, name: str):
        ref = f"{series}/{slug}"
        if name == "upload":
            return await run_action(request, f"upload {ref}", lambda p, form: panel.upload(
                p, ref, form, lambda platform, text: job.update(platform=platform, stage=text), failed.setdefault(ref, {})))
        if name == "tiktok-inbox":               # its own button, never part of Upload to selected
            return await run_action(request, f"upload {ref}", lambda p, form: tiktok.to_inbox(
                p, ref, lambda text: job.update(platform="tiktok", stage=text)))
        if name not in ACTIONS:
            raise HTTPException(404, f"unknown action '{name}'")
        if name in ("forget-upload", "forget-facebook"):
            failed.get(ref, {}).pop("facebook" if name == "forget-facebook" else "youtube", None)
        return await run_action(request, f"{name} {ref}", lambda p, form: ACTIONS[name](p, ref, form))

    @app.get("/write")
    def write_page(request: Request):
        p = project()
        folders = drafts.series_folders(p)
        groups: dict[str, list] = {st: [] for st in ("idea", "scripted")}
        rest = []
        for s in shorts.all_shorts(p):
            (groups[s.status] if s.status in groups else rest).append((s, shorts.details_of(p, s, strict=False).brief["hook"]))
        return pages.TemplateResponse(request, "write.html", {
            "folders": folders, "numbers": {k: drafts.next_number(p, k) for k in folders}, "groups": groups, "rest": rest,
            "commit": p.settings.get("git", {}).get("commit", True)})

    @app.get("/write/{series}/{slug}")
    def edit_page(request: Request, series: str, slug: str):
        d = short_or_404(series, slug)
        p = project()
        draft = drafts.open_note(p, d.short.ref)
        return pages.TemplateResponse(request, "edit.html", {
            "d": d, "s": d.short, "draft": draft, "note": make.rel(p, d.short.note), "limit": drafts.MAX_CHARS,
            "commit": p.settings.get("git", {}).get("commit", True)})

    @app.post("/write/new")
    async def write_new(request: Request):
        return await run_action(request, "new idea", lambda p, form: drafts.new_idea(p, form, commit=form.get("commit") == "on"))

    @app.post("/write/{series}/{slug}/save")
    async def write_save(request: Request, series: str, slug: str):
        short_or_404(series, slug)
        ref = f"{series}/{slug}"
        return await run_action(request, f"save {ref}", lambda p, form: drafts.save_note(p, ref, form, commit=form.get("commit") == "on"))

    @app.get("/art")
    def art_page(request: Request, q: str = "", style: str = "", kind: str = "", short: str = "", day: str = "",
                 review: str = "", form: str = "", open: str = "", view: str = "", group: str = "", new: str = ""):
        p = project()
        known = shorts.all_shorts(p)
        batches = unrun(p, {s.slug for s in known if s.status != "posted"})
        every = gallery.runs(p, [s.slug for s in known])
        found = [run for run in every if gallery.matches(run, style, kind, short, day, q)]
        items = [item for run in found for item in run.items]
        groups = [(run, [i for i in run.items if gallery.shown(i, review)]) for run in found]
        groups = [(run, some) for run, some in groups if some]
        by_id = {item.id: (run, item) for run in every for item in run.items}
        listed = [(run, item) for run, some in groups for item in some]
        if open in by_id and open not in {item.id for _, item in listed}:
            listed.append(by_id[open])     # a link to an image the filters hide still opens
        cfg = art.settings(p)
        if view not in ("make", "drafts", "batches"):
            view = "make" if form or not by_id else "drafts"
        mine, shipped, problem = artmake.examples(p)
        source = by_id.get(form)
        return pages.TemplateResponse(request, "art.html", {
            "view": view, "batches": batches, "new": view == "batches" and bool(new), "kinds": artmake.KINDS, "looks": artmake.LOOKS, "sizes": artmake.SIZES, "max_refs": art.MAX_REFS,
            "examples": [(e, True) for e in mine] + [(e, False) for e in shipped], "problem": problem, "samples": gallery.samples(every) if view != "drafts" else {},
            "group": group, "categories": assetformat.categories(p.settings), "series": sorted({s.series for s in known}),
            "people": sorted(d.name for d in (p.path("assets") / "characters").glob("*") if d.is_dir()),
            "known": [(s.ref, s.slug, s.title) for s in known], "groups": gallery.grouped(groups, group, {s.slug: s.title for s in known}), "listed": listed if view == "drafts" else [], "total": len(by_id), "found": len(items), "cfg": cfg, "models": art.MODELS,
            "counts": {r: sum(gallery.shown(i, r) for i in items) for r in ("", "none", *gallery.MARKS)},
            "f": {"q": q, "style": style, "kind": kind, "short": short, "day": day, "review": review}, "form": form if source else "", "values": artmake.values_of(cfg, source[0], source[1].seed) if source else artmake.values_of(cfg),
            "styles": sorted({run.model for run in every} | set(art.MODELS)), "days": sorted({run.day for run in every}, reverse=True),
            "linked": sorted({run.short for run in every if run.short})})

    @app.post("/art/mark")
    async def art_mark(request: Request):
        """Quick and separate from the actions, so drafts can be reviewed while the GPU works."""
        form = {k: str(v) for k, v in (await request.form()).items()}
        try:
            report = await run_in_threadpool(gallery.set_mark, project(), form.get("run", ""), form.get("image", ""), form.get("mark", ""))
        except (OSError, *ERRORS) as exc:
            return {"ok": False, "text": str(exc)}
        return {"ok": report.ok, "text": report.text()}

    @app.post("/art/copy")
    async def art_copy(request: Request):
        return await run_action(request, "copy draft", lambda p, form: gallery.copy_draft(
            p, form.get("image", ""), form.get("short", ""), form.get("name", "")))

    @app.post("/art/example")
    async def art_example(request: Request):
        return await run_action(request, "save example", lambda p, form: artmake.save_example(p, form.get("image", ""), form.get("kind", "")))

    @app.post("/art/asset")
    async def art_asset(request: Request):
        return await run_action(request, "copy to assets", lambda p, form: gallery.copy_to_assets(
            p, form.get("image", ""), form.get("kind", ""), form.get("category", ""), form.get("name", "")))

    @app.get("/art/asset-path")
    def art_asset_path(kind: str = "", category: str = "", name: str = ""):
        path, bad = gallery.asset_path(project(), kind, category, name)
        return {"path": path, "problems": bad}

    @app.get("/art/preview")
    def art_preview(request: Request):
        return artmake.preview(art.settings(project()), dict(request.query_params))

    @app.get("/art/pictures")
    def art_pictures(q: str = ""):
        return artmake.pictures(project(), q)

    @app.get("/art/picture")
    def art_picture(name: str):
        found = artmake.picture(project(), name)
        if found is None:
            raise HTTPException(404, "no such picture")
        out = io.BytesIO()
        found.save(out, format="PNG")
        return Response(out.getvalue(), media_type="image/png", headers={"Cache-Control": "no-cache"})

    def callback(request: Request, name: str) -> str:
        """Where the platform sends the browser back: this page's own address, which the Google client or Meta app must list."""
        host = request.headers.get("host", "").lower()
        if name == "facebook" and host_name(host) == "127.0.0.1":      # the only http name Meta takes, and only before the app is Live
            host = host.replace("127.0.0.1", "localhost", 1)
        return f"{'http' if host_name(host) in LOCAL_HOSTS else 'https'}://{host.removesuffix(':443')}/connections/{name}/callback"

    @app.get("/connections")
    def connections_page(request: Request):
        said = dict(signed)
        signed.clear()
        return pages.TemplateResponse(request, "connections.html", {
            "c": youtube.connection(project()), "callback": callback(request, "youtube"), "said": said,
            "fb": facebook.connection(project()), "fb_callback": callback(request, "facebook"),
            "tt": tiktok_connection(project()), "tt_callback": callback(request, "tiktok"),
            "choices": [(p["id"], p["name"]) for p in facebook.choices()]})

    platforms = {"youtube": youtube, "facebook": facebook, "tiktok": tiktok}

    def platform(name: str):
        if name not in platforms or (name == "tiktok" and not tiktok_connection(project())):
            raise HTTPException(404, "unknown platform")
        return platforms[name]

    def signing(name: str, step: Callable[[], str]) -> RedirectResponse:
        """Runs one step of a sign-in and shows its text once. The redirect keeps a code out of the address bar."""
        try:
            signed.update(name=name, ok=True, text=step())
        except ERRORS as exc:
            signed.update(name=name, ok=False, text=str(exc))
        return RedirectResponse("/connections", status_code=303)

    @app.post("/connections/{name}/connect")
    def connect(request: Request, name: str):
        service = platform(name)
        try:
            return RedirectResponse(service.begin(project(), callback(request, name)), status_code=303)
        except ERRORS as exc:
            signed.update(name=name, ok=False, text=str(exc))
            return RedirectResponse("/connections", status_code=303)

    @app.get("/connections/{name}/callback")
    def connected(name: str, state: str = "", code: str = "", error: str = ""):
        service = platform(name)
        return signing(name, lambda: service.finish(project(), state, code, error))

    @app.post("/connections/facebook/page")
    async def pick_page(request: Request):
        page_id = str((await request.form()).get("page", ""))
        return await run_in_threadpool(signing, "facebook", lambda: facebook.pick(project(), page_id))

    @app.post("/connections/{name}/disconnect")
    async def disconnect(request: Request, name: str):
        service = platform(name)
        return await run_action(request, f"disconnect {name}", lambda p, form: service.disconnect(p))

    @app.get("/schedule")
    def schedule_page(request: Request):
        p, problem, found = project(), "", None
        try:
            if not sheet.enabled(p):
                raise sheet.SheetError("[sheet] id is not set in kpstudio.toml. Steps: docs/n8n.md in the studio.")
            found = schedule.page(p)
        except ERRORS as exc:
            problem = str(exc)
        return pages.TemplateResponse(request, "schedule.html", {
            "page": found, "problem": problem, "platforms": posting.PLATFORMS, "sheet_link": sheet.link(p) if sheet.enabled(p) else ""})

    @app.post("/schedule/{name}")
    async def schedule_action(request: Request, name: str):
        if name not in schedule.ACTIONS or not sheet.enabled(project()):
            raise HTTPException(404, f"unknown action '{name}'")
        return await run_action(request, f"schedule {name}", schedule.ACTIONS[name])

    @app.get("/series")
    def series_list(request: Request):
        p = project()
        listed = []
        for s in series.series_notes(p):
            eps = series.episodes(p, s)
            listed.append((s, eps, series.warnings(p, s, eps)))
        return pages.TemplateResponse(request, "series.html", {"o": None, "listed": listed})

    @app.get("/series/{name}")
    def series_page(request: Request, name: str):
        p = project()
        try:
            o = series.overview(p, name)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc
        return pages.TemplateResponse(request, "series.html", {
            "o": o, "rows": [series.row(p, e) for e in o.episodes], "note": make.rel(p, o.series.note),
            "weekday": series.weekday, "trailer_warnings": [w for w in o.warnings if w.startswith("trailer")]})

    @app.get("/assets")
    def assets_page(request: Request, open: str = ""):
        p = project()
        f, today, problem = assetview.Filters.from_query(request.url.query), board.today_of(p), ""
        try:
            files = assets.listing(p)
        except assets.CatalogError as exc:         # the pictures still show, without their tags
            problem, files = str(exc), assets.listing(p, tagged=False)
        every = assetview.tiles(files)
        found, quick = assetview.apply(every, f, today), assetview.quick(every, f, today)
        listed = found + [t for t in every if t not in found and open in {a.path for a in t.frames}]      # a link to one the filters hide still opens
        sections: dict[tuple[str, str], list] = {}
        for t in listed:
            sections.setdefault((t.first.group, t.first.folder), []).append(t)
        join = "&" if f.active else "?"
        return pages.TemplateResponse(request, "assets.html", {
            "f": f, "sections": sections, "total": len(every), "shown": len(found), "problem": problem, "has_reference": any(t.first.group == "reference" for t in every),
            "quick": quick, "shown_quick": {(c.name, c.value) for c in quick}, "active": assetview.active(f), "groups": assetview.groups(every, f, assetformat.categories(p.settings)),
            "link": lambda path: f"{assetview.address(f)}{join}{urlencode({'open': path})}", "tag_link": lambda tag: assetview.address(replace(f, tag=(tag,))),
            "sources": assets.SOURCES, "known": {f"{s.series}/{s.slug}" for s in shorts.all_shorts(p)}})

    @app.post("/assets/tags")
    async def assets_tags(request: Request):
        return await run_action(request, "save tags", lambda p, form: assets.set_entry(
            p, form.get("path", ""), form.get("tags", ""), form.get("source", ""), form.get("credit", "")))

    @app.get("/assets/file/{path:path}")
    def assets_file(path: str):
        found = assets.file(project(), path)
        if found is None:
            raise HTTPException(404, "no such asset")
        return FileResponse(found, media_type=assets.TYPES[found.suffix.lower()], headers={"Cache-Control": "no-cache"})

    @app.get("/art/media/{run}/{name}")
    def art_media(run: str, name: str):
        path = art.run_file(project(), run, name)
        if path is None:
            raise HTTPException(404, "no such image")
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-cache"})

    @app.post("/art/new")
    async def art_new(request: Request):
        return await run_action(request, "new art", artmake.generate)

    @app.post("/art/save-batch")
    async def art_save_batch(request: Request):
        return await run_action(request, "save batch", artmake.save_batch)

    @app.post("/art/batch")
    async def art_batch(request: Request):
        return await run_action(request, "art batch", lambda p, form: art.gen_batch(
            p, form.get("batch", ""), form.get("dry_run") == "on"))

    def copy_results() -> None:
        """Every hour, from its own thread. It waits for a running action, so the two never write one note at the same time."""
        with busy:
            job.update(running="check n8n", stage="", platform="", since=time.monotonic())
            try:
                schedule.copy_results(project())
            finally:
                job.update(running="")
    app.state.copy_results = copy_results
    return app


def serve(root: Path, port: int, open_browser: bool = False) -> None:
    import webbrowser

    import uvicorn

    app = create_app(root)
    # only on the VM: two computers writing the same notes would clash in git
    schedule.keep_backed_up(root, app.state.copy_results if access()[0] else None)
    url = f"http://127.0.0.1:{port}/"
    print(f"Kwentong Pixel Studio on {url} (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
