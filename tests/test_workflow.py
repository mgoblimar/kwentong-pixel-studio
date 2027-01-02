"""The next step a short's files ask for, from idea to posted."""

import json
import os

from kpstudio import golden, shorts, vault, workflow
from kpstudio.hook import HOOK_FILE

from conftest import scene_dict
from test_phase3 import NOTE, add_note


def test_next_step_follows_the_files(project, make_short):
    note = add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test"), "01 Test.md")
    folder = project.root / "shorts" / "demo" / "01-test"
    out = project.root / "exports" / "demo" / "01-test"

    def now():
        flow = workflow.flow(project, shorts.details_of(project, shorts.resolve(project, "01-test"), strict=False))
        return flow.now, flow.action

    def write(path, text="x", age=0):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.utime(path, (1_800_000_000 - age,) * 2)

    assert now() == ("script", "hook")
    write(folder / HOOK_FILE, '{"level": "pass", "hook": "an older line"}')
    assert now() == ("script", "hook")                       # the verdict is about another hook line
    write(folder / HOOK_FILE, '{"level": "pass", "hook": "He struts through a mall."}')
    assert now() == ("script", "status:scripted")
    vault.set_fields(note, {"status": "scripted"})
    assert now() == ("script", "new")
    write(folder / "scene.json", "{broken")
    assert now() == ("script", "validate")
    make_short(scene_dict(shots=[{"id": "a", "start_s": 0, "end_s": 2}]))
    assert now() == ("art", "art")                           # scaffolded, nothing drawn in it
    make_short()
    os.utime(folder / "scene.json", (1_800_000_000 - 500,) * 2)
    assert now() == ("animate", "frames")
    write(folder / "render" / "contact.png", age=400)
    assert now() == ("animate", "make")
    write(out / "01-test.mp4", age=300)
    assert now() == ("animate", "status:animated")
    vault.set_fields(note, {"status": "animated"})
    assert now() == ("review", "golden")
    write(folder / "golden.json", age=200)
    assert now() == ("ready", "post")
    write(out / "post.md", age=200)
    assert now() == ("posted", "posted:youtube")

    write(out / "01-test.mp4", age=100)                      # made again after the approval
    assert now() == ("review", "golden")
    vault.add_log(note, "2026-12-22 10:00 make: 2s, 60 frames, golden match")
    assert now() == ("posted", "posted:youtube")
    os.utime(folder / "scene.json", (1_800_000_000,) * 2)    # edited after the video
    assert now() == ("animate", "frames")
    vault.set_fields(note, {"posted_youtube": "2026-12-22", "facebook_status": "scheduled"})
    assert now() == ("posted", "posted:tiktok")              # out on one platform, so an edited scene no longer matters
    vault.set_fields(note, {"posted_tiktok": "yes"})
    assert now() == ("posted", "")                           # Facebook goes out by itself: nothing to press
    vault.set_fields(note, {"posted_facebook": "2026-12-23 10:00"})
    assert now() == ("", "")


def test_approval_follows_the_video_not_file_times(project, make_short):
    make_short()
    add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test"), "01 Test.md")
    saved = project.root / "shorts" / "demo" / "01-test" / "golden.json"
    video = project.root / "exports" / "demo" / "01-test" / "01-test.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)

    def approved(video_age):
        os.utime(saved, (1_800_000_000 - 200,) * 2)
        os.utime(video, (1_800_000_000 - video_age,) * 2)
        return workflow.approved(shorts.details_of(project, shorts.resolve(project, "01-test"), strict=False))

    video.write_bytes(b"approved")
    saved.write_text(json.dumps({"video": golden.video_hash(video)}), encoding="utf-8")
    assert approved(video_age=300) and approved(video_age=100)              # copied to another machine later
    video.write_bytes(b"another video")
    assert not approved(video_age=300) and not approved(video_age=100)      # another video, even with an older time
    saved.write_text(json.dumps({"video": ""}), encoding="utf-8")
    assert not approved(video_age=300)                                      # approved before any video was exported
    saved.write_text("{}", encoding="utf-8")
    assert approved(video_age=300) and not approved(video_age=100)          # an older golden.json: file times


def test_a_git_pull_does_not_make_an_approved_video_old(project, make_short):
    folder = make_short()
    video = project.root / "exports" / "demo" / "01-test" / "01-test.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"video")
    os.utime(video, (1_800_000_000 - 300,) * 2)
    os.utime(folder / "scene.json", (1_800_000_000,) * 2)                  # a pull: newer than the video, same content
    assert workflow.outdated(folder, video)                                # not approved: only file times to go by
    saved = {"video": golden.video_hash(video), "sources": golden.sources_hash(workflow.sources(folder))}
    (folder / "golden.json").write_text(json.dumps(saved), encoding="utf-8")
    assert not workflow.outdated(folder, video)
    scene = folder / "scene.json"
    text = scene.read_bytes().replace(b"\r\n", b"\n")
    scene.write_bytes(text.replace(b"\n", b"\r\n"))                        # other line ends are no change
    assert not workflow.outdated(folder, video)
    scene.write_bytes(text + b"\n")                                       # a real edit is
    os.utime(scene, (1_800_000_000 - 900,) * 2)
    assert workflow.outdated(folder, video)
