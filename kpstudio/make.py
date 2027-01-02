"""One short from scene.json to exports: validate, frames, contact sheet, mix, MP4, GIF, post.md.
Every step returns short text so the CLI and the MCP server can print it as is."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from kpstudio import audio, dance, dance_check, encode, gitops, golden, hook, post, vault, watermark
from kpstudio.config import Project
from kpstudio.render import contact_sheet, render_frames
from kpstudio.schema import Scene, load_scene
from kpstudio.validate import validate_scene


@dataclass
class Report:
    ok: bool = True
    lines: list[str] = field(default_factory=list)
    link: str = ""          # a page to open next (web only), e.g. a note just written

    def add(self, line: str) -> None:
        self.lines.append(line)

    def fail(self, line: str) -> Report:
        self.ok = False
        self.lines.append(line)
        return self

    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass(frozen=True)
class Paths:
    frames: Path
    work: Path
    mix: Path
    contact: Path
    exports: Path

    @classmethod
    def of(cls, project: Project, scene: Scene) -> Paths:
        work = scene.folder / "render"
        return cls(frames=scene.folder / "frames", work=work, mix=scene.folder / "audio" / "mix.wav",
                   contact=work / "contact.png", exports=project.path("exports") / scene.series / scene.id)


def rel(project: Project, path: Path) -> str:
    try:
        return path.relative_to(project.root).as_posix()
    except ValueError:
        return str(path)


def check(project: Project, ref: str) -> tuple[Scene, Report]:
    scene = load_scene(project.short_dir(ref) / "scene.json")
    report = Report()
    issues = validate_scene(scene, project)
    for issue in issues:
        report.add(str(issue))
    errors = sum(i.level == "error" for i in issues)
    if errors:
        report.fail(f"{scene.id}: {errors} error(s); nothing rendered")
    else:
        report.add(f"{scene.id}: valid ({len(scene.shots)} shots, {scene.length_s:g}s, {scene.frame_count} frames)")
    return scene, report


def frames(project: Project, ref: str) -> Report:
    """Validate, render native frames and the contact sheet. The fast loop while animating."""
    return _frames(project, ref, hook_check="warn")[1]


def _frames(project: Project, ref: str, hook_check: str = "") -> tuple[Scene, Report]:
    """hook_check: 'warn' reports the hook verdict, 'block' also stops on a fail, '' skips it."""
    scene, report = check(project, ref)
    if not report.ok:
        return scene, report
    if hook_check and not hook.gate(project, scene, report, block=hook_check == "block"):
        return scene, report
    paths = Paths.of(project, scene)
    t0 = time.perf_counter()
    count = render_frames(scene, project, paths.frames)
    contact_sheet(scene, paths.frames, paths.contact)
    report.add(f"{count} frames in {time.perf_counter() - t0:.1f}s; contact sheet {rel(project, paths.contact)}")
    return scene, report


def encode_all(project: Project, scene: Scene, paths: Paths, report: Report) -> None:
    """Mix, loudness pass, MP4 and GIF into the work folder, then swap into exports."""
    t0 = time.perf_counter()
    audio.mix(scene, project, paths.mix)
    target = project.settings.get("audio", {}).get("loudness_lufs", -14)
    track = paths.mix
    if target is not False and target is not None:
        track = paths.mix.with_name("mix_loud.wav")
        before, after = audio.loudness(paths.mix, track, float(target))
        report.add(f"loudness {before:.1f} -> {after:.1f} LUFS")
    paths.work.mkdir(parents=True, exist_ok=True)
    mp4, gif = paths.work / f"{scene.id}.mp4", paths.work / f"{scene.id}_preview.gif"
    opts = watermark.options(project, scene)
    mark = watermark.write_overlay(opts, scene.canvas.output, paths.work / "watermark.png")
    encode.encode_mp4(paths.frames, track, mp4, scene.canvas.fps, scene.canvas.output, mark, watermark.tags(opts))
    gw = project.gif["width"]
    encode.encode_gif(paths.frames, gif, scene.canvas.fps, project.gif["fps"], (gw, gw * scene.canvas.h // scene.canvas.w), mark)
    if mark:
        report.add(f"watermark: {opts['text']}{' + logo' if opts['logo'] else ''} at {opts['x']:g}, {opts['y']:g}")
    report.add(f"audio + MP4 + GIF in {time.perf_counter() - t0:.1f}s")
    locked = [f.name for f in (mp4, gif) if not encode.swap_into(f, paths.exports / f.name)]
    if locked:
        report.fail(f"Open in another program, not replaced: {', '.join(locked)}. "
                    f"New files wait in {rel(project, paths.work)}; close the player and run make again.")
    else:
        report.add(f"exported to {rel(project, paths.exports)}")


def record(project: Project, scene: Scene, report: Report, golden_state: str, commit: bool) -> None:
    """Render log line in the vault note, then commit the short's sources and the note."""
    note = None
    try:
        note = vault.find_note(project, scene)
        vault.set_fields(note, {"slug": scene.id})
        vault.add_log(note, f"{vault.stamp()} make: {scene.length_s:g}s, {scene.frame_count} frames, golden {golden_state}"
                            + ("" if report.ok else ", export LOCKED"))
        report.add(f"render log: {rel(project, note)}")
    except vault.VaultError as exc:
        report.add(f"vault: {exc}")
    if not commit or not project.settings.get("git", {}).get("commit", True):
        return
    folder = scene.folder
    tracked = [folder / n for n in ("scene.json", "effects.py", "golden.json", hook.HOOK_FILE, "art")] + dance.files(folder) + ([note] if note else [])
    report.add(gitops.commit_paths(project.root, tracked, f"render: {scene.series}/{scene.id}"))


