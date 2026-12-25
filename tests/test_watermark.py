import subprocess

from PIL import Image

from kpstudio import encode, watermark
from kpstudio.audio import mix
from kpstudio.render import render_frames
from kpstudio.schema import load_scene

from conftest import scene_dict


def load(make_short, **extra):
    return load_scene(make_short({**scene_dict(), **extra}) / "scene.json")


def test_off_by_default_and_scene_overrides_project(project, make_short, tmp_path):
    assert watermark.write_overlay(watermark.options(project, load(make_short)), (1080, 1920), tmp_path / "w.png") is None
    project.settings["watermark"] = {"text": "MY SHOW", "x": 0.5}
    assert watermark.options(project, load(make_short, watermark={"x": 0.2}))["x"] == 0.2
    assert watermark.options(project, load(make_short, watermark=False))["text"] == ""


def test_overlay_stays_inside_the_frame(tmp_path):
    opts = {**watermark.DEFAULTS, "text": "a long channel name", "scale": 99, "x": 1.0, "y": 1.0}
    im = Image.open(watermark.write_overlay(opts, (270, 480), tmp_path / "w.png"))
    assert im.size == (270, 480) and im.getbbox()[2] <= 270 and im.getbbox()[3] <= 480


def test_round_logo_sits_left_of_the_text(project, make_short, tmp_path):
    Image.new("RGB", (16, 16), (255, 0, 0)).save(project.root / "logo.png")
    project.settings["watermark"] = {"text": "MY SHOW", "logo": "logo.png", "logo_scale": 3, "logo_opacity": 0.4}
    opts = watermark.options(project, load(make_short))
    im = Image.open(watermark.write_overlay(opts, (270, 480), tmp_path / "w.png"))
    x, y, _, y1 = im.getbbox()
    assert im.getpixel((x + 24, (y + y1) // 2)) == (255, 0, 0, 102)      # logo color at its own opacity
    assert im.getpixel((x, y))[3] == 0                                   # corners are cut off
    assert y1 - y == 48
    alone = watermark.write_overlay({**opts, "text": ""}, (270, 480), tmp_path / "l.png")
    assert Image.open(alone).getbbox()[2] - Image.open(alone).getbbox()[0] == 48


def test_mp4_and_gif_carry_the_mark(project, make_short, tmp_path):
    shots = scene_dict()["shots"]                        # a close-up in the middle changes the frame size
    shots[0]["end_s"], shots[1]["start_s"] = 0.5, 1.0
    close = {**shots[1], "id": "close", "start_s": 0.5, "end_s": 1.0, "canvas": {"w": 90, "h": 160, "scale": 12, "fps": 30}}
    scene = load(make_short, shots=[shots[0], close, shots[1]])
    render_frames(scene, project, tmp_path / "frames")
    sound = mix(scene, project, tmp_path / "mix.wav")
    opts = {**watermark.DEFAULTS, "text": "MY SHOW", "opacity": 1, "y": 0.2, "owner": "Me"}
    mark = watermark.write_overlay(opts, (270, 480), tmp_path / "w.png")
    box = Image.open(mark).getbbox()
    encode.encode_mp4(tmp_path / "frames", sound, tmp_path / "a.mp4", 30, (270, 480), mark, watermark.tags(opts))
    encode.encode_gif(tmp_path / "frames", tmp_path / "a.gif", 30, 15, (270, 480), mark)
    for name in ("a.mp4", "a.gif"):
        for at in ("0.2", "0.7", "1.8"):                 # before, during and after the close-up
            (tmp_path / "f.png").unlink(missing_ok=True)  # a seek past the end writes nothing
            encode.ffmpeg("-ss", at, "-i", str(tmp_path / name), "-frames:v", "1", str(tmp_path / "f.png"))
            assert Image.open(tmp_path / "f.png").convert("L").crop(box).getextrema()[1] > 200, (name, at)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags=artist", "-of",
                            "csv=p=0", str(tmp_path / "a.mp4")], capture_output=True, text=True).stdout
    assert probe.startswith("2.0") and "Me" in probe
