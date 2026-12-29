"""Facebook: sign in, pick a Page, and upload a short's exported MP4 to it as a Reel, a draft or a scheduled one.

Sign-in: begin() gives Facebook's address, with a state value that works once and for ten minutes; finish() trades the
code for a user token and lists the owner's Pages. That list stays in memory for ten minutes. Only the picked Page's
token is stored; it has no end date, but Facebook can end it, which shows as error 190.

Upload: start, send the bytes, finish. An unfinished upload keeps its video id, so pressing Upload again goes on with
the same Reel instead of making a second one. A Reel is never sent as published: with a planned_date 30 minutes to 29
days ahead Facebook posts it at the note's planned_time, else [youtube] publish_time; otherwise it is a draft. The note's facebook_date and
facebook_time, when set, replace the planned ones here. Check Facebook reads a Reel back and changes nothing there.
Facebook allows 30 Reels per Page in 24 hours; the count is kept per computer, beside the sign-in.
Every Reel is a copy with 48 kHz stereo sound, silent or not: Facebook asks for that and does not say whether a video
without an audio track is accepted. The exported MP4 is never changed.
https://developers.facebook.com/documentation/video-api/guides/reels-publishing
https://developers.facebook.com/documentation/facebook-login/guides/advanced/manual-flow
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets as random
import subprocess
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, tzinfo
from functools import lru_cache
from pathlib import Path

from kpstudio import encode, gitops, posting, shorts, vault
from kpstudio.config import Project
from kpstudio.make import Report, rel
from kpstudio.upload import UploadError, secrets, sound, youtube
from kpstudio.upload.youtube import STATE_S, TRIES, Connection, Reply, send

VERSION = "v27.0"
DIALOG = f"https://www.facebook.com/{VERSION}/dialog/oauth"
GRAPH = f"https://graph.facebook.com/{VERSION}/"
UPLOAD_HOST = "rupload.facebook.com"
SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts")
CLIENT = ("FACEBOOK_APP_ID", "FACEBOOK_APP_SECRET")
DEFAULTS = {"enabled": True, "config_id": "", "check_s": 120}
NAME, SENT = "facebook", "facebook-sent"        # entries in tokens.json
SECONDS, SMALLEST, RATES = (3, 90), (540, 960), (24, 60)
FARTHEST = timedelta(days=29)
NEAREST = timedelta(minutes=10)
LIMIT, WINDOW = 30, timedelta(hours=24)
CONNECT = "Connect Facebook first, on the Connections page"
RECONNECT = "Reconnect Facebook: the sign-in has ended. Use the Connections page"
REMOVE = "facebook.com/settings?tab=business_tools"

_states: dict[str, tuple[str, float]] = {}      # state -> (redirect address, end)
_choice: dict = {}                              # the Pages to pick from: pages, end


def settings(project: Project) -> dict:
    return {**DEFAULTS, **project.settings.get("facebook", {})}


def says(reply: Reply) -> str:
    """Facebook's own reason in a few words. It can quote a token, so long codes are cut out."""
    data = reply.json()
    error, debug = data.get("error"), data.get("debug_info")
    text = (error.get("error_user_msg") or error.get("message")) if isinstance(error, dict) else debug.get("message") if isinstance(debug, dict) else ""
    return re.sub(r"[\w|-]{40,}", "...", str(text or f"HTTP {reply.status}"))[:300]


def ended(reply: Reply) -> bool:
    error = reply.json().get("error")
    return reply.status == 401 or (isinstance(error, dict) and error.get("code") == 190)


def ask(method: str, path: str, values: dict[str, str]) -> Reply:
    query = urllib.parse.urlencode(values)
    try:
        if method == "GET":
            return send("GET", f"{GRAPH}{path}?{query}", {})
        return send(method, GRAPH + path, {"Content-Type": "application/x-www-form-urlencoded"}, query.encode())
    except OSError:
        raise UploadError("Facebook did not answer; check the internet connection and try again") from None


# ---- sign-in

