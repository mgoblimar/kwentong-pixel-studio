"""YouTube: sign in with Google, and upload a short's exported MP4 as a private or scheduled video.

Sign-in: begin() gives Google's address, with a state value that works once and for ten minutes; finish() trades the
code Google sends back for tokens. The only permission asked for is youtube.upload. A Google app in Testing ends every
sign-in after 7 days ([youtube] sign_in_days), so the connect time is kept and an ended sign-in is told apart early.

Upload: Google's resumable protocol. A broken connection continues from the last byte Google has, also when the owner
presses Upload again later, so one short does not become two videos. A video is never sent as public. With a
planned_date it is private plus publishAt, and YouTube makes it public at the note's planned_time, else [youtube] publish_time.
"Made for kids" is the owner's legal statement: the Upload panel asks every time. Without an answer it is
[youtube] made_for_kids, or made_for_kids in the note, and never assumed.

Thumbnail: thumbnail.png or .jpg in the short's folder. Google applies it to a Short only once the video is processed,
and youtube.upload may not ask whether that is so; hence the wait, and a button to send it again.
https://developers.google.com/youtube/data/reference/rest/v3/thumbnails/set
https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol
"""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import secrets as random
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from datetime import time as clock
from pathlib import Path
from typing import IO

from PIL import Image

from kpstudio import encode, gitops, post, posting, shorts, vault
from kpstudio.config import Project
from kpstudio.make import Report, rel
from kpstudio.upload import UploadError, secrets, sound

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
VIDEOS = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
THUMBNAILS = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set?uploadType=media&videoId="
SCOPE = "https://www.googleapis.com/auth/youtube.upload"
DEFAULTS = {"enabled": True, "sign_in_days": 7, "publish_time": "18:00", "utc_offset": "+08:00", "thumbnail_wait_s": 120}
NAME = "youtube"                       # the entry in tokens.json
STATE_S = 600
TITLE_MAX, TEXT_MAX, TAGS_MAX = 100, 5000, 500
LEAD = timedelta(minutes=30)           # YouTube publishes at once when publishAt has passed, so a near one is not sent
THUMBNAIL_FILES = {"thumbnail.png": "image/png", "thumbnail.jpg": "image/jpeg"}
THUMBNAIL_MB = 50
TRIES = 6                              # failures in a row before the upload stops
CONNECT = "Connect YouTube first, on the Connections page"
RECONNECT = "Reconnect YouTube: the sign-in has ended. Use the Connections page"

_states: dict[str, tuple[str, float]] = {}      # state -> (redirect address, end); a restart forgets them


class SessionGone(Exception):
    """Google no longer knows this upload; it starts over."""


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]                      # lower-case names
    body: bytes = field(repr=False)              # may hold tokens

    def json(self) -> dict:
        try:
            data = json.loads(self.body)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None      # tokens go only to the address asked for


