"""Tells n8n that an export finished: one POST, and n8n adds or updates the row with that title in the owner's Sheet.

Off unless [n8n] export_url is in kpstudio.toml and N8N_EXPORT_TOKEN is in secrets.env. The call runs in the background,
so it never slows down or fails an export; what goes wrong is one warning in the log, without the token.
An empty field empties its cell in the Sheet, and the row's status becomes "exported". So nothing is sent while a field is
missing, nor for a short that is already posted. See docs/n8n.md.
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.parse
import urllib.request

from kpstudio import post, posting, shorts, vault
from kpstudio.config import Project, ProjectError
from kpstudio.schema import Scene
from kpstudio.upload import UploadError, facebook, secrets, sound, youtube

TOKEN = "N8N_EXPORT_TOKEN"
TIMEOUT_S = 10
TRIES = 2
THREAD = "n8n-export"
log = logging.getLogger(__name__)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None      # the token goes only to the address in kpstudio.toml


def by_hand(d: shorts.Details) -> bool:
    """A dance, a silent export, or the owner's word for a trending sound."""
    return d.meta.get("post_by_hand", "").lower() in ("true", "yes") or sound.needs_song(d)


def sent(project: Project, note: dict[str, str], platform: str) -> bool:
    """The studio itself has uploaded or scheduled it there, so n8n must not."""
    return posting.on_platform(project, note, platform).name != posting.NOT_UPLOADED


def times(project: Project, note: dict[str, str]) -> dict[str, str]:
    """The day and hour per platform, as the studio's own uploads would take them; '' without a planned_date."""
    cfg = youtube.settings(project)
    main = youtube.planned_at(note, cfg)
    fb = youtube.planned_at(note, cfg, *facebook.when_keys(note))
    tt = youtube.planned_at(note, cfg, "tiktok_date" if note.get("tiktok_date") else "planned_date",
                            "tiktok_time" if note.get("tiktok_time") else "planned_time")
    return {"date": f"{main:%Y-%m-%d}" if main else "", "youtube_time": f"{main:%H:%M}" if main else "",
            "facebook_date": f"{fb:%Y-%m-%d}" if fb else "", "facebook_time": f"{fb:%H:%M}" if fb else "",
            "tiktok_date": f"{tt:%Y-%m-%d}" if tt else "", "tiktok_time": f"{tt:%H:%M}" if tt else ""}


def fields(project: Project, d: shorts.Details, file_name: str) -> dict[str, str]:
    """What n8n reads; a field the studio does not know is ''."""
    going = posting.targets(project, d.meta)
    return {"title": d.short.title, **times(project, d.meta),
            "platforms": "manual" if by_hand(d) else ", ".join(p for p in posting.PLATFORMS if p in going and not sent(project, d.meta, p)),
            "caption": post.caption(d.files["post"].read_text(encoding="utf-8")) if "post" in d.files else "", "file_name": file_name}


def exported(project: Project, scene: Scene, file_name: str) -> str:
    """Start the call for a finished export. Returns a line for the report, '' when the feature is off."""
    url = str(project.settings.get("n8n", {}).get("export_url", ""))
    if not url:
        return ""
    try:
        token = secrets.value(project, TOKEN)
        if not token:
            return ""
        where = urllib.parse.urlsplit(url)
        if where.scheme != "https" and where.hostname != "127.0.0.1":
            return "WARN n8n not told: [n8n] export_url must start with https://"
        d = shorts.details_of(project, shorts.from_note(project, vault.find_note(project, scene)))
        if d.short.status == "posted" or posting.done(project, d.meta):
            return "n8n not told: this short is already posted"
        going = [p for p in posting.targets(project, d.meta) if p in posting.PLATFORMS]
        if going and all(sent(project, d.meta, p) for p in going):
            return "n8n not told: the studio already sent this short everywhere it goes"
        body = fields(project, d, file_name)
    except (vault.VaultError, ProjectError, UploadError, OSError, ValueError) as exc:
        return f"WARN n8n not told: {exc}"
    if missing := [name for name in ("date", "platforms", "caption") if not body[name]]:
        return f"WARN n8n not told: no {' or '.join(missing)} for this short, and an empty one would clear it in the Sheet"
    # not a daemon: the CLI ends right after an export, and Python then waits for the call
    threading.Thread(target=tell, args=(url, token, body), name=THREAD).start()
    return "n8n: telling it in the background"


def tell(url: str, token: str, body: dict[str, str]) -> None:
    """The POST, tried again once when there is no answer or the server fails. Logs only a status or an error's type:
    the text of an error can hold the header."""
    problem = ""
    for _ in range(TRIES):
        try:
            request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                             headers={"X-KP-Token": token, "Content-Type": "application/json"})
            with urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT_S):
                return
        except urllib.error.HTTPError as exc:
            exc.close()
            problem = f"it answered {exc.code}" + (f"; {TOKEN} is wrong" if exc.code == 403 else "")
            if exc.code < 500:
                break
        except Exception as exc:
            problem = f"no answer ({type(exc).__name__})"
    log.warning("n8n was not told about %s: %s", body["file_name"], problem)