def choices() -> list[dict[str, str]]:
    """The Pages to pick from after a sign-in: id, name, token."""
    if _choice.get("end", 0.0) < time.monotonic():
        _choice.clear()
    return _choice.get("pages", [])


def connection(project: Project) -> Connection:
    """What the pages show: setup (no app ID), off, on, ended or error. Reads files only."""
    try:
        data = secrets.load(project, NAME)
    except secrets.SecretsError as exc:
        return Connection("error", f"Reconnect Facebook: {exc}.")
    try:
        secrets.client(project, CLIENT)
    except UploadError:
        return Connection("setup", f"The Meta app's ID and secret are not in {secrets.folder(project) / secrets.ENV} yet. See docs/facebook.md.")
    if not data:
        return Connection("off", "Not connected.")
    if data.get("ended"):
        return Connection("ended", "Reconnect Facebook: the sign-in ended.")
    return Connection("on", f"Connected to the Page {data['name']}.")


def begin(project: Project, redirect: str) -> str:
    """The Facebook address to open. redirect must be listed in the Meta app, letter for letter."""
    app_id, _ = secrets.client(project, CLIENT)
    secrets.prepare(project)
    for old in [s for s, (_, end) in _states.items() if end < time.monotonic()]:
        _states.pop(old, None)
    state = random.token_urlsafe(32)
    _states[state] = (redirect, time.monotonic() + STATE_S)
    config = str(settings(project)["config_id"])         # Facebook Login for Business may want one in place of scope
    return DIALOG + "?" + urllib.parse.urlencode({
        "client_id": app_id, "redirect_uri": redirect, "response_type": "code", "state": state, "auth_type": "rerequest",
        **({"config_id": config} if config else {"scope": ",".join(SCOPES)})})


def token_from(project: Project, values: dict[str, str]) -> str:
    app_id, app_secret = secrets.client(project, CLIENT)
    reply = ask("GET", "oauth/access_token", {"client_id": app_id, "client_secret": app_secret, **values})
    token = str(reply.json().get("access_token") or "")
    if reply.status != 200 or not token:
        raise UploadError(f"Facebook refused the sign-in: {says(reply)}")
    return token


def finish(project: Project, state: str, code: str, error: str = "") -> str:
    """Facebook sent the browser back. Checks the state and the permissions, then lists the Pages to pick from."""
    redirect, end = _states.pop(state, ("", 0.0))
    if not redirect or end < time.monotonic():
        raise UploadError("this sign-in link was already used or is too old; press Connect again")
    if error or not code:
        raise UploadError("Facebook was not connected: " + ("you did not allow it" if error == "access_denied" else "Facebook gave no code"))
    short_lived = token_from(project, {"redirect_uri": redirect, "code": code})
    user = token_from(project, {"grant_type": "fb_exchange_token", "fb_exchange_token": short_lived})     # its Page tokens have no end date
    reply = ask("GET", "me/permissions", {"access_token": user})
    given = {p.get("permission") for p in reply.json().get("data", []) if p.get("status") == "granted"}
    if missing := [s for s in SCOPES if s not in given]:
        raise UploadError(f"Facebook was not connected: allow {', '.join(missing)}")
    reply = ask("GET", "me/accounts", {"fields": "id,name,access_token,tasks", "limit": "100", "access_token": user})
    if reply.status != 200:
        raise UploadError(f"Facebook did not list your Pages: {says(reply)}")
    pages = [{"id": str(p["id"]), "name": str(p.get("name", p["id"])), "token": str(p["access_token"])}
             for p in reply.json().get("data", []) if p.get("access_token") and "CREATE_CONTENT" in p.get("tasks", ["CREATE_CONTENT"])]
    if not pages:
        raise UploadError("Facebook listed no Page you can post to; press Connect again and tick your Page")
    _choice.update(pages=pages, end=time.monotonic() + STATE_S)
    return "Signed in. Now choose the Page."