def send(method: str, url: str, headers: dict[str, str], body: bytes | IO[bytes] | None = None, timeout: float = 60) -> Reply:
    """The one place that reaches Google, Facebook and TikTok; the tests replace it. Raises OSError when there is no answer."""
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as r:
            return Reply(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
    except urllib.error.HTTPError as exc:        # also 308, which here means "go on"
        with exc:
            return Reply(exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read())
    except http.client.HTTPException as exc:
        raise OSError(type(exc).__name__) from None


def now() -> datetime:
    return datetime.now(UTC)


def settings(project: Project) -> dict:
    return {**DEFAULTS, **project.settings.get("youtube", {})}


def zone(cfg: dict) -> tzinfo:
    try:
        found = datetime.strptime(str(cfg["utc_offset"]), "%z").tzinfo
    except ValueError:
        found = None
    if found is None:
        raise UploadError("[youtube] utc_offset in kpstudio.toml must look like +08:00")
    return found


def says(reply: Reply) -> str:
    """Google's own reason in a few words."""
    data = reply.json()
    error = data.get("error")
    text = error.get("message") if isinstance(error, dict) else data.get("error_description") or error
    return re.sub(r"<[^>]*>", "", str(text or f"HTTP {reply.status}"))[:300]


# ---- sign-in

@dataclass(frozen=True)
class Connection:
    state: str                    # setup (no client ID), off, on, soon (ends within a day), ended, error
    text: str
    ends: datetime | None = None


def ends_at(data: dict, cfg: dict) -> datetime | None:
    days = float(cfg["sign_in_days"])            # 0 once the Google app is published
    return datetime.fromtimestamp(data["connected_at"], zone(cfg)) + timedelta(days=days) if days else None


def connection(project: Project) -> Connection:
    """What the pages show. Reads files only, and never raises for a missing or ended sign-in."""
    try:
        cfg = settings(project)
        try:
            data = secrets.load(project, NAME)
        except secrets.SecretsError as exc:
            return Connection("error", f"Reconnect YouTube: {exc}.")
        try:
            secrets.client(project)
        except secrets.SecretsError as exc:
            return Connection("setup", f"{exc}. See docs/youtube.md.")
        if not data:
            return Connection("off", "Not connected.")
        ends = ends_at(data, cfg)
        if data.get("ended") or (ends and ends <= now()):
            on = f" on {ends:%a %d %b %Y, %H:%M}" if ends and ends <= now() else ""      # Google can also end it early
            return Connection("ended", f"Reconnect YouTube: the sign-in ended{on}.", ends)
        if ends is None:
            return Connection("on", "Connected.")
        when = f"{ends:%a %d %b %Y, %H:%M}"
        if ends - now() <= timedelta(days=1):
            return Connection("soon", f"The YouTube sign-in ends within a day, on {when}. Reconnect YouTube to keep uploading.", ends)
        return Connection("on", f"Connected. The sign-in ends on {when}.", ends)
    except UploadError as exc:
        return Connection("error", f"{exc}.")


def begin(project: Project, redirect: str) -> str:
    """The Google address to open. redirect must be listed in the Google client, letter for letter."""
    client_id, _ = secrets.client(project)
    secrets.prepare(project)                     # a folder that cannot be used shows up before Google does
    for old in [s for s, (_, end) in _states.items() if end < time.monotonic()]:
        _states.pop(old, None)
    state = random.token_urlsafe(32)
    _states[state] = (redirect, time.monotonic() + STATE_S)
    return AUTH + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE, "state": state,
        "access_type": "offline", "prompt": "consent"})      # consent: Google gives a new refresh token each time


def ask_token(project: Project, values: dict[str, str]) -> Reply:
    client_id, client_secret = secrets.client(project)
    body = urllib.parse.urlencode({**values, "client_id": client_id, "client_secret": client_secret}).encode()
    try:
        return send("POST", TOKEN, {"Content-Type": "application/x-www-form-urlencoded"}, body)
    except OSError:
        raise UploadError("Google did not answer; check the internet connection and try again") from None


def finish(project: Project, state: str, code: str, error: str = "") -> str:
    """Google sent the browser back. Checks the state, stores the tokens, returns the text to show."""
    redirect, end = _states.pop(state, ("", 0.0))
    if not redirect or end < time.monotonic():
        raise UploadError("this sign-in link was already used or is too old; press Connect again")
    if error or not code:
        raise UploadError("YouTube was not connected: " + ("you did not allow it" if error == "access_denied" else "Google gave no code"))
    reply = ask_token(project, {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect})
    data = reply.json()
    if reply.status != 200:
        raise UploadError(f"Google refused the sign-in: {says(reply)}")
    if SCOPE not in str(data.get("scope", "")).split():
        raise UploadError("YouTube was not connected: tick the box that lets the app upload videos")
    if not data.get("refresh_token") or not data.get("access_token"):
        raise UploadError("Google gave no lasting sign-in; press Connect again")
    at = now().timestamp()
    secrets.save(project, NAME, {"refresh_token": data["refresh_token"], "access_token": data["access_token"],
                                 "access_ends": at + float(data.get("expires_in", 0)), "connected_at": at})
    return connection(project).text


