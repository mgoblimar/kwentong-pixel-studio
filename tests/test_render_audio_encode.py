import wave

import numpy as np
from PIL import Image

from kpstudio import encode
from kpstudio.audio import gain_curve, mix
from kpstudio.render import actor_position, apply_camera, contact_sheet, render_frames
from kpstudio.schema import Actor, Shot, load_scene

from conftest import scene_dict


def test_path_with_ease_out_reaches_both_ends():
    actor = Actor(id="a", sprite="x.png", path=((0, 0, 5), (2, 100, 5)), ease="out")
    shot = Shot(id="s", start_s=4.0, end_s=6.0, actors=(actor,))
    assert actor_position(actor, shot, 4.0) == (0, 5)
    assert actor_position(actor, shot, 6.5) == (100, 5)
    x, _ = actor_position(actor, shot, 5.0)
    assert x > 50          # ease out runs ahead of linear


def test_camera_without_shake_returns_same_image():
    im = Image.new("RGBA", (8, 8), (1, 2, 3, 255))
    assert apply_camera(im, {}, 7) is im
    assert apply_camera(im, {"shake": 1}, 7).size == (8, 8)


def test_gain_keys_are_linear_and_a_repeated_time_steps():
    t = np.array([0.0, 5.0, 9.999, 10.0, 12.0])
    g = gain_curve([[0, 0.2], [10, 0.4], [10, 0.8]], t)
    assert np.allclose(g, [0.2, 0.3, 0.39998, 0.8, 0.8])


def test_frames_mixed_canvas_and_contact_sheet(project, make_short):
    data = scene_dict()
    data["shots"][1].update(canvas={"w": 90, "h": 160, "scale": 12, "fps": 30}, note="close-up")
    folder = make_short(data)
    scene = load_scene(folder / "scene.json")
    assert render_frames(scene, project.root, folder / "frames") == 60
    assert Image.open(folder / "frames" / "0000.png").size == (135, 240)
    assert Image.open(folder / "frames" / "0059.png").size == (90, 160)
    sheet = contact_sheet(scene, folder / "frames", folder / "render" / "contact.png")
    assert sheet.is_file()


def read_pcm(path):
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2")


def test_mix_length_and_limiter(project, make_short):
    data = scene_dict()
    folder = make_short(data)
    quiet = read_pcm(mix(load_scene(folder / "scene.json"), project.root, project.root / "q.wav"))
    assert len(quiet) == 2 * 44100
    assert abs(int(np.abs(quiet).max()) - int(0.25 * 32767)) <= 1      # quiet mix is not boosted
    data["audio"]["tracks"] = [{"file": "assets/tone.wav", "gain": 3.0}]
    loud = read_pcm(mix(load_scene(make_short(data) / "scene.json"), project.root, project.root / "l.wav"))
    assert abs(int(np.abs(loud).max()) - int(0.89 * 32767)) <= 1       # loud mix is limited to 0.89


def test_swap_reports_a_locked_destination(tmp_path, monkeypatch):
    monkeypatch.setattr(encode, "SWAP_TRIES", 1)
    src, dest = tmp_path / "new.mp4", tmp_path / "out" / "old.mp4"
    dest.parent.mkdir()
    src.write_bytes(b"new")
    dest.write_bytes(b"old")
    with open(dest, "rb"):                      # a player holding the file open
        locked = not encode.swap_into(src, dest)
    if locked:                                  # Windows: keep the new file, report it
        assert src.read_bytes() == b"new" and dest.read_bytes() == b"old"
    assert encode.swap_into(src, dest) and dest.read_bytes() == b"new"
