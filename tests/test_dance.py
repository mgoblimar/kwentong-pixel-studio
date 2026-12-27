"""Dances from a reference video, with a made-up dancer: no MediaPipe, no Modal, nobody's video."""

import json
import math
import os
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from kpstudio import dance, dance_check, make, post, rigs, workflow
from kpstudio.render import make_context
from kpstudio.schema import load_scene

FPS, SECONDS, SIZE = 30, 4, (320, 240)           # two rounds a second apart: 120 BPM
NOTE = "---\nseries: Demo\nstatus: scripted\nslug: 01-test\n---\n# 01 Test\n\n**Hook (first second):** He dances.\n"
RIG = {"type": "person", "leg": 16, "arm": 18, "chest": [0, 12], "neck": [0, 16], "face": [1, -7, 11, 10], "stiff": True, "feet_gap": 8,
       "head": {"image": "assets/box.png", "pivot": [5, 19]}, "body": {"image": "assets/box.png", "pivot": [5, 19]},
       "colors": {k: [200, 100, 50, 255] for k in ("skin", "skin_far", "sleeve", "sleeve_far", "leg", "leg_far", "shoe", "shoe_far", "sole")}}


def body(t: float, x: float = 100) -> list:
    """A front view: hands swing up and down twice a second, the foot on the right kicks once a second."""
    p = [[x, 60, 0, 1.0] for _ in range(33)]
    swing, kick = 30 * math.cos(2 * math.pi * 2 * t), max(0, math.sin(2 * math.pi * t)) * 20
    for i, (dx, y, z) in {7: (4, 58, 0), 8: (-4, 58, 0), 11: (12, 80, 0), 12: (-12, 80, 0), 13: (22, 95, 0), 14: (-22, 95, 0),
                          15: (24, 100 + swing, -5), 16: (-24, 100 - swing, -5), 23: (8, 120, 0), 24: (-8, 120, 0), 25: (10, 150 - kick / 2, 0),
                          26: (-9, 150, 0), 27: (8, 180 - kick, 0), 28: (-8, 180, 0)}.items():
        p[i] = [x + dx, y, z, 1.0]
    return p


def fake_tracker(people: int = 1, lost=None):
    calls = []

    def track(project, what, video, out, *rest):
        calls.append(what)
        if what == "people":
            data = {"frame": 0, "boxes": [[60 + 100 * n, 40, 140 + 100 * n, 190] for n in range(people)]}
        else:
            data = {"fps": FPS, "size": SIZE, "lost_s": lost, "points": [body(i / FPS) for i in range(FPS * SECONDS)]}
        open(out, "w").write(json.dumps(data))
    track.calls = calls
    return track


@pytest.fixture
def short(project, make_short):
    folder = make_short()
    note = project.root / "vault" / "Demo" / "Shorts" / "01 Test.md"
    note.parent.mkdir(parents=True)
    note.write_text(NOTE)
    (project.root / "assets/rigs").mkdir()
    (project.root / "assets/rigs/box.json").write_text(json.dumps(RIG))
    (folder / "ref").mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=gray:s={SIZE[0]}x{SIZE[1]}:r={FPS}:d={SECONDS}",
                    str(folder / "ref/reference.mp4")], check=True)
    return folder


def test_extract_picks_a_dancer_then_writes_a_dance_any_rig_can_use(project, short):
    track = fake_tracker(people=2)
    run = lambda **more: dance.extract(project, "01-test", rigs="box", tracker=track, **more)
    asked = run()
    assert not asked.ok and "--person 1 to 2" in asked.text() and not (short / "dance.json").exists()
    with pytest.raises(dance.DanceError, match="no person 3"):
        run(person=3)
    tempo = run(person=1)
    assert not tempo.ok and "120" in tempo.text() and "--bpm" in tempo.text()
    done = run(person=1, counts=8, start=0, post_bpm=170, credit={"handle": "@someone", "link": "https://example.com/v"})
    assert done.ok and "8 beats at 120 BPM" in done.text() and "GUESSED" not in done.text() and "WARN that is +42%" in done.text()
    assert track.calls == ["people", "track"]                    # both kept for the next run
    data = json.loads((short / "dance.json").read_text())
    assert data["format"] == 2 and len(data["samples"]) == 8 * 8 + 1 and data["samples"][0] == data["samples"][-1]
    assert (short / "ref/sheet.png").is_file()

    data["overrides"] = [{"beats": [2, 2], "set": {"near": [70, 30]}}]
    dance.write_file(short / "dance.json", data)
    again = run(person=1, counts=8, start=0)                       # credit, posting tempo and overrides are kept
    kept = json.loads((short / "dance.json").read_text())
    assert again.ok and kept["source"]["handle"] == "@someone" and kept["overrides"] == data["overrides"] and kept["post_bpm"] == 170
    assert rigs.pose_at(project.root, short / "dance.json", "box", 1)[1]["near"] == (70, 30)