def pick(project: Project, page_id: str) -> str:
    """Keep the chosen Page's token and forget the others."""
    page = next((p for p in choices() if p["id"] == page_id), None)
    if page is None:
        raise UploadError("this list of Pages is too old; press Connect again")
    secrets.save(project, NAME, {**page, "connected_at": youtube.now().timestamp()})
    _choice.clear()
    return connection(project).text


def disconnect(project: Project) -> Report:
    """A Page token cannot take the permission back, so the owner does that at Facebook."""
    _choice.clear()
    secrets.save(project, NAME, None)
    return Report(lines=["Facebook is disconnected; the sign-in is removed from this computer.",
                         f"To take the permission back too, remove the app at {REMOVE}."])


def page_of(project: Project) -> dict:
    data = secrets.load(project, NAME)
    if not data:
        raise UploadError(CONNECT)
    if data.get("ended"):
        raise UploadError(RECONNECT)
    return data


def end_sign_in(project: Project) -> UploadError:
    secrets.save(project, NAME, {**(secrets.load(project, NAME) or {}), "ended": True})
    return UploadError(RECONNECT)


# ---- what is sent

@dataclass(frozen=True)
class Answers:
    """What the Facebook card asks before each upload."""
    ai: bool                                     # Facebook's label: created or edited using AI
    sound: str
    draft: bool = False                          # not scheduled, for example to add a song on Facebook first

    def note(self) -> dict[str, str]:
        return {"facebook_ai": str(self.ai).lower(), "facebook_sound": self.sound}


@dataclass(frozen=True)
class Plan:
    problem: str = ""
    description: str = ""
    when: datetime | None = None                 # Facebook posts it then; None is a draft
    why: str = ""                                # why it is a draft


@dataclass(frozen=True)
class Movie:
    seconds: float
    size: tuple[int, int]
    fps: float
    sound: bool


@lru_cache(maxsize=64)
def measure(movie: Path, mtime_ns: int) -> Movie:
    """mtime_ns: measured again only when the file changes."""
    try:
        done = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,avg_frame_rate:format=duration",
                               "-of", "json", str(movie)], capture_output=True, text=True, timeout=60)
        data = json.loads(done.stdout)
        video = next(s for s in data["streams"] if s["codec_type"] == "video")
        top, _, bottom = video["avg_frame_rate"].partition("/")
        return Movie(float(data["format"]["duration"]), (video["width"], video["height"]), int(top) / int(bottom or 1),
                     any(s["codec_type"] == "audio" for s in data["streams"]))
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, StopIteration, ZeroDivisionError):
        raise UploadError(f"{movie.name} cannot be measured; make the video again") from None


def check_fit(m: Movie) -> None:
    (w, h), (least, most) = m.size, SECONDS
    if not least <= m.seconds <= most:
        raise UploadError(f"the video is {m.seconds:.1f} seconds; a Reel must be {least} to {most}")
    if abs(w * 16 - h * 9) > h * 0.1 or w < SMALLEST[0] or h < SMALLEST[1]:
        raise UploadError(f"the video is {w}x{h}; a Reel must be 9:16 and at least {SMALLEST[0]}x{SMALLEST[1]}")
    if not RATES[0] <= round(m.fps, 2) <= RATES[1]:
        raise UploadError(f"the video has {m.fps:g} frames a second; a Reel must have {RATES[0]} to {RATES[1]}")


def recent(project: Project, page_id: str) -> list[float]:
    """When Reels went to this Page in the last 24 hours, oldest first."""
    since = (youtube.now() - WINDOW).timestamp()
    return sorted(t for t in (secrets.load(project, SENT) or {}).get(page_id, []) if t > since)


def check_limit(project: Project, page_id: str) -> None:
    sent = recent(project, page_id)
    if len(sent) >= LIMIT:
        free = datetime.fromtimestamp(sent[-LIMIT], youtube.zone(youtube.settings(project))) + WINDOW
        raise UploadError(f"{len(sent)} Reels were sent in the last 24 hours and Facebook allows {LIMIT}; try again after {free:%a %d %b, %H:%M}")


