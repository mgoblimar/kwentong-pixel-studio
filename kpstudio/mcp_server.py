"""MCP server (stdio): `kpstudio mcp`. Each tool calls the same function as the CLI
and returns the same short text. Only render_frames/make_short return an image, and
only when contact_sheet is true."""

from __future__ import annotations

from collections.abc import Callable

from mcp.server.mcpserver import Image, MCPServer

from kpstudio import art, audio, dance, dance_check, gallery, hook, make, posting, series, shorts, sprites, teaser
from kpstudio.art import ArtError
from kpstudio.audio import AudioError
from kpstudio.config import ProjectError, find_project
from kpstudio.encode import EncodeError
from kpstudio.schema import SceneError, load_scene
from kpstudio.upload import UploadError, panel
from kpstudio.vault import STATUSES, VaultError

ERRORS = (ProjectError, SceneError, AudioError, EncodeError, VaultError, ArtError, UploadError)

server = MCPServer(
    "kpstudio",
    instructions="Kwentong Pixel Studio: pixel-art shorts from scene.json to MP4, GIF and post.md. "
                 "A short is 'NN-slug' or 'series/NN-slug'. Loop: validate_scene, render_frames, make_short.",
)


def run(action: Callable[..., make.Report], *args, **more) -> str:
    try:
        return action(find_project(), *args, **more).text()
    except ERRORS as exc:
        return f"error: {exc}"


def with_sheet(text: str, short: str, want: bool) -> str | list:
    if not want or text.startswith("error:"):
        return text
    project = find_project()
    sheet = make.Paths.of(project, load_scene(project.short_dir(short) / "scene.json")).contact
    return [text, Image(path=sheet)] if sheet.is_file() else text


@server.tool(structured_output=False)
def list_shorts(status: str = "", series: str = "") -> str:
    """Shorts from the vault: ref, status, and which of scene/mp4/post exist. Filter by status or series."""
    return run(shorts.list_shorts, status, series)


@server.tool(structured_output=False)
def get_short(short: str) -> str:
    """One short: note hook, scenes and catch, scene.json shots, exports, last render."""
    return run(shorts.get_short, short)


@server.tool(structured_output=False)
def upload_status(short: str) -> str:
    """Whether a short is uploaded and posted on YouTube, Facebook and TikTok, from its note: status, ID, dates, links, last answers. Read-only; only the owner uploads, on the web page."""
    return run(panel.status, short)


@server.tool(structured_output=False)
def new_short(short: str) -> str:
    """Scaffold shorts/<series>/<NN-slug>/scene.json from the vault note's timed scenes; sets slug and number."""
    return run(shorts.new_short, short)


@server.tool(structured_output=False)
def check_hook(short: str) -> str:
    """Haiku checks the note's hook line (frame 1) against the hook rules. Works before scene.json exists."""
    return run(hook.check_hook, short)


@server.tool(structured_output=False)
def list_sprites(query: str = "") -> str:
    """Sprite and anim names (with sizes) matching query, for scene.json 'sprite' and 'anim'."""
    return run(lambda p, q: make.Report(lines=sprites.load(p.root, p.settings).search(q)), query)


@server.tool(structured_output=False)
def list_sounds(query: str = "") -> str:
    """Music presets, moods and sound effect names for scene.json audio."""
    return run(lambda p, q: make.Report(lines=audio.library(p.root, q)), query)


@server.tool(structured_output=False)
def validate_scene(short: str) -> str:
    """Check scene.json without rendering: timeline, sprites, frame bounds, overlaps, safe zone, text, audio."""
    return run(lambda p, s: make.check(p, s)[1], short)


@server.tool(structured_output=False)
def render_frames(short: str, contact_sheet: bool = False) -> str | list:
    """Validate, then render native frames and render/contact.png (~1-2 s). contact_sheet=true returns the image."""
    return with_sheet(run(make.frames, short), short, contact_sheet)


@server.tool(structured_output=False)
def make_short(short: str, commit: bool = True, contact_sheet: bool = False, skip_hook: bool = False) -> str | list:
    """Frames, mix, loudness, MP4, GIF, export, post.md (if missing), render log and git commit.
    A failed hook check stops it before rendering; skip_hook=true overrides, only when the user says so."""
    return with_sheet(run(make.make, short, commit, skip_hook), short, contact_sheet)


@server.tool(structured_output=False)
def write_post(short: str) -> str:
    """Rewrite exports/<series>/<NN-slug>/post.md with Haiku from the vault note. A file the owner edited is left alone."""
    return run(make.write_post, short)


@server.tool(structured_output=False)
def set_status(short: str, status: str) -> str:
    """Set the note's status (idea, scripted, animated, posted) and commit the note."""
    if status not in STATUSES:
        return f"error: status must be one of {', '.join(STATUSES)}"
    return run(make.set_status, short, status)


@server.tool(structured_output=False)
def set_posted(short: str, platform: str, date: str = "", time: str = "", url: str = "", undo: bool = False, skip: bool | None = None) -> str:
    """Record in the note that a short is posted on youtube, facebook, tiktok or a key of [posting.extra], and commit it; nothing is sent.
    Only when the user says so.
    date: YYYY-MM-DD (default today); time: HH:MM; url: the post. undo=true takes it back. skip=true: this short does not go to
    that platform; skip=false: it does after all. status becomes posted once no platform is open."""
    return run(posting.mark, short, platform, date, time, url, undo, skip)


