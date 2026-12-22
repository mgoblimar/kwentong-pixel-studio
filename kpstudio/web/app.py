"""FastAPI app for the local web page. Pages read the vault and exports; each button calls
the same function as the CLI and returns the same text. One action runs at a time.

Only loopback Host headers are served, and a POST whose Origin is another site is refused,
so a web page elsewhere cannot trigger make or a git commit (or read files via DNS rebinding).
"""

from __future__ import annotations

import io
import logging
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image
from starlette.concurrency import run_in_threadpool

from kpstudio import art, hook, make, shorts, workflow
from kpstudio.art import ArtError
from kpstudio.audio import AudioError
from kpstudio.config import Project, ProjectError, load_project
from kpstudio.encode import EncodeError
from kpstudio.schema import SceneError
from kpstudio.vault import STATUSES, VaultError

ERRORS = (ProjectError, SceneError, AudioError, EncodeError, VaultError, ArtError)
HERE = Path(__file__).parent
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
log = logging.getLogger("kpstudio.web")


def set_status(project: Project, ref: str, form: dict) -> make.Report:
    status = form.get("status", "")
    if status not in STATUSES:
        return make.Report().fail(f"error: status must be one of {', '.join(STATUSES)}")
    return make.set_status(project, ref, status)


def number(form: dict, key: str, default: int) -> int:
    value = form.get(key, "").strip()
    try:
        return int(value) if value else default
    except ValueError:
        raise ArtError(f"{key} must be a whole number") from None


def new_art(project: Project, form: dict) -> make.Report:
    return art.gen_art(project, form.get("prompt", ""), number(form, "count", 0), number(form, "seed", -1),
                       number(form, "grid", 0), form.get("scene") == "on", form.get("model", ""),
                       strength=number(form, "strength", 0), lock_scene=form.get("lock_scene") == "on")


ACTIONS: dict[str, Callable[[Project, str, dict], make.Report]] = {
    "new": lambda p, ref, form: shorts.new_short(p, ref),
    "validate": lambda p, ref, form: make.check(p, ref)[1],
    "frames": lambda p, ref, form: make.frames(p, ref),
    "make": lambda p, ref, form: make.make(p, ref, commit=form.get("commit") == "on",
                                         skip_hook=form.get("skip_hook") == "on"),
    "hook": lambda p, ref, form: hook.check_hook(p, ref),
    "post": lambda p, ref, form: make.write_post(p, ref),
    "golden": lambda p, ref, form: make.save_golden(p, ref),
    "status": set_status,
}


def querystring(values: dict) -> str:
    """'?a=1&b=2' from the values that are set, or ''."""
    query = urlencode({k: v for k, v in values.items() if v})
    return f"?{query}" if query else ""


@lru_cache(maxsize=64)
def still_png(gif: Path, mtime: float) -> bytes:
    """One frame of a preview GIF at its own size, so the board does not decode dozens of animations."""
    with Image.open(gif) as im:
        im.seek(min(getattr(im, "n_frames", 1) - 1, 10))
        out = io.BytesIO()
        im.convert("RGB").save(out, format="PNG")
    return out.getvalue()


def host_name(host: str) -> str:
    """'127.0.0.1:8765' -> '127.0.0.1'; '[::1]:8765' -> '[::1]'."""
    return host.rsplit(":", 1)[0] if host.count(":") == 1 or host.startswith("[") and "]:" in host else host


