"""TikTok, a try that is off unless [tiktok] enabled = true: sign in, and send a short's exported MP4 to the owner's TikTok
inbox. TikTok then sends a notice, and the owner adds the caption and sound and posts it there. Nothing is ever posted here.

Sign-in: Login Kit with one permission, video.upload. An app that TikTok has not reviewed works only as a sandbox, for the
accounts listed as its target users. A page on this computer signs in the way of a desktop app, which needs PKCE. The access
token lasts 2 hours; each refresh also gives a new refresh token, and the old one stops working.

Upload: init, one PUT with the whole file, then ask for the status until TikTok says SEND_TO_USER_INBOX.
TikTok takes no caption with it, and keeps at most 5 unposted uploads in 24 hours.
https://developers.tiktok.com/doc/content-posting-api-reference-upload-video
https://developers.tiktok.com/doc/add-a-sandbox
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets as random
import time
import urllib.parse
from collections.abc import Callable

from kpstudio import posting, shorts, vault
from kpstudio.config import Project
from kpstudio.make import Report, rel
from kpstudio.upload import UploadError, secrets, youtube
from kpstudio.upload.youtube import STATE_S, Connection, Reply, send

AUTH = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com/v2/"
UPLOAD_HOST = ".tiktokapis.com"
SCOPE = "video.upload"
CLIENT = ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET")
DEFAULTS = {"enabled": False, "check_s": 120}
NAME = "tiktok"                                  # its entry in tokens.json
MOST = 64_000_000                                # bytes in one PUT; a larger file needs parts
CONNECT = "Connect TikTok first, on the Connections page"
RECONNECT = "Reconnect TikTok: the sign-in has ended. Use the Connections page"

_states: dict[str, tuple[str, str, float]] = {}  # state -> (redirect address, PKCE verifier, end)


def settings(project: Project) -> dict:
    return {**DEFAULTS, **project.settings.get("tiktok", {})}


def check_on(project: Project) -> None:
    if settings(project)["enabled"] is not True:
        raise UploadError("TikTok uploads are off in kpstudio.toml")


def code_of(reply: Reply) -> str:
    """TikTok's error code, "" when all is well. The sign-in addresses give it as plain text, the others in a block."""
    error = reply.json().get("error")
    code = str(error.get("code", "") if isinstance(error, dict) else error or "")
    return "" if code == "ok" and reply.status < 300 else code or ("" if reply.status < 300 else f"HTTP {reply.status}")


def says(reply: Reply) -> str:
    """TikTok's own reason, with its code and log ID. Long codes are cut out, in case it quotes a token."""
    data = reply.json()
    error = data.get("error")
    block = error if isinstance(error, dict) else {"message": data.get("error_description"), "log_id": data.get("log_id")}
    text = f"{code_of(reply)}: {block.get('message') or 'no reason given'}"
    log = re.sub(r"\W", "", str(block.get("log_id") or ""))[:40]
    return re.sub(r"[\w.!*~|-]{40,}", "...", text)[:300] + (f" (log ID {log})" if log else "")


def ask(path: str, headers: dict[str, str], body: bytes) -> Reply:
    try:
        return send("POST", API + path, headers, body)
    except OSError:
        raise UploadError("TikTok did not answer; check the internet connection and try again") from None


# ---- sign-in

def connection(project: Project) -> Connection:
    """What the pages show: setup (no client key), off, on, ended or error. Reads files only."""
    try:
        data = secrets.load(project, NAME)
    except secrets.SecretsError as exc:
        return Connection("error", f"Reconnect TikTok: {exc}.")
    try:
        secrets.client(project, CLIENT)
    except UploadError:
        return Connection("setup", "The TikTok sandbox's client key and secret are not in secrets.env yet. See docs/tiktok.md.")
    if not data:
        return Connection("off", "Not connected.")
    if data.get("ended") or data["refresh_ends"] <= youtube.now().timestamp():
        return Connection("ended", "Reconnect TikTok: the sign-in ended.")
    return Connection("on", "Connected to TikTok.")