def count(project: Project, page_id: str) -> None:
    every = secrets.load(project, SENT) or {}
    secrets.save(project, SENT, {**every, page_id: [*recent(project, page_id), youtube.now().timestamp()]})


def when_keys(note: dict[str, str]) -> tuple[str, str]:
    """Facebook's own date and time, each only when the note has it. The planned time never goes with Facebook's own date."""
    own_day, own_hour = bool(note.get("facebook_date")), bool(note.get("facebook_time"))
    return "facebook_date" if own_day else "planned_date", "facebook_time" if own_day or own_hour else "planned_time"


def publish_at(note: dict[str, str], cfg: dict) -> datetime | None:
    return youtube.publish_at(note, cfg, *when_keys(note))


def plan(project: Project, d: shorts.Details, again: str = "") -> Plan:
    """again: the Reel already on Facebook that the owner chose to upload once more."""
    note = vault.fields(vault.read(d.short.note))
    try:
        if not settings(project)["enabled"]:
            raise UploadError("Facebook uploads are off in kpstudio.toml")
        if note.get("facebook_id") and note["facebook_id"] != again:
            raise UploadError(f"already on Facebook as {note['facebook_id']}; press Upload again for a second copy, or I deleted it on Facebook if it is gone")
        at = posting.state(project, note, NAME)
        if at.name == posting.SKIPPED:
            raise UploadError("you chose not to post this short on Facebook; press Post here after all first")
        if "mp4" not in d.files:
            raise UploadError("no video yet; run Make video")
        if "post" not in d.files:
            raise UploadError("no post.md yet; run Write post")
        parts = youtube.video_text(d.files["post"].read_text(encoding="utf-8", errors="replace"))
        text = f"{parts['title']}\n\n{parts['description']}"       # a Reel shows no title of its own
        check_fit(measure(d.files["mp4"], d.files["mp4"].stat().st_mtime_ns))
        if data := secrets.load(project, NAME):
            check_limit(project, data["id"])
        when = publish_at(note, youtube.settings(project))
    except UploadError as exc:
        return Plan(str(exc))
    if at.public:                                # so a second copy must not post itself
        return Plan("", text, None, "this short is already posted on Facebook")
    if when is None:
        return Plan("", text, None, "the planned date is too close or has passed" if note.get("facebook_date") or note.get("planned_date") else "there is no planned date")
    if when - youtube.now() > FARTHEST:
        return Plan("", text, None, "Facebook schedules at most 29 days ahead")
    return Plan("", text, when)


# ---- upload

def start(page: dict) -> tuple[str, str]:
    """Open an upload; returns the video id and the address the bytes go to."""
    reply = ask("POST", f"{page['id']}/video_reels", {"upload_phase": "start", "access_token": page["token"]})
    if ended(reply):
        raise UploadError(RECONNECT)
    data = reply.json()
    video_id, where = str(data.get("video_id", "")), urllib.parse.urlsplit(str(data.get("upload_url", "")))
    if reply.status != 200:
        raise UploadError(f"Facebook refused the upload: {says(reply)}")
    if not re.fullmatch(r"\d+", video_id) or where.scheme != "https" or where.hostname != UPLOAD_HOST:
        raise UploadError("Facebook gave no upload address; try again")
    return video_id, where.geturl()


def look(page: dict, video_id: str) -> dict:
    """Facebook's status of the video: video_status and one part per phase. {} when it no longer knows the video."""
    reply = ask("GET", video_id, {"fields": "status", "access_token": page["token"]})
    if ended(reply):
        raise UploadError(RECONNECT)
    status = reply.json().get("status")
    return status if reply.status == 200 and isinstance(status, dict) else {}


def phase(status: dict, name: str) -> dict:
    found = status.get(f"{name}_phase")
    return found if isinstance(found, dict) else {}


def has_all(status: dict) -> bool:
    return phase(status, "uploading").get("status") in ("complete", "completed")