def test_lost_dancer_old_file_and_missing_video_stop_with_a_reason(project, short):
    lost = dance.extract(project, "01-test", person=1, counts=8, rigs="box", tracker=fake_tracker(2, lost=1.5))
    assert not lost.ok and "lost at 1.5 s" in lost.text()
    (short / "dance.json").write_text('{"beats": 16, "poses": []}')
    with pytest.raises(dance.DanceError, match="left alone"):
        dance.extract(project, "01-test", rigs="box", tracker=fake_tracker())
    with pytest.raises(dance.DanceError, match="no rig 'nobody'"):
        dance.extract(project, "01-test", name="b", rigs="nobody", tracker=fake_tracker())
    (short / "ref/reference.mp4").unlink()
    with pytest.raises(dance.DanceError, match="no video"):
        dance.extract(project, "01-test", name="b", rigs="box", tracker=fake_tracker())


def points():
    arr, good = dance.filled({"fps": FPS, "points": [body(i / FPS) for i in range(FPS * SECONDS)]}, loop=True)
    return arr


def test_movement_has_no_size_and_mirror_swaps_sides():
    arr = points()
    small = arr.copy()
    small[:, :, :3] *= 0.5
    a, b, m = dance.movement(arr, FPS, loop=True), dance.movement(small, FPS, loop=True), dance.movement(arr, FPS, mirror=True, loop=True)
    assert np.allclose(a["right"]["hand"], b["right"]["hand"]) and np.allclose(a["hip"], b["hip"])
    assert a["right"]["foot"][:, 1].max() > 0.2 and a["left"]["foot"][:, 1].max() < 0.02      # only the right foot kicks
    assert np.allclose(m["left"]["foot"][:, 1], a["right"]["foot"][:, 1])


def test_tempo_from_motion_and_sound(tmp_path):
    assert any(abs(b - 120) < 3 or abs(b - 240) < 3 for _, b, _ in dance.from_motion(points(), FPS)[:3])
    t = np.arange(22050 * 8) / 22050
    clicks = 0.8 * np.sin(2 * np.pi * 1000 * t) * (((t - 0.2) % (60 / 150)) < 0.02)
    from tests.conftest import write_wav
    write_wav(tmp_path / "click.wav", clicks, 22050)
    bpm, start, others = dance.from_sound(tmp_path / "click.wav")
    assert not others and abs(bpm - 150) < 1 and min(abs(start - 0.2), abs(start + 0.4 - 0.2)) < 0.05


def flat(**more) -> dict:
    s = {"hip": [0, 1], "lean": [0, -1], "tilt": 0, "right": {"hand": [0.3, 0.8], "bend": 0, "depth": -0.5, "foot": [0.1, 0], "knee": 0, "sure": 1},
         "left": {"hand": [-0.3, 0.8], "bend": 0, "depth": 0, "foot": [-0.1, 0], "knee": 0, "sure": 1}}
    for side, change in more.items():
        s[side] = {**s[side], **change}
    return s


def arranged(samples: list[dict], **rig):
    full = {**rigs.DEFAULTS, **RIG, "name": "box", **rig}
    return rigs.arrange({"samples": samples, "per_beat": 8, "beats": 1}, full)