def disconnect(project: Project) -> Report:
    """Take the permission back at Google, then forget the tokens. They are forgotten even if Google does not answer."""
    try:
        data = secrets.load(project, NAME)
    except secrets.SecretsError:
        data = {}                                # unreadable, so it can only be removed here
    told = data is None
    if data:
        try:
            body = urllib.parse.urlencode({"token": data["refresh_token"]}).encode()
            reply = send("POST", REVOKE, {"Content-Type": "application/x-www-form-urlencoded"}, body)
            told = reply.status == 200 or reply.json().get("error") == "invalid_token"      # already ended
        except OSError:
            pass
    secrets.save(project, NAME, None)
    report = Report(lines=["YouTube is disconnected; the sign-in is removed from this computer."])
    if not told:
        report.add("Google was not told. Remove the app yourself at myaccount.google.com/connections.")
    return report


def access_token(project: Project) -> str:
    data = secrets.load(project, NAME)
    if not data:
        raise UploadError(CONNECT)
    if connection(project).state == "ended":
        raise UploadError(RECONNECT)
    if data["access_ends"] - now().timestamp() > 300:
        return data["access_token"]
    reply = ask_token(project, {"grant_type": "refresh_token", "refresh_token": data["refresh_token"]})
    fresh = reply.json()
    if fresh.get("error") == "invalid_grant":
        secrets.save(project, NAME, {**data, "ended": True})
        raise UploadError(RECONNECT)
    if reply.status != 200 or not fresh.get("access_token"):
        raise UploadError(f"Google refused the sign-in: {says(reply)}")
    secrets.save(project, NAME, {**data, "access_token": fresh["access_token"],
                                 "access_ends": now().timestamp() + float(fresh.get("expires_in", 0))})
    return fresh["access_token"]


# ---- what is sent

SOUNDS = ("silent", "studio")                    # no audio track, or the levelled copy of sound.py


@dataclass(frozen=True)
class Answers:
    """What the Upload panel asks before each upload."""
    kids: bool                                   # made for kids
    ai: bool                                     # YouTube's label for realistic altered or synthetic content
    sound: str

    def note(self) -> dict[str, str]:
        return {"made_for_kids": str(self.kids).lower(), "ai_content": str(self.ai).lower(), "upload_sound": self.sound}


@dataclass(frozen=True)
class Plan:
    problem: str = ""                            # why this short cannot be uploaded now
    body: dict = field(default_factory=dict)     # the video resource
    when: datetime | None = None                 # goes public then; None stays private
    thumbnail: Path | None = None                # None: YouTube picks a frame

    @property
    def title(self) -> str:
        return self.body["snippet"]["title"] if self.body else ""


def clean(text: str, most: int) -> str:
    """YouTube refuses < and > in a title or description."""
    return re.sub(r"[<>]", "", text).strip()[:most].strip()


def video_text(text: str) -> dict:
    """Title, description and tags from post.md. The description ends with the source, the dance credit and the hashtags."""
    found = post.parts(text)
    parts = {k: found.get(k, "") for k in ("Title", "Description", "Source note", "Dance credit", "Hashtags")}
    if missing := [k for k in ("Title", "Description") if not clean(parts[k], TITLE_MAX)]:
        raise UploadError(f"post.md has no {' or '.join(missing).lower()}")
    if todo := [k for k, v in parts.items() if "TODO" in v]:
        raise UploadError(f"post.md still says TODO in: {', '.join(todo)}")
    source = "" if parts["Source note"].lower().startswith("not needed") else parts["Source note"]
    credit = parts["Dance credit"]
    lines = [parts["Description"], source and f"Source: {source}", credit and credit[0].upper() + credit[1:], parts["Hashtags"]]
    tags: list[str] = []
    for tag in re.findall(r"#([^\s#<>,]+)", parts["Hashtags"]):
        if len(",".join([*tags, tag])) <= TAGS_MAX:
            tags.append(tag)
    return {"title": clean(parts["Title"], TITLE_MAX), "description": clean("\n\n".join(x for x in lines if x), TEXT_MAX), "tags": tags}


def planned_at(note: dict[str, str], cfg: dict, day_key: str = "planned_date", hour_key: str = "planned_time") -> datetime | None:
    """planned_date at planned_time, else at the usual time; None without a date. It can be in the past."""
    planned, hour = note.get(day_key, ""), note.get(hour_key, "")
    if not planned:
        return None
    try:
        day = date.fromisoformat(planned)
    except ValueError:
        raise UploadError(f"{day_key} '{planned}' is not YYYY-MM-DD") from None
    try:
        at = clock.fromisoformat(hour or str(cfg["publish_time"]))
    except ValueError:
        if hour:
            raise UploadError(f"{hour_key} '{hour}' must look like 18:00") from None
        raise UploadError("[youtube] publish_time in kpstudio.toml must look like 18:00") from None
    return datetime.combine(day, at, zone(cfg))