def create_app(root: Path) -> FastAPI:
    """root is the content project; its kpstudio.toml is re-read on every request."""
    app = FastAPI(title="Kwentong Pixel Studio", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    pages = Jinja2Templates(directory=HERE / "templates")
    pages.env.filters["querystring"] = querystring
    pages.env.globals["assets_version"] = int(max(f.stat().st_mtime for f in (HERE / "static").iterdir()))
    busy = threading.Lock()        # held by the one action in progress
    job: dict = {}                 # what /status shows: running, since, last

    def project() -> Project:
        return load_project(root)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.headers.get("host", "")
        if host_name(host) not in LOCAL_HOSTS:
            return PlainTextResponse("This page is served on localhost only.", status_code=403)
        origin = request.headers.get("origin")
        if request.method != "GET" and origin and origin != f"http://{host}":
            return PlainTextResponse("Cross-site request refused.", status_code=403)
        return await call_next(request)

    def short_or_404(series: str, slug: str) -> shorts.Details:
        try:
            p = project()
            return shorts.details_of(p, shorts.resolve(p, f"{series}/{slug}"), strict=False)
        except ProjectError as exc:
            raise HTTPException(404, str(exc)) from exc

    def draft_counts(p: Project, every: list[shorts.Short]) -> dict[str, int]:
        """Art images per short slug, from the names of the run folders."""
        slugs = [s.slug for s in every]
        counts: dict[str, int] = {}
        for name, images in art.run_sizes(p).items():
            slug = art.run_short(name, slugs)
            counts[slug] = counts.get(slug, 0) + images
        return counts

    @app.get("/")
    def index(request: Request, status: str = "", series: str = "", q: str = ""):
        p = project()
        every = shorts.all_shorts(p)
        drafts, words, columns = draft_counts(p, every), q.lower().split(), {st: [] for st in STATUSES}
        for s in every:
            if (status and s.status != status) or (series and s.series != series):
                continue
            d = shorts.details_of(p, s, strict=False)
            if not all(w in f"{s.title} {s.slug} {d.brief['hook']}".lower() for w in words):
                continue
            gif = d.files.get("gif")
            columns.setdefault(s.status, []).append({"s": s, "hook": d.brief["hook"], "flow": workflow.flow(d, drafts.get(s.slug, 0)),
                                                     "gif": int(gif.stat().st_mtime) if gif else 0})
        return pages.TemplateResponse(request, "index.html", {
            "columns": columns, "shown": sum(map(len, columns.values())), "total": len(every), "status": status, "series": series,
            "q": q, "all_series": sorted({s.series for s in every})})

    @app.get("/short/{series}/{slug}")
    def short_page(request: Request, series: str, slug: str):
        d = short_or_404(series, slug)
        p = project()
        mtime = {k: int(path.stat().st_mtime) for k, path in d.files.items()}
        post = d.files["post"].read_text(encoding="utf-8", errors="replace") if "post" in d.files else ""
        drafts = draft_counts(p, shorts.all_shorts(p)).get(d.short.slug, 0)
        return pages.TemplateResponse(request, "short.html", {
            "d": d, "s": d.short, "mtime": mtime, "post": post, "statuses": STATUSES, "drafts": drafts,
            "flow": workflow.flow(d, drafts), "shots": [shorts.shot_line(shot) for shot in d.scene.shots] if d.scene else [],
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

    async def run_action(request: Request, label: str, fn: Callable[[Project, dict], make.Report]):
        form = {k: str(v) for k, v in (await request.form()).items()}
        if not busy.acquire(blocking=False):
            return JSONResponse({"ok": False, "text": f"busy: {job.get('running', 'an action')} is still running"}, status_code=409)
        job.update(running=label, since=time.monotonic())

        def work() -> dict:   # frees the lock itself, so a closed page cannot free it while the work goes on
            try:
                report = fn(project(), form)
                result = {"ok": report.ok, "text": report.text()}
            except ERRORS as exc:
                result = {"ok": False, "text": f"error: {exc}"}
            except Exception as exc:   # show it on the page too, not only in the server log
                log.exception("%s failed", label)
                result = {"ok": False, "text": f"error: {type(exc).__name__}: {exc} (traceback in the server window)"}
            job.update(running="", last={"name": label, **result})
            busy.release()
            return result

        return await run_in_threadpool(work)

    @app.get("/status")
    def status():
        """The action in progress and the last result, for a page opened or reloaded meanwhile."""
        now = job.get("running", "")
        return {"running": now, "seconds": round(time.monotonic() - job["since"]) if now else 0, "last": job.get("last")}

    @app.post("/action/{series}/{slug}/{name}")
    async def action(request: Request, series: str, slug: str, name: str):
        if name not in ACTIONS:
            raise HTTPException(404, f"unknown action '{name}'")
        ref = f"{series}/{slug}"
        return await run_action(request, f"{name} {ref}", lambda p, form: ACTIONS[name](p, ref, form))

    @app.get("/art")
    def art_page(request: Request):
        p = project()
        cfg = art.settings(p)
        return pages.TemplateResponse(request, "art.html", {
            "runs": art.runs(p), "cfg": cfg, "models": list(art.MODELS), "out": cfg["out"]})

    @app.get("/art/media/{run}/{name}")
    def art_media(run: str, name: str):
        path = art.run_file(project(), run, name)
        if path is None:
            raise HTTPException(404, "no such image")
        return FileResponse(path, media_type="image/png")

    @app.post("/art/new")
    async def art_new(request: Request):
        return await run_action(request, "new art", new_art)

    @app.post("/art/batch")
    async def art_batch(request: Request):
        return await run_action(request, "art batch", lambda p, form: art.gen_batch(
            p, form.get("batch", ""), form.get("dry_run") == "on"))

    return app


def serve(root: Path, port: int, open_browser: bool = False) -> None:
    import webbrowser

    import uvicorn

    url = f"http://127.0.0.1:{port}/"
    print(f"Kwentong Pixel Studio on {url} (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(create_app(root), host="127.0.0.1", port=port, log_level="warning")