def push(page: dict, video_id: str, where: str, movie: Path, size: int, resume: bool) -> None:
    """Send the file. resume, or a break: first find out how much Facebook already has."""
    failed = 0
    while True:
        reply, sent = None, 0
        try:
            if resume:
                status = look(page, video_id)
                if has_all(status):
                    return
                part = phase(status, "uploading")
                sent = int(part.get("bytes_transfered") or part.get("bytes_transferred") or 0)       # Meta's docs spell it the first way
                if sent >= size:
                    return
            with movie.open("rb") as f:          # read in blocks, never whole
                f.seek(sent)
                reply = send("POST", where, {"Authorization": f"OAuth {page['token']}", "offset": str(sent), "file_size": str(size),
                                             "Content-Type": "application/octet-stream", "Content-Length": str(size - sent)}, f, timeout=300)
        except OSError:
            pass
        except UploadError as exc:
            if str(exc) == RECONNECT:
                raise
        if reply and reply.status == 200 and reply.json().get("success"):
            return
        if reply and ended(reply):
            raise UploadError(RECONNECT)
        debug = reply.json().get("debug_info") if reply else None
        again = isinstance(debug, dict) and (debug.get("retriable") or debug.get("type") in ("OffsetInvalidError", "PartialRequestError"))
        if reply and reply.status != 200 and not again and (reply.status < 500 or debug):
            raise UploadError(f"Facebook refused the video: {says(reply)}")
        resume = True
        failed += 1
        if failed >= TRIES:
            raise UploadError("the connection to Facebook keeps breaking; press Upload again later and it continues where it stopped")
        time.sleep(2 ** failed)


def publish(page: dict, video_id: str, p: Plan, ai: bool) -> str:
    """The last step. Returns what the Reel is now: draft or scheduled."""
    when = p.when if p.when and p.when - youtube.now() > NEAREST else None       # a slow upload can use up the time
    state = "scheduled" if when else "draft"
    reply = ask("POST", f"{page['id']}/video_reels", {
        "upload_phase": "finish", "video_id": video_id, "video_state": state.upper(), "description": p.description,
        **({"scheduled_publish_time": str(int(when.timestamp()))} if when else {}), **({"is_ai_generated": "true"} if ai else {}),
        "access_token": page["token"]})
    if ended(reply):
        raise UploadError(RECONNECT)
    if reply.status != 200 or not reply.json().get("success"):
        raise UploadError(f"Facebook did not accept the Reel: {says(reply)}")
    return state


def remember(project: Project, ref: str, pending: dict | None) -> None:
    """Keep the video id of an unfinished upload with the sign-in."""
    data = secrets.load(project, NAME) or {}
    others = {k: v for k, v in data.get("pending", {}).items() if k != ref}
    if data:
        secrets.save(project, NAME, {**data, "pending": {**others, ref: pending} if pending else others})