def begin(project: Project, redirect: str) -> str:
    """The TikTok address to open. redirect must be listed in the sandbox's Login Kit, letter for letter."""
    check_on(project)
    key, _ = secrets.client(project, CLIENT)
    secrets.prepare(project)
    for old in [s for s, (_, _, end) in _states.items() if end < time.monotonic()]:
        _states.pop(old, None)
    state = random.token_urlsafe(32)
    verifier = random.token_urlsafe(48) if redirect.startswith("http:") else ""
    _states[state] = (redirect, verifier, time.monotonic() + STATE_S)
    pkce = {"code_challenge": hashlib.sha256(verifier.encode()).hexdigest(), "code_challenge_method": "S256"} if verifier else {}      # hex, not base64: TikTok's own way
    return AUTH + "?" + urllib.parse.urlencode({"client_key": key, "response_type": "code", "scope": SCOPE,
                                                "redirect_uri": redirect, "state": state, "disable_auto_auth": "1", **pkce})


def ask_token(project: Project, path: str, values: dict[str, str]) -> Reply:
    key, secret = secrets.client(project, CLIENT)
    body = urllib.parse.urlencode({"client_key": key, "client_secret": secret, **values}).encode()
    return ask(path, {"Content-Type": "application/x-www-form-urlencoded"}, body)


def keep(project: Project, reply: Reply) -> str:
    """Store both tokens of a sign-in or a refresh; returns the access token."""
    data, at = reply.json(), youtube.now().timestamp()
    if not data.get("access_token") or not data.get("refresh_token"):
        raise UploadError(f"TikTok refused the sign-in: {says(reply)}")
    secrets.save(project, NAME, {"access_token": data["access_token"], "refresh_token": data["refresh_token"],
                                 "access_ends": at + float(data.get("expires_in", 0)), "refresh_ends": at + float(data.get("refresh_expires_in", 0))})
    return data["access_token"]


def finish(project: Project, state: str, code: str, error: str = "") -> str:
    """TikTok sent the browser back. Checks the state and the permission, stores the tokens, returns the text to show."""
    check_on(project)
    redirect, verifier, end = _states.pop(state, ("", "", 0.0))
    if not redirect or end < time.monotonic():
        raise UploadError("this sign-in link was already used or is too old; press Connect again")
    if error or not code:
        raise UploadError("TikTok was not connected: " + ("you did not allow it" if error == "access_denied" else re.sub(r"\W", " ", error)[:60] or "TikTok gave no code"))
    reply = ask_token(project, "oauth/token/", {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
                                                **({"code_verifier": verifier} if verifier else {})})
    if code_of(reply):
        raise UploadError(f"TikTok refused the sign-in: {says(reply)}")
    if SCOPE not in str(reply.json().get("scope", "")).split(","):
        raise UploadError(f"TikTok was not connected: allow {SCOPE}")
    keep(project, reply)
    return connection(project).text


def disconnect(project: Project) -> Report:
    """Take the permission back at TikTok, then forget the tokens, also when TikTok does not answer."""
    told = False
    try:
        data = secrets.load(project, NAME)
        told = not data or not code_of(ask_token(project, "oauth/revoke/", {"token": data["access_token"]}))
    except UploadError:
        pass
    secrets.save(project, NAME, None)
    report = Report(lines=["TikTok is disconnected; the sign-in is removed from this computer."])
    if not told:
        report.add("TikTok did not confirm it. Remove the app yourself in the TikTok app's settings, under apps and services permissions.")
    return report


def access_token(project: Project) -> str:
    data = secrets.load(project, NAME)
    if not data:
        raise UploadError(CONNECT)
    if connection(project).state == "ended":
        raise UploadError(RECONNECT)
    if data["access_ends"] - youtube.now().timestamp() > 300:
        return data["access_token"]
    reply = ask_token(project, "oauth/token/", {"grant_type": "refresh_token", "refresh_token": data["refresh_token"]})
    if code_of(reply) == "invalid_grant":
        secrets.save(project, NAME, {**data, "ended": True})
        raise UploadError(RECONNECT)
    if code_of(reply):
        raise UploadError(f"TikTok refused the sign-in: {says(reply)}")
    return keep(project, reply)


# ---- upload

def post_json(path: str, token: str, values: dict) -> Reply:
    return ask(path, {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}, json.dumps(values).encode())


