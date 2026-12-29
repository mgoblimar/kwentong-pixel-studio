"""The Upload panel on a short's page: the post text to edit, and one card per platform with its status.

YouTube and Facebook are uploaded from here. A status comes from the note, the action in progress and the last failure.
The YouTube permission is upload-only, so the app cannot see whether YouTube is done; no text here claims it.
TikTok is shared by the owner from the tablet's share sheet (upload.js); with [tiktok] enabled its card can also send to the inbox.
Whether a short is posted comes from posting.py.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from kpstudio import encode, post, posting, results, shorts, vault
from kpstudio.config import Project
from kpstudio.make import Report, rel
from kpstudio.upload import UploadError, facebook, secrets, sound, tiktok, youtube

PLATFORMS = {"facebook": "Facebook", "youtube": "YouTube"}      # in upload order: YouTube ends with a wait for the thumbnail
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
    needs_song: bool                   # no Studio sound to choose
    target: str                        # LUFS of the studio-sound copy
    edited: bool
    planned: str
    answers: youtube.Answers
    plan: youtube.Plan
    youtube: Card
    facebook_answers: facebook.Answers
    facebook_plan: facebook.Plan
    facebook: Card
    tiktok: Card
    extra: dict[str, Card]             # the platforms of [posting.extra]: marked by hand, never uploaded to
    posting: dict[str, posting.State]
    today: str                         # where the date of Mark posted starts
    held: dict[str, str]               # app -> why only n8n may post it there
    sheet_problem: str                 # why the Sheet could not be read, so held may be out of date


def defaults(d: shorts.Details, note: dict[str, str], cfg: dict) -> youtube.Answers:
    """The answers of the last upload, else [youtube] made_for_kids, else: not made for kids, no AI label, and silent only when it needs a song."""
    return youtube.Answers(kids=str(note.get("made_for_kids") or cfg.get("made_for_kids", "")).lower() in ("true", "yes"),
                           ai=note.get("ai_content", "").lower() in ("true", "yes"), sound=first_sound(d, note.get("upload_sound", "")))


def first_sound(d: shorts.Details, last: str) -> str:
    """The last answer, else Studio sound. A short that needs a song can only go out silent."""
    return "silent" if sound.needs_song(d) else last if last in youtube.SOUNDS else "studio"


def facebook_answers(form: dict[str, str]) -> facebook.Answers:
    if form.get("fb_sound") not in youtube.SOUNDS:
        raise UploadError("choose the sound for Facebook: Silent or Studio sound")
    return facebook.Answers(ai=form.get("fb_ai") == "on", sound=form["fb_sound"], draft=form.get("fb_draft") == "on")


def chosen(form: dict[str, str]) -> list[str]:
    """The platforms to upload to. Upload again names its own; a page that did not ask means YouTube."""
    if form.get("asked") != "on":
        return ["youtube"]
    return [p for p in PLATFORMS if (form["only"] == p if form.get("only") else form.get(p) == "on")]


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


def facebook_card(note: dict[str, str], stage: str | None, failed: str) -> Card:
    if stage is not None:
        return Card("Processing", stage, "busy") if stage else Card("Uploading", "Sending the video to Facebook", "busy")
    if not note.get("facebook_id"):
        return Card("Failed", failed, "bad") if failed else Card("Not sent")
    if failed:
        return Card("Sent, with a problem", failed, "bad")
    if note.get("facebook_status") == "scheduled":
        return Card("Scheduled", "Facebook posts it by itself. A new planned date here does not change the date there.", "good")
    if not note.get("facebook_status"):          # n8n's, and its Sheet did not say
        return Card("Sent", "Uploaded by n8n. Press Check Facebook to see how it is now.", "good")
    return Card("Draft", "Nobody sees it yet. Publish it in Meta Business Suite.", "good")


def tiktok_card(at: posting.State, status: str) -> Card:
    if at.name != posting.UPLOADED:
        return Card("Not sent")
    if status == "telegram":
        return Card("Sent to you", "n8n sent you the video on Telegram. Post it in the TikTok app, then mark it as posted here.", "good")
    return Card("Shared" if status == "shared" else "In your inbox", "Finish it in the TikTok app, then mark it as posted here.", "good")


def extra_card(at: posting.State) -> Card:
    if at.name == posting.NOT_MEANT:
        return Card("Not needed", at.text)
    return with_posting(Card("Not posted", "Post it there yourself, then mark it here."), at)


def with_posting(card: Card, at: posting.State) -> Card:
    """Posted or skipped wins over how the upload went, but not over a running or failed one."""
    if card.tone in ("busy", "bad"):
        return card
    return Card("Posted", "", "good") if at.public else Card("Not posting here") if at.name == posting.SKIPPED else card


def day(planned: str) -> str:
    try:
        return f"{date.fromisoformat(planned):%a %d %b %Y}" if planned else "none"
    except ValueError:
        return f"{planned} (not YYYY-MM-DD)"


def view(project: Project, d: shorts.Details, stages: dict[str, str] | None = None, failed: dict[str, str] | None = None) -> Panel:
    """stages: what the running upload says, per platform. failed: why the last one stopped, per platform."""
    stages, failed = stages or {}, failed or {}
    note = vault.fields(vault.read(d.short.note))
    text = d.files["post"].read_text(encoding="utf-8", errors="replace") if "post" in d.files else ""
    states = {p: posting.state(project, note, p) for p in posting.names(project)}
    try:
        today = f"{posting.clock(project)[1]:%Y-%m-%d}"
    except UploadError:                          # a wrong utc_offset; the cards say so
        today = ""
    parts, given = post.parts(text), defaults(d, note, youtube.settings(project))
    held, sheet_problem = results.holds(project, d.short.title, note)
    held = {p: why for p, why in held.items() if not states[p].public}
    source = parts.get("Source note", "")
    credit = parts.get("Dance credit", "")
    extra = ["" if source.lower().startswith("not needed") else source and f"Source: {source}", credit and credit[0].upper() + credit[1:]]
    return Panel(text={"title": parts.get("Title", ""), "caption": parts.get("Description", ""), "hashtags": parts.get("Hashtags", "")},
                 version=post.version(text) if text else "", credit="\n\n".join(x for x in extra if x), sound_note=parts.get("Sound to use", ""),
                 needs_song=sound.needs_song(d), target=f"{sound.target_of(project):g}", edited=post.MARK in text, planned=" ".join(x for x in (day(note.get("planned_date", "")), note.get("planned_date") and note.get("planned_time")) if x), answers=given,
                 plan=youtube.plan(project, d, given, note.get("youtube_id", "")), youtube=with_posting(youtube_card(project, note, stages.get("youtube"), failed.get("youtube", "")), states["youtube"]),
                 facebook_answers=facebook.Answers(ai=note.get("facebook_ai", "").lower() in ("true", "yes"), sound=first_sound(d, note.get("facebook_sound", "")),
                                                   draft=sound.needs_song(d)),       # its card is not ticked either
                 facebook_plan=facebook.plan(project, d, note.get("facebook_id", "")),
                 facebook=with_posting(facebook_card(note, stages.get("facebook"), failed.get("facebook", "")), states["facebook"]),
                 tiktok=with_posting(tiktok_card(states["tiktok"], note.get("tiktok_status", "")), states["tiktok"]), extra={p: extra_card(states[p]) for p in posting.extras(project)}, posting=states, today=today, held=held, sheet_problem=sheet_problem)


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


def held_back(project: Project, ref: str, platforms: list[str]) -> str:
    """Why n8n has one of these, from the Sheet as it is right now, or ''."""
    short = shorts.resolve(project, ref)
    held, _ = results.holds(project, short.title, vault.fields(vault.read(short.note)), fresh=True)
    return " ".join(f"{posting.PLATFORMS[p]}: {held[p]}" for p in platforms if p in held)


def upload(project: Project, ref: str, form: dict[str, str], stage: Callable[[str, str], object], failed: dict[str, str]) -> Report:
    """Save the text on the page, then upload to each chosen platform. stage gets the platform and a line to show.
    One that stops does not hold back the next; why it stopped goes in failed."""
    platforms = chosen(form)
    if not platforms:
        return Report().fail("error: tick a platform first")
    if why := held_back(project, ref, platforms):
        return Report().fail(f"error: {why}")
    given = answers(form) if "youtube" in platforms else None
    for_facebook = facebook_answers(form) if "facebook" in platforms else None
    if form.get("asked") == "on" and "title" in form:
        saved = save_text(project, ref, form)
        if not saved.ok:
            return saved
    whole = Report()
    for name in platforms:
        failed.pop(name, None)
        stage(name, "")

        def tell(text: str, name: str = name) -> None:
            stage(name, text)
        try:
            if for_facebook and name == "facebook":
                report = facebook.upload(project, ref, tell, for_facebook, form.get("again", ""))
            else:
                report = youtube.upload(project, ref, tell, given, form.get("again", ""))
        except (UploadError, encode.EncodeError, vault.VaultError) as exc:
            report = Report().fail(f"error: {exc}")
        except Exception as exc:
            failed[name] = str(exc)
            raise
        if not report.ok:
            failed[name] = " ".join(line.removeprefix("error: ") for line in report.lines if line.startswith("error: "))
        whole.ok = whole.ok and report.ok
        whole.lines += ([f"{PLATFORMS[name]}:"] if len(platforms) > 1 else []) + report.lines
    return whole


def posted_line(project: Project, note: dict[str, str], platform: str) -> str:
    at = posting.state(project, note, platform)
    return f"  Posted: {'yes' if at.public else 'no'}. {at.text}" + (f" {at.url}" if at.url else "")


def status(project: Project, ref: str) -> Report:
    """The upload and posting fields of the short's note. It reads only that file: nothing is sent, asked or changed."""
    short = shorts.resolve(project, ref)
    note = vault.fields(vault.read(short.note))
    report = Report(lines=[f"{short.ref}: planned {' '.join(x for x in (note.get('planned_date'), note.get('planned_time')) if x) or 'no date'}"])
    if own := [note[k] for k in ("facebook_date", "facebook_time") if note.get(k)]:
        report.add(f"Facebook's own date: {' '.join(own)}")
    for name, sent, answered in (("YouTube", vault.UPLOAD_FIELDS, ("upload_sound", "made_for_kids", "ai_content")),
                                 ("Facebook", vault.FACEBOOK_FIELDS, ("facebook_sound", "facebook_ai"))):
        found = note.get(sent[0], "")
        report.add(f"{name}: " + (f"{note.get(sent[1]) or 'sent'}, id {found}, uploaded {note.get(sent[2]) or 'at an unknown time'}" if found else "not sent"))
        if last := [f"{k} {note[k]}" for k in answered if note.get(k)]:
            report.add(f"  last answers: {', '.join(last)}")
        report.add(posted_line(project, note, name.lower()))
    how = {"shared": "shared from a phone or tablet", "inbox": "sent to the inbox", "telegram": "sent to you on Telegram by n8n"}.get(note.get("tiktok_status", ""))
    report.add("TikTok: " + (f"{how}, {note.get('tiktok_at') or 'at an unknown time'}" if how else "not sent"))
    report.add(posted_line(project, note, "tiktok"))
    for key, extra in posting.extras(project).items():
        report.add(f"{extra.name}: marked by hand, no upload")
        report.add(posted_line(project, note, key))
    report.add("from the note; a change made on a platform does not show here until it is marked, or read with Check Facebook")
    return report


def setup(project: Project) -> Report:
    """Make the secrets folder and its empty secrets.env, then say where things stand."""
    path = secrets.prepare(project)
    report = Report(lines=[f"secrets folder: {path}", f"YouTube: {youtube.connection(project).text}", f"Facebook: {facebook.connection(project).text}"])
    if tiktok.settings(project)["enabled"] is True:
        report.add(f"TikTok: {tiktok.connection(project).text}")
    return report