def make(project: Project, ref: str, commit: bool = True, skip_hook: bool = False) -> Report:
    scene, report = _frames(project, ref, hook_check="" if skip_hook else "block")
    if not report.ok:
        return report
    paths = Paths.of(project, scene)
    encode_all(project, scene, paths, report)
    report.add(post.write(project, scene, paths.exports, force=False)[1])
    if report.ok:            # not when the MP4 is locked and still the old one
        from kpstudio import notify   # it imports shorts, which imports this module
        if line := notify.exported(project, scene, f"{scene.id}.mp4"):
            report.add(line)
    if "TODO" in dance.credit_line(scene.folder):
        report.add("WARN the dancer is not credited yet: kpstudio dance --dancer or --handle, and --link")
    for name in dance_check.unapproved(scene.folder):
        report.add(f"WARN {name} is not approved yet: see the short's Dance tab")
    diffs = golden.compare(scene, paths.frames, paths.mix)
    state = "none" if diffs is None else ("match" if not diffs else "CHANGED")
    if diffs:
        report.add("golden: CHANGED - " + "; ".join(diffs))
    elif diffs is not None:
        report.add("golden: match")
    record(project, scene, report, state, commit)
    return report


def write_post(project: Project, ref: str, replace: bool = False) -> Report:
    """(Re)write exports/<series>/<id>/post.md with Haiku, even if one exists. replace: also over the owner's own edits."""
    scene = load_scene(project.short_dir(ref) / "scene.json")
    ok, line = post.write(project, scene, Paths.of(project, scene).exports, force=True, replace=replace)
    return Report(lines=[line]) if ok else Report().fail(line)


def set_status(project: Project, ref: str, status: str) -> Report:
    """Works from the note alone: 'scripted' is set before new_short writes scene.json."""
    from kpstudio import shorts   # shorts imports this module
    short = shorts.resolve(project, ref)
    report = Report()
    try:
        changed = vault.set_fields(short.note, {"status": status, "slug": short.slug})
    except vault.VaultError as exc:
        return report.fail(f"vault: {exc}")
    report.add(f"{rel(project, short.note)}: status {status}" + ("" if "status" in changed else " (unchanged)"))
    report.add(gitops.commit_paths(project.root, [short.note], f"docs: {short.slug} status {status}"))
    return report


def save_golden(project: Project, ref: str) -> Report:
    """Render frames and the mix, then store their hashes and the exported video's as this short's golden.json."""
    scene, report = _frames(project, ref)
    if not report.ok:
        return report
    paths = Paths.of(project, scene)
    audio.mix(scene, project, paths.mix)
    from kpstudio import workflow   # it imports shorts, which imports this module
    video = paths.exports / f"{scene.id}.mp4"
    known = video.is_file() and not workflow.outdated(scene.folder, video)      # else the video is older than the sources
    sources = golden.sources_hash(workflow.sources(scene.folder)) if known else ""
    report.add(f"golden saved to {rel(project, golden.save(scene, paths.frames, paths.mix, video, sources))}")
    return report