def publish_at(note: dict[str, str], cfg: dict, day_key: str = "planned_date", hour_key: str = "planned_time") -> datetime | None:
    """planned_at, only when it is safely ahead."""
    when = planned_at(note, cfg, day_key, hour_key)
    return when if when and when - now() > LEAD else None


def made_for_kids(note: dict[str, str], cfg: dict) -> bool:
    given = note.get("made_for_kids") or cfg.get("made_for_kids", "")
    answer = {"true": True, "yes": True, "false": False, "no": False}.get(str(given).lower())
    if answer is None:
        raise UploadError("say whether the videos are made for kids: made_for_kids = true or false under [youtube] in kpstudio.toml")
    return answer


def thumbnail(folder: Path) -> Path | None:
    """The owner's own picture, checked before anything is uploaded; None without one."""
    path = next((folder / n for n in THUMBNAIL_FILES if (folder / n).is_file()), None)
    if path is None:
        return None
    try:
        with Image.open(path) as im:
            (w, h), kind = im.size, Image.MIME.get(im.format or "")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise UploadError(f"{path.name} cannot be opened as a picture") from None
    if kind != THUMBNAIL_FILES[path.name]:
        raise UploadError(f"{path.name} is not really a {path.suffix[1:]} file; export it again")
    if h < 640 or abs(w * 16 - h * 9) > h * 0.2:
        raise UploadError(f"{path.name} is {w}x{h}; it must be 9:16 and at least 640 high, for example 1080x1920")
    if path.stat().st_size > THUMBNAIL_MB * 1024 * 1024:
        raise UploadError(f"{path.name} is over {THUMBNAIL_MB} MB")
    return path


def plan(project: Project, d: shorts.Details, answers: Answers | None = None, again: str = "") -> Plan:
    """again: the video already on YouTube that the owner chose to upload once more."""
    cfg = settings(project)
    note = vault.fields(vault.read(d.short.note))
    try:
        if not cfg["enabled"]:
            raise UploadError("uploads are off in kpstudio.toml")
        if note.get("youtube_id") and note["youtube_id"] != again:
            raise UploadError(f"already on YouTube as {note['youtube_id']}; press Upload again for a second copy, or I deleted it on YouTube if it is gone")
        at = posting.state(project, note, NAME)
        if at.name == posting.SKIPPED:
            raise UploadError("you chose not to post this short on YouTube; press Post here after all first")
        if "mp4" not in d.files:
            raise UploadError("no video yet; run Make video")
        if "post" not in d.files:
            raise UploadError("no post.md yet; run Write post")
        snippet = video_text(d.files["post"].read_text(encoding="utf-8", errors="replace"))
        # posted on YouTube means public already, so a second copy must not go public by itself
        when = None if at.public else publish_at(note, cfg)
        kids, picture = answers.kids if answers else made_for_kids(note, cfg), thumbnail(d.short.folder)
    except UploadError as exc:
        return Plan(str(exc))
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": kids}
    if answers:
        status["containsSyntheticMedia"] = answers.ai
    if when:
        status["publishAt"] = when.isoformat()
    return Plan("", {"snippet": snippet, "status": status}, when, picture)


# ---- upload

def start(project: Project, body: dict, size: int) -> str:
    """Open an upload at Google; returns the address the bytes go to."""
    raw = json.dumps(body, ensure_ascii=False).encode()
    try:
        reply = send("POST", VIDEOS, {"Authorization": f"Bearer {access_token(project)}", "Content-Type": "application/json; charset=UTF-8",
                                      "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"}, raw)
    except OSError:
        raise UploadError("YouTube did not answer; check the internet connection and try again") from None
    if reply.status == 401 and "youtubeSignupRequired" not in reply.body.decode(errors="replace"):
        raise UploadError(RECONNECT)
    if reply.status != 200:
        raise UploadError(f"YouTube refused the upload: {says(reply)}")
    session = reply.headers.get("location", "")
    where = urllib.parse.urlsplit(session)
    if where.scheme != "https" or not (where.hostname or "").endswith(".googleapis.com"):
        raise UploadError("YouTube gave no upload address; try again")
    return session


