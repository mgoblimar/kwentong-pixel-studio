"""Dances from a reference video, with a made-up dancer: no MediaPipe, no Modal, nobody's video."""

import json
import math
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from kpstudio import dance, make, post, rigs, workflow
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