def test_rules_keep_the_face_clear_and_hands_and_feet_apart():
    poses, did = arranged([flat(right={"hand": [0.1, -0.5]}), flat(right={"hand": [0, 0.6]}, left={"hand": [0, 0.6]})])
    ox, oy, rx, ry = RIG["face"]
    p = poses[0]
    assert ((p["near"][0] - p["neck"][0] - ox) / rx) ** 2 + ((p["near"][1] - p["neck"][1] - oy) / ry) ** 2 >= 0.999 and did["faces"] == [1]
    assert math.dist(poses[1]["near"], poses[1]["far"]) >= rigs.DEFAULTS["hands_gap"] - 0.01
    assert all(q["nfoot"][0] - q["ffoot"][0] >= RIG["feet_gap"] - 0.01 for q in poses)


def test_an_arm_changes_layer_only_while_the_hand_is_clear_of_the_body():
    path = [-0.9 + 1.8 * i / 23 for i in range(24)]                # the far hand goes across at chest height, its depth jitters
    poses, _ = arranged([flat(left={"hand": [x, 0.3], "depth": 0.3 * (-1) ** i - 0.13}) for i, x in enumerate(path)])
    front = [p["far_front"] for p in poses]
    assert not front[0] and front[-1] and sum(a != b for a, b in zip(front, front[1:])) == 1


def test_draw_puts_the_character_on_the_canvas(project, short):
    dance.extract(project, "01-test", counts=8, start=0, rigs="box", tracker=fake_tracker())
    ctx, canvas = make_context(load_scene(short / "scene.json"), project), Image.new("RGBA", (135, 240))
    rigs.draw(ctx, canvas, "box", short / "dance.json", 3.3, 60, 200)
    x0, y0, x1, y1 = canvas.getbbox()
    assert y1 in (200, 201) and 25 < x0 < 60 < x1 < 95
    flipped = Image.new("RGBA", (135, 240))
    rigs.draw(ctx, flipped, "box", short / "dance.json", 11.3, 60, 200, scale=2, flip=True)     # it repeats every 8 beats
    assert flipped.getbbox()[3] > 198 and flipped.getbbox()[3] - flipped.getbbox()[1] == 2 * (y1 - y0)


def test_credit_comes_from_the_file_and_never_replaces_one_written_by_hand(project, make_short, tmp_path):
    folder = make_short()
    scene = load_scene(folder / "scene.json")
    assert dance.credit_line(folder) == ""
    (folder / "dance.json").write_text('{"poses": []}')
    ok, line = post.write(project, scene, tmp_path)                 # [post] is off in the tests: nothing is written
    assert ok and not (tmp_path / "post.md").exists()
    (tmp_path / "post.md").write_text("# 01 Test\n\n**Title:** T\n")
    assert "credit line updated" in post.write(project, scene, tmp_path, force=False)[1]
    assert "TODO, dancer not known" in (tmp_path / "post.md").read_text()
    (folder / "dance.json").write_text('{"source": {"dancer": "Ana", "handle": "@ana", "link": "https://example.com/v"}}')
    post.write(project, scene, tmp_path, force=False)
    text = (tmp_path / "post.md").read_text()
    assert "**Dance credit:** dance by Ana @ana (https://example.com/v)" in text and "TODO" not in text and "**Title:** T" in text
    (folder / "dance.json").write_text('{"source": {}}')
    assert "updated" not in post.write(project, scene, tmp_path, force=False)[1] and "@ana" in (tmp_path / "post.md").read_text()


@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_make_commits_the_dance_and_warns_without_a_credit(project, short):
    git = lambda *a: subprocess.run(["git", "-C", str(project.root), *a], check=True, capture_output=True, text=True).stdout
    git("init", "-q")
    git("config", "user.name", "t")
    git("config", "user.email", "t@t")
    (short / "dance.json").write_text('{"source": {}}')
    report = make.make(project, "01-test")
    assert report.ok and "dancer is not credited" in report.text()
    tracked = git("ls-files")
    assert "shorts/demo/01-test/dance.json" in tracked and "ref/" not in tracked
    assert short / "dance.json" in workflow.sources(short)