def push(project: Project, session: str, movie: Path, size: int, ask: bool) -> dict:
    """Send the file and return the new video. ask: first find out how much Google already has."""
    sent, failed = 0, 0
    while True:
        headers = {"Authorization": f"Bearer {access_token(project)}", "Content-Type": "video/mp4"}
        reply = None
        try:
            if ask:
                reply = send("PUT", session, {**headers, "Content-Length": "0", "Content-Range": f"bytes */{size}"}, b"")
            else:
                with movie.open("rb") as f:      # read in blocks, never whole
                    f.seek(sent)
                    reply = send("PUT", session, {**headers, "Content-Length": str(size - sent),
                                                  "Content-Range": f"bytes {sent}-{size - 1}/{size}"}, f, timeout=300)
        except OSError:
            pass
        if reply and reply.status in (200, 201):
            return reply.json()
        if reply and reply.status in (404, 410):
            raise SessionGone
        if reply and reply.status == 401:
            raise UploadError(RECONNECT)
        if reply and reply.status != 308 and reply.status < 500:
            raise UploadError(f"YouTube refused the upload: {says(reply)}")
        if reply and reply.status == 308:
            got = re.fullmatch(r"bytes=0-(\d+)", reply.headers.get("range", ""))
            has = int(got.group(1)) + 1 if got else 0
            moved, asked = has > sent, ask
            sent, ask = has, has >= size         # all bytes there but no video yet: ask again
            if moved:
                failed = 0
                continue
            if asked and not ask:                # the answer to a question is not a failure
                continue
        else:
            ask = True
        failed += 1
        if failed >= TRIES:
            raise UploadError("the connection to YouTube keeps breaking; press Upload again later and it continues where it stopped")
        time.sleep(2 ** failed)


def remember(project: Project, ref: str, pending: dict | None) -> None:
    """Keep the address of an unfinished upload with the sign-in; it is as good as a key, so it is encrypted too."""
    data = secrets.load(project, NAME) or {}
    others = {k: v for k, v in data.get("pending", {}).items() if k != ref}
    secrets.save(project, NAME, {**data, "pending": {**others, ref: pending} if pending else others})


def send_thumbnail(project: Project, video_id: str, path: Path) -> None:
    try:
        with path.open("rb") as f:
            reply = send("POST", THUMBNAILS + urllib.parse.quote(video_id, safe=""),
                         {"Authorization": f"Bearer {access_token(project)}", "Content-Type": THUMBNAIL_FILES[path.name],
                          "Content-Length": str(path.stat().st_size)}, f, timeout=300)
    except OSError:
        raise UploadError("YouTube did not answer") from None
    if reply.status == 401:
        raise UploadError(RECONNECT)
    if reply.status != 200:
        raise UploadError(says(reply))


def set_thumbnail(project: Project, ref: str) -> Report:
    """Send the short's thumbnail to the video its note names."""
    short = shorts.resolve(project, ref)
    video_id, path = vault.fields(vault.read(short.note)).get("youtube_id", ""), thumbnail(short.folder)
    if not video_id:
        return Report().fail("error: not on YouTube yet; press Upload first")
    if path is None:
        return Report().fail(f"error: no {' or '.join(THUMBNAIL_FILES)} in {rel(project, short.folder)}")
    try:
        send_thumbnail(project, video_id, path)
    except UploadError as exc:
        return Report().fail(f"error: the thumbnail was not set: {exc}")
    return Report(lines=[f"{path.name} sent to YouTube; it can take a few minutes to show"])


