"""One short from scene.json to exports: validate, frames, contact sheet, mix, MP4, GIF.
Every step returns short text so the CLI and the MCP server can print it as is."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from kpstudio import audio, encode, golden
from kpstudio.config import Project
from kpstudio.render import contact_sheet, render_frames
from kpstudio.schema import Scene, load_scene
from kpstudio.validate import validate_scene


@dataclass
class Report:
    ok: bool = True
    lines: list[str] = field(default_factory=list)

    def add(self, line: str) -> None:
        self.lines.append(line)

    def fail(self, line: str) -> "Report":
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
    def of(cls, project: Project, scene: Scene) -> "Paths":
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
    issues = validate_scene(scene, project.root, project.canvas)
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
    return _frames(project, ref)[1]


def _frames(project: Project, ref: str) -> tuple[Scene, Report]:
    scene, report = check(project, ref)
    if not report.ok:
        return scene, report
    paths = Paths.of(project, scene)
    t0 = time.perf_counter()
    count = render_frames(scene, project.root, paths.frames)
    contact_sheet(scene, paths.frames, paths.contact)
    report.add(f"{count} frames in {time.perf_counter() - t0:.1f}s; contact sheet {rel(project, paths.contact)}")
    return scene, report


def make(project: Project, ref: str) -> Report:
    scene, report = _frames(project, ref)
    if not report.ok:
        return report
    paths = Paths.of(project, scene)
    t0 = time.perf_counter()
    audio.mix(scene, project.root, paths.mix)
    paths.work.mkdir(parents=True, exist_ok=True)
    mp4, gif = paths.work / f"{scene.id}.mp4", paths.work / f"{scene.id}_preview.gif"
    encode.encode_mp4(paths.frames, paths.mix, mp4, scene.canvas.fps, scene.canvas.output)
    gw = project.gif["width"]
    gh = gw * scene.canvas.h // scene.canvas.w
    encode.encode_gif(paths.frames, gif, scene.canvas.fps, project.gif["fps"], (gw, gh))
    report.add(f"audio + MP4 + GIF in {time.perf_counter() - t0:.1f}s")
    locked = [f.name for f in (mp4, gif) if not encode.swap_into(f, paths.exports / f.name)]
    if locked:
        report.fail(f"Open in another program, not replaced: {', '.join(locked)}. "
                    f"New files wait in {rel(project, paths.work)}; close the player and run make again.")
    else:
        report.add(f"exported to {rel(project, paths.exports)}")
    diffs = golden.compare(scene, paths.frames, paths.mix)
    if diffs is not None:
        report.add("golden: match" if not diffs else "golden: CHANGED - " + "; ".join(diffs))
    return report


def save_golden(project: Project, ref: str) -> Report:
    """Render frames and the mix, then store their hashes as this short's golden.json."""
    scene, report = _frames(project, ref)
    if not report.ok:
        return report
    paths = Paths.of(project, scene)
    audio.mix(scene, project.root, paths.mix)
    report.add(f"golden saved to {rel(project, golden.save(scene, paths.frames, paths.mix))}")
    return report