def test_preview_approval_and_what_a_later_run_keeps(project, short):
    run = lambda **more: dance.extract(project, "01-test", tracker=fake_tracker(2), **more)
    path = short / "dance.json"
    first = run(person=2, counts=8, start=0.1, post_bpm=120, rigs="box", mirror=True)
    assert first.ok and "not approved yet" in first.text() and dance_check.unapproved(short) == ["dance.json"]
    movie = short / "ref/preview.mp4"
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,duration", "-of", "json", str(movie)],
                                     capture_output=True, check=True).stdout)["streams"]
    assert {s["codec_type"] for s in info} == {"video", "audio"} and (info[0]["width"], info[0]["height"]) == (640 + 288, 480)
    assert abs(float(info[0]["duration"]) - 8) < 0.1                    # 8 beats at 120, twice because it loops
    assert not list((short / "ref").glob("*.part*"))

    assert dance_check.approve(project, "01-test").ok and dance_check.unapproved(short) == []
    os.utime(path, (1000, 1000))
    credited = run(credit={"handle": "@someone"})                       # nothing else given: the same dance, still approved
    data = json.loads(path.read_text())
    assert credited.ok and data["source"]["handle"] == "@someone" and (data["person"], data["mirror"], data["confirmed"]) == (2, True, True)
    assert dance_check.approved(data) and path.stat().st_mtime == 1000

    data["overrides"] = [{"beats": [2, 2], "set": {"tilt": 9}}]          # a change by hand needs a new look and a new approval
    dance.write_file(path, data)
    assert dance_check.unapproved(short) == ["dance.json"]
    refused = dance_check.approve(project, "01-test")
    assert not refused.ok and "make the preview again" in refused.text()
    assert dance_check.make_preview(project, "01-test").ok
    assert not dance_check.approve(project, "01-test", seen="older").ok
    assert dance_check.approve(project, "01-test").ok and dance_check.reopen(project, "01-test").ok
    assert dance_check.unapproved(short) == ["dance.json"]


def test_clicks_land_on_the_beats():
    clicks = dance_check.click_track(4, 170, 2)
    loud = np.flatnonzero(np.abs(clicks) > 0.05)
    starts = loud[np.r_[True, np.diff(loud) > 2000]] / dance_check.RATE
    assert np.allclose(starts, np.arange(4) * 60 / 170, atol=0.002)


def test_dance_tab_walks_from_video_to_approval(project, short, monkeypatch):
    from test_gallery import client_for
    monkeypatch.setattr(dance.extract, "__defaults__", (*dance.extract.__defaults__[:-1], fake_tracker(2)))
    with (project.root / "kpstudio.toml").open("a") as toml:
        toml.write('[dance]\nrigs = ["box"]\n')
    client, act = client_for(project), "/action/demo/01-test/"
    post = lambda what, **form: client.post(act + what, data=form).json()
    page = lambda: client.get("/short/demo/01-test").text
    assert "Read the video" in page()
    assert not post("dance")["ok"] and "2 people found. Which one" in page()
    assert "tempo is needed" in post("dance", person="1", rigs="box")["text"] and "Make the dance" in page()
    assert not post("dance", person="1", counts="x")["ok"] and not post("dance", person="1", bpm="nan")["ok"]
    form = {"person": "1", "counts": "8", "start": "0.1", "rigs": "box", "handle": "<b>@x</b>"}
    assert post("dance", **form)["ok"]
    text = page()
    assert "Approve dance" in text and "preview.mp4?v=" in text and "&lt;b&gt;@x" in text and "No posting tempo yet" in text
    assert post("dance", **{**form, "handle": ""})["ok"] and "not credited yet" in page()          # a cleared credit is gone
    assert client.get("/dance/media/demo/01-test/preview.mp4").status_code == 200
    for hidden in ("reference.mp4", "track-1.json", "..%2Fscene.json"):
        assert client.get(f"/dance/media/demo/01-test/{hidden}").status_code == 404
    assert post("dance-approve")["ok"] and "Approve dance" not in page() and "Approved dances (1)" in page()
    assert post("dance-reopen")["ok"] and "Approve dance" in page()
    (short / "dance.json").write_text("{broken")
    assert "cannot be read" in page()


def test_notes_name_what_looks_wrong(project, short):
    dance.extract(project, "01-test", person=1, bpm=120, beats=5, start=0.1, post_bpm=170, rigs="box", tracker=fake_tracker())
    path = short / "dance.json"
    data = json.loads(path.read_text())
    data["samples"][-1]["right"]["hand"] = [-0.9, -0.9]
    data["samples"][9]["left"]["foot"] = [-0.9, 0]
    dance.write_file(path, data)
    text = "\n".join(dance_check.notes(project, path, data))
    for part in ("+42%", "jumps when the dance starts over", "foot slides along the floor on beats 2", "not credited"):
        assert part in text, text