def upload(project: Project, ref: str, stage: Callable[[str], object] = lambda text: None,
           answers: Answers | None = None, again: str = "") -> Report:
    """The short's exported MP4 to YouTube, then youtube_id, youtube_status and uploaded_at in its note, then the thumbnail.
    stage gets a line to show when the video is up and only the thumbnail is left."""
    d = shorts.details(project, ref)
    p, short = plan(project, d, answers, again), d.short
    note = vault.fields(vault.read(short.note))
    if p.problem:
        return Report().fail(f"error: {p.problem}")
    access_token(project)
    movie, about = d.files["mp4"], ""
    if answers and answers.sound == "studio":
        movie, about = sound.studio_copy(project, d)
    elif answers:
        movie = encode.without_sound(movie, short.folder / "render" / f"{short.slug}_silent.mp4")
    stat = movie.stat()
    print_ = hashlib.sha256(json.dumps([p.body, stat.st_size, stat.st_mtime_ns], sort_keys=True).encode()).hexdigest()
    waiting = ((secrets.load(project, NAME) or {}).get("pending") or {}).get(short.ref) or {}
    video: dict = {}
    if waiting.get("print") == print_:           # same video, text and date: go on with it
        try:
            video = push(project, waiting["session"], movie, stat.st_size, ask=True)
        except SessionGone:
            pass
    if not video:
        session = start(project, p.body, stat.st_size)
        remember(project, short.ref, {"session": session, "print": print_})
        try:
            video = push(project, session, movie, stat.st_size, ask=False)
        except SessionGone:
            raise UploadError("YouTube dropped the upload; press Upload again") from None
    found = str(video.get("id", ""))
    if not found:
        raise UploadError("YouTube took the video but gave no id; look in YouTube Studio before uploading again")
    status = "scheduled" if p.when else str(video.get("status", {}).get("privacyStatus", "private"))
    report = Report(lines=[f"uploaded to YouTube: {p.title}",
                           f"it goes public on {p.when:%a %d %b %Y, %H:%M}" if p.when else f"it is {status}",
                           f"https://studio.youtube.com/video/{found}/edit"] + ([about] if about else []))
    at = now().astimezone(zone(settings(project)))
    try:
        times = {"youtube_publish_at": vault.scalar(f"{p.when:{posting.STAMP}}")} if p.when else posting.cleared(note, "youtube_publish_at")
        vault.set_fields(short.note, {"youtube_id": vault.scalar(found), "youtube_status": vault.scalar(status), **times, **posting.kept(project, note, NAME),
                                      "uploaded_at": vault.scalar(f"{at:%Y-%m-%d %H:%M}"), **(answers.note() if answers else {})})
    except (vault.VaultError, OSError) as exc:
        return report.fail(f"error: the note was not updated ({exc}); add youtube_id: {found} yourself, or it can be uploaded twice")
    remember(project, short.ref, None)
    report.add(f"note: {rel(project, short.note)}")
    if project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [short.note], f"docs: {short.slug} uploaded to YouTube"))
    if p.thumbnail:                              # last, so a stop during the wait loses nothing
        stage("Video uploaded, waiting to send the thumbnail")
        time.sleep(float(settings(project)["thumbnail_wait_s"]))
        done = set_thumbnail(project, short.ref)
        report.ok = done.ok
        report.lines += done.lines
        if not done.ok:
            report.add("the video itself is uploaded; press Send thumbnail again on the short's page")
    return report


def forget(project: Project, ref: str, video_id: str) -> Report:
    """The owner deleted the video on YouTube: empty the upload and posted fields, so the short can be uploaded again.
    Nothing is sent to YouTube. video_id is the one the page showed, so an old page cannot clear a newer upload."""
    short = shorts.resolve(project, ref)
    note = vault.fields(vault.read(short.note))
    found = note.get("youtube_id", "")
    if not found or found != video_id:
        return Report().fail("error: the note has another upload now, or none; reload the page")
    try:
        data = secrets.load(project, NAME) or {}
        if short.ref in data.get("pending", {}):         # else the next upload would find the deleted video again
            remember(project, short.ref, None)
    except secrets.SecretsError:
        pass                                             # an unreadable sign-in has nothing to go on with
    vault.set_fields(short.note, posting.cleared(note, *vault.UPLOAD_FIELDS, "youtube_publish_at", "posted_youtube", "youtube_url"))
    report = Report(lines=[f"{rel(project, short.note)}: upload {found} cleared; the short can be uploaded again"])
    if project.settings.get("git", {}).get("commit", True):
        report.add(gitops.commit_paths(project.root, [short.note], f"docs: {short.slug} upload cleared"))
    return report

