"""The Upload panel on a short's page: the post text to edit, and one card per platform with its status.

Only YouTube is uploaded from here. Its status comes from the note, the action in progress and the last failure.
The permission is upload-only, so the app cannot see whether YouTube is done; no text here claims it.
TikTok is shared by the owner from the tablet's share sheet (upload.js). Facebook has no upload yet.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from kpstudio import dance, post, shorts, vault
from kpstudio.config import Project
from kpstudio.make import Report, rel
from kpstudio.upload import UploadError, youtube

PROCESSING = timedelta(hours=1)        # how long the card still says YouTube may be busy with the video


@dataclass(frozen=True)
class Card:
    state: str
    text: str = ""
    tone: str = ""                     # busy, good, bad or ""


@dataclass(frozen=True)
class Panel:
    text: dict[str, str]               # title, caption, hashtags
    version: str                       # of post.md, "" without one
    credit: str                        # what follows the caption on TikTok: source and dance credit
    sound_note: str                    # post.md's "Sound to use"
    edited: bool
    planned: str
    answers: youtube.Answers
    plan: youtube.Plan
    youtube: Card


def defaults(d: shorts.Details, note: dict[str, str], cfg: dict) -> youtube.Answers:
    """The answers of the last upload, else [youtube] made_for_kids, else: not made for kids, no AI label, and silent only for a dance."""
    sound = note.get("upload_sound", "")
    if sound not in youtube.SOUNDS:
        sound = "silent" if dance.files(d.short.folder) else "studio"
    return youtube.Answers(kids=str(note.get("made_for_kids") or cfg.get("made_for_kids", "")).lower() in ("true", "yes"),
                           ai=note.get("ai_content", "").lower() in ("true", "yes"), sound=sound)


def answers(form: dict[str, str]) -> youtube.Answers | None:
    """None from a page that did not ask: an unticked box must not turn into an answer."""
    if form.get("asked") != "on":
        return None
    if form.get("sound") not in youtube.SOUNDS:
        raise UploadError("choose the sound: Silent or Studio sound")
    return youtube.Answers(kids=form.get("not_for_kids") != "on", ai=form.get("ai_content") == "on", sound=form["sound"])


def youtube_card(project: Project, note: dict[str, str], stage: str | None, failed: str) -> Card:
    """stage: what the running upload says, "" at its start, None when none runs."""
    if stage is not None:
        return Card("Processing", stage, "busy") if stage else Card("Uploading", "Sending the video to YouTube", "busy")
    if not note.get("youtube_id"):
        return Card("Failed", failed, "bad") if failed else Card("Not sent")
    if failed:
        return Card("Sent, with a problem", failed, "bad")
    if note.get("youtube_status") == "scheduled":
        return Card("Scheduled", "YouTube makes it public by itself. A new planned date here does not change the date there.", "good")
    try:
        at = datetime.fromisoformat(note.get("uploaded_at", "")).replace(tzinfo=youtube.zone(youtube.settings(project)))
        fresh = youtube.now() - at < PROCESSING
    except (ValueError, UploadError):
        fresh = False
    if fresh:
        return Card("Processing", "Sent. YouTube is processing it; look in YouTube Studio.", "good")
    return Card("Sent", "Uploaded as private. YouTube Studio shows how it is now.", "good")


def day(planned: str) -> str:
    try:
        return f"{date.fromisoformat(planned):%a %d %b %Y}" if planned else "none"
    except ValueError:
        return f"{planned} (not YYYY-MM-DD)"


def view(project: Project, d: shorts.Details, stage: str | None = None, failed: str = "") -> Panel:
    note = vault.fields(vault.read(d.short.note))
    text = d.files["post"].read_text(encoding="utf-8", errors="replace") if "post" in d.files else ""
    parts, given = post.parts(text), defaults(d, note, youtube.settings(project))
    source = parts.get("Source note", "")
    credit = parts.get("Dance credit", "")
    extra = ["" if source.lower().startswith("not needed") else source and f"Source: {source}", credit and credit[0].upper() + credit[1:]]
    return Panel(text={"title": parts.get("Title", ""), "caption": parts.get("Description", ""), "hashtags": parts.get("Hashtags", "")},
                 version=post.version(text) if text else "", credit="\n\n".join(x for x in extra if x), sound_note=parts.get("Sound to use", ""),
                 edited=post.MARK in text, planned=day(note.get("planned_date", "")), answers=given,
                 plan=youtube.plan(project, d, given, note.get("youtube_id", "")), youtube=youtube_card(project, note, stage, failed))


def save_text(project: Project, ref: str, form: dict[str, str]) -> Report:
    d = shorts.details(project, ref)
    if "post" not in d.files:
        return Report().fail("error: no post.md yet; run Write post")
    path = d.files["post"]
    try:
        changed = post.save(path, form.get("seen", ""), form.get("title", ""), form.get("caption", ""), form.get("hashtags", ""))
    except post.PostError as exc:
        return Report().fail(f"error: {exc}")
    return Report(lines=[f"{rel(project, path)} " + ("saved" if changed else "is unchanged")], link=f"/short/{d.short.ref}")


def upload(project: Project, ref: str, form: dict[str, str], stage: Callable[[str], object]) -> Report:
    """Save the text on the page, then upload with the answers given there."""
    given = answers(form)
    if given and "title" in form:
        saved = save_text(project, ref, form)
        if not saved.ok:
            return saved
    return youtube.upload(project, ref, stage, given, form.get("again", ""))