def start(token: str, size: int) -> tuple[str, str]:
    """Open an upload; returns its id and the address the file goes to."""
    reply = post_json("post/publish/inbox/video/init/", token,
                      {"source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": size, "total_chunk_count": 1}})
    if code_of(reply) == "spam_risk_too_many_pending_share":
        raise UploadError("TikTok already holds 5 videos you have not posted; post or delete them in TikTok, or wait 24 hours")
    if code_of(reply) == "access_token_invalid":
        raise UploadError(RECONNECT)
    if code_of(reply):
        raise UploadError(f"TikTok refused the upload: {says(reply)}")
    data = reply.json().get("data") or {}
    publish_id, where = str(data.get("publish_id", "")), urllib.parse.urlsplit(str(data.get("upload_url", "")))
    if not publish_id or where.scheme != "https" or not (where.hostname or "").endswith(UPLOAD_HOST):
        raise UploadError("TikTok gave no upload address; try again")
    return publish_id, where.geturl()


def wait_for(token: str, publish_id: str, seconds: float) -> tuple[str, str]:
    """TikTok's last status, and why it failed. Status is "" when it never answered."""
    status = ""
    for _ in range(max(1, int(seconds // 5))):
        time.sleep(5)
        try:
            reply = post_json("post/publish/status/fetch/", token, {"publish_id": publish_id})
        except UploadError:
            continue                             # the video is sent; only the check failed
        if code_of(reply):
            continue
        data = reply.json().get("data") or {}
        status = str(data.get("status", ""))
        if status == "FAILED":
            return status, str(data.get("fail_reason") or "it gave no reason")[:100]
        if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            break
    return status, ""


def note_sent(project: Project, short: shorts.Short, status: str, report: Report) -> Report:
    """Keep in the note how the video went to TikTok: shared or inbox. Neither means that it is posted."""
    now = posting.clock(project)[1]
    posting.save(project, short, {"tiktok_status": status, "tiktok_at": vault.scalar(f"{now:{posting.STAMP}}")}, f"docs: {short.slug} sent to TikTok ({status})", report)
    report.add(f"note: {rel(project, short.note)}")
    return report


def shared(project: Project, ref: str) -> Report:
    """The owner sent the video through the share sheet of a phone or tablet."""
    return note_sent(project, shorts.resolve(project, ref), "shared", Report(lines=["shared to TikTok; mark it as posted once it is"]))


def to_inbox(project: Project, ref: str, stage: Callable[[str], object]) -> Report:
    """The short's exported MP4, as it is, to the owner's TikTok inbox. The note keeps that it got there."""
    check_on(project)
    d = shorts.details(project, ref)
    if "mp4" not in d.files:
        return Report().fail("error: no video yet; run Make video")
    movie = d.files["mp4"]
    size = movie.stat().st_size
    if not 0 < size <= MOST:
        return Report().fail(f"error: the video is {size / 1e6:.0f} MB; this try sends at most {MOST / 1e6:.0f} MB")
    token = access_token(project)
    publish_id, where = start(token, size)
    try:
        with movie.open("rb") as f:              # read in blocks, never whole
            reply = send("PUT", where, {"Content-Type": "video/mp4", "Content-Length": str(size),
                                        "Content-Range": f"bytes 0-{size - 1}/{size}"}, f, timeout=300)
    except OSError:
        raise UploadError("the connection to TikTok broke; look in your TikTok inbox before you try again") from None
    if reply.status != 201:
        raise UploadError(f"TikTok did not take the video: {says(reply)}")
    stage("Sent. TikTok is working on the video")
    status, problem = wait_for(token, publish_id, float(settings(project)["check_s"]))
    if status == "FAILED":
        return Report().fail(f"error: TikTok could not use the video: {problem}")
    if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
        report = Report(lines=["TikTok says it is in your inbox. Open the TikTok app, then Inbox, to add the caption and post it."])
        try:
            return note_sent(project, d.short, "inbox", report)
        except (vault.VaultError, OSError) as exc:
            return report.fail(f"error: the note was not updated ({exc}); do not send it again")
    return Report(lines=[f"The video is sent, but TikTok has not said that it is in your inbox (last status: {status or 'none'}). Look there in a few minutes."])