def add_rig(project, name: str, **data) -> dict:
    (project.root / "assets/rigs" / f"{name}.json").write_text(json.dumps(data))
    return rigs.load(project.root, name)


def test_sprite_bounces_on_the_beat_while_its_floor_stands_still(project, short):
    rig = add_rig(project, "cat", type="sprite", image="assets/box.png", foot=5, give=[6, 14], bounce=4)
    level = {"samples": [flat()] * 9, "per_beat": 8, "beats": 1}             # a dancer who keeps level
    poses, _ = rigs.arrange(level, rig)
    assert round(poses[0]["down"]) == 4 and round(poses[4]["down"]) == 0
    ctx = rigs.lone_context(project, short)
    box = ctx.img("assets/box.png").getbbox()
    on, off = (rigs.picture(ctx, rig, poses[i]).getbbox() for i in (0, 4))
    assert on[3] == off[3] == rig["at"][1] + 1 and on[1] == off[1] + 4 and off[3] - off[1] == box[3] - box[1]
    with pytest.raises(dance.DanceError, match="missing foot, give"):
        add_rig(project, "bad", type="sprite", image="assets/box.png")


def test_skirt_reaches_the_floor_and_follows_a_kick(project, short):
    rig = add_rig(project, "gown", **{**RIG, "skirt": True, "legs": False, "body": {"image": "assets/box.png", "pivot": [5, 4]}})
    ctx = rigs.lone_context(project, short)
    look = lambda s: rigs.skirted(ctx.img("assets/box.png"), rig, arranged([s], skirt=True)[0][0], 0).getbbox()
    rest, kick = look(flat()), look(flat(right={"foot": [0.8, 0.4]}))
    assert rest[3] == kick[3] == rig["at"][1] and kick[2] > rest[2] + 2


def test_a_rig_like_another_follows_its_changes(project, short):
    add_rig(project, "twin", like="box", colors={"skin": [1, 2, 3, 255]})
    twin = rigs.load(project.root, "twin")
    assert twin["leg"] == RIG["leg"] and twin["colors"]["skin"] == [1, 2, 3, 255] and twin["colors"]["leg"] == RIG["colors"]["leg"]
    before = rigs.stamps(project.root, "twin")
    os.utime(project.root / "assets/rigs/box.json", (1000, 1000))
    assert rigs.stamps(project.root, "twin") != before
    for bad in ("nobody", "twin"):
        with pytest.raises(dance.DanceError, match="like names a rig"):
            add_rig(project, "third", like=bad)


def fake_dwpose(sent: list):
    """What Modal would give back: the made-up dancer in a picture of the size that was sent, without depth."""
    def remote(clip: bytes, first: int, box: list):
        sent.append((clip, box))
        return {"fps": FPS, "size": SIZE, "lost_s": None, "points": [[[x, y, 0, v] for x, y, _, v in body(i / FPS)] for i in range(FPS * SECONDS)]}
    return remote