def wait_for(page: dict, video_id: str, seconds: float) -> tuple[bool, str]:
    """(done, problem) once Facebook has worked on the video, or (False, "") when that takes longer."""
    for _ in range(max(1, int(seconds // 5))):
        time.sleep(5)
        try:
            status = look(page, video_id)
        except UploadError:
            continue                             # the Reel is sent; only the check failed
        work = phase(status, "processing")
        if status.get("video_status") == "error" or work.get("status") == "error" or work.get("error") or work.get("errors"):
            errors = work.get("error") or work.get("errors") or phase(status, "uploading").get("errors") or {}
            first = errors[0] if isinstance(errors, list) and errors else errors
            return False, str(first.get("message", "") if isinstance(first, dict) else first)[:300] or "it gave no reason"
        if status.get("video_status") == "ready" or work.get("status") in ("complete", "completed"):
            return True, ""
    return False, ""


def upload(project: Project, ref: str, stage: Callable[[str], object], answers: Answers, again: str = "") -> Report:
    """The short's exported MP4 to the Page, then facebook_id, facebook_status and facebook_at in its note."""
    d = shorts.details(project, ref)
    p, short, page = plan(project, d, again), d.short, page_of(project)
    if p.problem:
        return Report().fail(f"error: {p.problem}")
    if answers.draft:
        p = replace(p, when=None)
    if answers.sound == "studio":
        movie, about = sound.studio_copy(project, d)
    else:
        movie, about = encode.with_stereo(d.files["mp4"], short.folder / "render" / f"{short.slug}_facebook_silent.mp4", silent=True), ""
    stat = movie.stat()
    print_ = hashlib.sha256(json.dumps([page["id"], movie.name, stat.st_size, stat.st_mtime_ns]).encode()).hexdigest()
    waiting = (page.get("pending") or {}).get(short.ref) or {}
    video_id, before = "", {}
    try:
        if waiting.get("print") == print_:
            before = look(page, waiting["video"])
            if before and before.get("video_status") not in ("error", "expired", "upload_failed"):
                video_id = waiting["video"]
                push(page, video_id, waiting["where"], movie, stat.st_size, resume=True)
        if not video_id:
            video_id, where = start(page)
            waiting = {"video": video_id, "where": where, "print": print_}
            remember(project, short.ref, waiting)
            push(page, video_id, where, movie, stat.st_size, resume=False)
        check_limit(project, page["id"])
        count(project, page["id"])               # before the answer: a Reel whose answer got lost counts too
        done = phase(before, "publishing").get("publish_status") if waiting.get("finishing") else ""
        remember(project, short.ref, {**waiting, "finishing": True})
        try:
            state = publish(page, video_id, p, answers.ai)
        except UploadError as exc:
            if str(exc) == RECONNECT or done not in ("draft", "scheduled"):
                raise
            state = str(done)                    # the last step worked last time and only its answer got lost
    except UploadError as exc:
        if str(exc) == RECONNECT:
            raise end_sign_in(project) from None
        raise
    cfg, note = youtube.settings(project), vault.fields(vault.read(short.note))
    times = {"facebook_publish_at": vault.scalar(f"{p.when:{posting.STAMP}}")} if state == "scheduled" and p.when else posting.cleared(note, "facebook_publish_at")
    at = youtube.now().astimezone(youtube.zone(cfg))
    report = Report(lines=["uploaded to Facebook: " + page["name"],
                           f"Facebook posts it on {p.when:%a %d %b %Y, %H:%M}" if state == "scheduled" and p.when else "it is a draft; publish it in Meta Business Suite"] + ([about] if about else []))
    try:
        vault.set_fields(short.note, {"facebook_id": vault.scalar(video_id), "facebook_status": state, **times, **posting.kept(project, note, NAME),
                                      "facebook_at": vault.scalar(f"{at:%Y-%m-%d %H:%M}"), **answers.note()})
    except (vault.VaultError, OSError) as exc:
        return report.fail(f"error: the note was not updated ({exc}); add facebook_id: {video_id} yourself, or it can be uploaded twice")
    remember(project, short.ref, None)
    report.add(f"note: {rel(project, short.note)}")
    commit = project.settings.get("git", {}).get("commit", True)
    if commit:
        report.add(gitops.commit_paths(project.root, [short.note], f"docs: {short.slug} uploaded to Facebook"))
    stage("Sent. Facebook is working on the video")
    ready, problem = wait_for(page, video_id, float(settings(project)["check_s"]))
    if problem:                                  # the Reel will never show, so the note must not say it is there
        vault.set_fields(short.note, posting.cleared(vault.fields(vault.read(short.note)), *vault.FACEBOOK_FIELDS, "facebook_publish_at"))
        if commit:
            report.add(gitops.commit_paths(project.root, [short.note], f"docs: {short.slug} Facebook upload cleared"))
        return report.fail(f"error: Facebook could not use the video: {problem}. The note is cleared; you can upload again")
    report.add("Facebook has finished the video" if ready else "Facebook is still working on the video; look in Meta Business Suite")
    return report


def forget(project: Project, ref: str, video_id: str) -> Report:
    """The owner deleted the Reel on Facebook: empty the fields, so the short can be uploaded again. Nothing is sent."""
    short = shorts.resolve(project, ref)
    note = vault.fields(vault.read(short.note))
    found = note.get("facebook_id", "")
    if not found or found != video_id:
        return Report().fail("error: the note has another upload now, or none; reload the page")
    try:
        remember(project, short.ref, None)
    except secrets.SecretsError:
        pass
    vault.set_fields(short.note, posting.cleared(note, *vault.FACEBOOK_FIELDS, "facebook_publish_at", "posted_facebook", "facebook_url"))
    report = Report(lines=[f"{rel(project, short.note)}: Facebook upload {found} cleared; the short can be uploaded again"])
    if project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [short.note], f"docs: {short.slug} Facebook upload cleared"))
    return report


# ---- reading a Reel back

def read_back(page: dict, video_id: str) -> dict:
    """What Facebook says about a Reel now. A GET: it changes nothing there."""
    reply = ask("GET", urllib.parse.quote(video_id, safe=""),
                {"fields": "published,scheduled_publish_time,created_time,permalink_url", "access_token": page["token"]})
    if ended(reply):
        raise UploadError(RECONNECT)
    if reply.status != 200 or not isinstance(reply.json().get("published"), bool):
        raise UploadError(f"Facebook did not show the Reel: {says(reply)}")
    return reply.json()


def local(value: object, tz: tzinfo) -> str:
    """Facebook's time, seconds since 1970 or like 2026-12-27T04:00:00+0000, in the studio's time zone; "" when unreadable."""
    try:
        at = datetime.fromtimestamp(int(str(value)), tz) if re.fullmatch(r"\d+", str(value)) else datetime.fromisoformat(str(value)).astimezone(tz)
    except (ValueError, OSError, OverflowError):
        return ""
    return f"{at:{posting.STAMP}}"


def link_of(value: object) -> str:
    """permalink_url comes without the host. An address elsewhere is dropped."""
    url = urllib.parse.urlsplit(urllib.parse.urljoin("https://www.facebook.com/", str(value or "")))
    return url.geturl() if value and url.scheme == "https" and url.hostname in ("www.facebook.com", "facebook.com") else ""


def as_fields(data: dict, tz: tzinfo, now: datetime) -> dict[str, str]:
    """Facebook's answer as note values. A Reel that is not published is scheduled only while its time is ahead."""
    at, url = local(data.get("scheduled_publish_time"), tz), link_of(data.get("permalink_url"))
    found = {**({"facebook_publish_at": at} if at else {}), **({"facebook_url": url} if url else {})}
    if data["published"]:
        return {**found, "posted_facebook": local(data.get("created_time"), tz) or "yes"}
    ahead = bool(at) and datetime.fromisoformat(at).replace(tzinfo=tz) > now
    return {**found, "facebook_status": "scheduled" if ahead else "draft"}


def check(project: Project, ref: str) -> Report:
    """Ask Facebook how the short's Reel is now, and write that in the note."""
    short, page = shorts.resolve(project, ref), page_of(project)
    note = vault.fields(vault.read(short.note))
    if not note.get("facebook_id"):
        return Report().fail("error: the note has no facebook_id, so there is no Reel to check")
    try:
        data = read_back(page, note["facebook_id"])
    except UploadError as exc:
        if str(exc) == RECONNECT:
            raise end_sign_in(project) from None
        raise
    found = as_fields(data, *posting.clock(project))
    if posted := found.get("posted_facebook"):
        what = f"posted on {posting.said(posted)}" if posted != "yes" else "posted"
    elif found["facebook_status"] == "scheduled":
        what = f"scheduled for {posting.said(found['facebook_publish_at'])}"
    else:
        what = "not posted, and its time has passed; look in Meta Business Suite" if found.get("facebook_publish_at") else "a draft; nobody sees it yet"
    report = Report(lines=[f"Facebook says: {what}"])
    changed = posting.save(project, short, {k: vault.scalar(v) for k, v in found.items()}, f"docs: {short.slug} checked on Facebook", report)
    report.add(f"{rel(project, short.note)}: " + (f"set {', '.join(changed)}" if changed else "unchanged"))
    return report