@server.tool(structured_output=False)
def set_fields(short: str, creature: str | None = None, teaser: str | None = None, planned_date: str | None = None, planned_time: str | None = None,
               facebook_date: str | None = None, facebook_time: str | None = None,
               pinned_youtube: str | None = None, pinned_tiktok: str | None = None, lore_check: str | None = None,
               format: str | None = None) -> str:
    """Set episode fields in the short's note and commit it; only the fields given change, "" clears one.
    creature: "a, b"; format: "comedy, lesson" from the [board] formats setting; teaser: auto, none, a shot id of the next part, or <NN-slug>/<shot>; planned_date: YYYY-MM-DD; planned_time: 18:00;
    facebook_date and facebook_time (18:00): only when Facebook differs from the planned date."""
    values = {k: v for k, v in {"creature": creature, "teaser": teaser, "planned_date": planned_date, "planned_time": planned_time,
                                "facebook_date": facebook_date, "facebook_time": facebook_time,
                                "pinned_youtube": pinned_youtube, "pinned_tiktok": pinned_tiktok,
                                "lore_check": lore_check, "format": format}.items() if v is not None}
    return run(series.set_fields, short, values)


@server.tool(structured_output=False)
def list_series() -> str:
    """Series notes (kind: series): parts with notes, posted count, warnings."""
    return run(series.list_series)


@server.tool(structured_output=False)
def get_series(name: str) -> str:
    """One series: warnings (planning order, missing planned_date, teasers), then one line per part."""
    return run(series.get_series, name)


@server.tool(structured_output=False)
def add_teaser(short: str) -> str:
    """Add (or redo) the last shot "teaser": the next part's creature as a silhouette with the series follow line;
    on the last part, the series note's finale_creature with its finale_line. Sprites and sounds come from [creatures]."""
    return run(teaser.add_teaser, short)


@server.tool(structured_output=False)
def write_trailer(name: str, dry_run: bool = False) -> str:
    """Write the series trailer (note '00 Trailer.md' and shorts/<series>/00-trailer/scene.json) from the series
    note's trailer beats and each part's creature. Never overwrites. dry_run=true shows the note and writes nothing."""
    return run(teaser.write_trailer, name, dry_run)


@server.tool(structured_output=False)
def save_golden(short: str) -> str:
    """Lock the approved output: store frame and mix hashes in golden.json."""
    return run(make.save_golden, short)


@server.tool(structured_output=False)
def gen_art(prompt: str, count: int = 0, seed: int = -1, grid: int = 0, scene: bool = False,
            model: str = "", strength: int = 0, lock_scene: bool = False, refs: list[str] | None = None, dry_run: bool = False) -> str:
    """New pixel art on a Modal GPU (costs credits; ~1 min warm, longer cold), cleaned up into
    [art] out/<run>/. scene=true keeps the background. model="kwentong" is the channel's own trained style (leave grid out);
    strength is its percent, 10-150. lock_scene=true locks a scene to the palette too (not for night).
    refs: up to 4 sprite names or image paths to match. dry_run=true shows the prompt and an estimate for free.
    Returns paths; the owner picks keepers on the Art tab."""
    return run(art.gen_art, prompt, count, seed, grid, scene, model, False, strength, lock_scene, refs or [], dry_run=dry_run)


@server.tool(structured_output=False)
def gen_art_batch(file: str, dry_run: bool = False) -> str:
    """Many gen_art prompts, for several shorts, in one Modal run (the model loads once). file: a .toml
    in the project with [[art]] tables: short, name, prompt, count, grid, scene, seed, lock_scene;
    optional model and strength above them. dry_run=true
    checks it for free. For a long batch run `kpstudio art-batch` in the background instead."""
    return run(art.gen_batch, file, dry_run)


@server.tool(structured_output=False)
def copy_art(image: str, short: str, name: str = "") -> str:
    """Copy a cleaned gen_art draft, "<run folder>/<seedN>", into the short's art/ as <name>.png. Never overwrites."""
    return run(gallery.copy_draft, image, short, name)


@server.tool(structured_output=False)
def extract_dance(short: str, video: str = "", person: int = 0, counts: int = 0, bpm: float = 0, start: float | None = None, beats: int = 0,
                  post_bpm: float = 0, mirror: bool | None = None, rig: str = "", bold: float = 0, name: str = "", dancer: str = "", handle: str = "",
                  link: str = "", choreographer: str = "", uploader: str = "", asked: str = "",
                  preview_only: bool = False, pose: str = "", send_to_modal: bool = False) -> str:
    """Copy a dancer's moves from the video in the short's ref/ into dance.json, with ref/preview.mp4 and ref/sheet.png to check. Takes a minute or two.
    It stops and asks when several people dance (person: number in ref/people.png) or no tempo is known (counts: beats in
    one round of a looping clip, else bpm). start: second of beat 1. post_bpm: tempo of the posted sound. rig: "tikbalang,kuya".
    Credit fields only as the user gave them; never guess a dancer. What is left out is kept from the last run.
    preview_only=true makes the preview again after an edit of dance.json. The owner approves on the short's Dance tab.
    pose="dwpose" tracks a hard clip on Modal and first says what would leave the computer; send_to_modal=true only after the
    owner said yes to sending this very clip. pose="local" goes back."""
    if preview_only:
        return run(dance_check.make_preview, short, name)
    credit = {"dancer": dancer, "handle": handle, "link": link, "choreographer": choreographer, "uploader": uploader, "asked": asked}
    return run(dance.extract, short, name, video, person, bpm, start, counts, beats, post_bpm, mirror, rig, bold,
               {k: v for k, v in credit.items() if v}, pose=pose, send=send_to_modal)


def main() -> None:
    server.run("stdio")