def test_dwpose_sends_only_after_a_yes_and_once(project, short):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=gray:s={SIZE[0]}x{SIZE[1]}:r={FPS}:d={SECONDS}", "-f", "lavfi",
                    "-i", f"sine=440:d={SECONDS}", "-metadata", "title=secret", str(short / "ref/reference.mp4")], check=True)
    sent = []
    run = lambda **more: dance.extract(project, "01-test", rigs="box", tracker=fake_tracker(), remote=fake_dwpose(sent), **more)
    assert run(counts=8, start=0).ok
    before = (short / "dance.json").read_text()
    blind = lambda clip, first, box: {"fps": FPS, "size": SIZE, "lost_s": 0, "points": [None] * (FPS * SECONDS)}
    with pytest.raises(dance.DanceError, match="only 0%"):
        dance.extract(project, "01-test", tracker=fake_tracker(), remote=blind, pose="dwpose", send=True)
    assert (short / "dance.json").read_text() == before and not list((short / "ref").glob("*dwpose*"))     # nothing kept
    asked = run(pose="dwpose")
    assert not asked.ok and "nothing was sent" in asked.text() and "7 days" in asked.text() and not sent
    done = run(pose="dwpose", send=True)
    data = json.loads((short / "dance.json").read_text())
    assert done.ok and "DWPose: found" in done.text() and data["tracker"] == "dwpose" and data["confirmed"] and len(sent) == 1
    (short / "ref/sent.mkv").write_bytes(sent[0][0])
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:format_tags", "-of", "json", str(short / "ref/sent.mkv")],
                           capture_output=True, text=True).stdout
    (short / "ref/sent.mkv").unlink()
    assert "audio" not in probe and "secret" not in probe
    points = json.loads(dance.track_file(short / "ref", data).read_text())["points"]
    assert points[3][15][2] == -5 and points[3][0][2] == 0               # depth of the hands is the local one

    assert run(post_bpm=130).ok and run(pose="local").ok and run(pose="dwpose").ok and len(sent) == 1     # kept, nothing sent again
    dance.track_file(short / "ref", data).unlink()
    gone = run()
    assert not gone.ok and "nothing was sent" in gone.text() and len(sent) == 1


def test_dwpose_keeps_to_one_dancer():
    modal = pytest.importorskip("modal")
    from kpstudio import dance_modal
    assert modal and dance_modal.overlap([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(1 / 3)
    at = lambda x: np.array([[x, 10 + 10 * i] for i in range(17)], float)
    boxes, seen = [[80, 0, 120, 180], [280, 0, 320, 180]], []

    def pose(frame, box):
        seen.append(box)
        return at(frame), np.full(17, 0.9)
    him = dance_modal.Follower(lambda frame: boxes, pose, [270, 0, 330, 190])
    first = him.step(300)
    assert first[11][:2] == [300, 60] and first[16][3] == 0.9 and first[1][3] == 0 and seen[0] == boxes[1]
    assert him.step(100) is None and him.step(302)[0][0] == 302          # a jump to the other one does not count

    unsure = np.full(17, 0.9)
    unsure[15:] = 0.1                                                      # the feet: the box may not close above them at once
    alone = dance_modal.Follower(lambda frame: [], lambda frame, box: (at(frame), unsure), [270, 0, 330, 190])
    alone.step(300)
    assert alone.step(310) and alone.box[3] > 180 and alone.box[0] > 270


def test_web_upload_checks_the_video(project, short):
    from test_gallery import client_for
    client, clip = client_for(project), (short / "ref/reference.mp4").read_bytes()
    (short / "ref/reference.mp4").unlink()

    def send(name, content, **headers):
        return client.post("/dance/add", data={"short": "demo/01-test"}, files={"video": (name, content)}, headers=headers).json()
    assert "Add a dance video" in client.get("/short/demo/01-test").text and "Read the video" not in client.get("/short/demo/01-test").text
    assert "choose a video (" in send("notes.txt", b"x")["text"] and "cannot be read" in send("bad.mp4", b"not a video")["text"]
    listing = b"#EXTM3U\n#EXTINF:1,\nhttp://127.0.0.1:9/x.ts\n"
    assert "cannot be read" in send("list.mp4", listing)["text"] and not list((short / "ref").iterdir())
    good = send("..\\..\\My Dance (1).MP4", clip)
    assert good["ok"] and [p.name for p in (short / "ref").iterdir()] == ["my-dance-1.mp4"], good
    assert "already there" in send("My Dance (1).mp4", clip)["text"] and "Read the video" in client.get("/short/demo/01-test").text
    assert send("preview.mp4", clip)["ok"] and (short / "ref/video-preview.mp4").is_file()
    with (project.root / "kpstudio.toml").open("a") as toml:
        toml.write("[dance]\nupload_mb = 0.001\nupload_s = 1\n")
    assert "over 0.001 MB" in send("big.mp4", clip)["text"] and not (short / "ref/big.mp4").exists()
    assert client.post("/dance/add", data={"short": "demo/01-test"}).json()["text"] == "error: choose a video first"

    subprocess.run(["git", "init", "-q", str(project.root)], check=True)
    assert "does not ignore" in send("other.mp4", clip)["text"]
