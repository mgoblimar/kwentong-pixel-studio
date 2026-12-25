"""Every frame must survive encoding, also where the canvas size changes between shots."""

import subprocess

import numpy as np
from PIL import Image

from kpstudio import encode

from conftest import write_wav

OUT = (270, 480)
SIZES = [(135, 240)] * 40 + [(180, 320)] * 35 + [(135, 240)] * 20 + [(90, 160)] * 25


def red(i: int) -> int:
    return 40 + (i * 37) % 180          # neighbouring frames differ clearly


def decoded_reds(path) -> list[float]:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-fps_mode", "passthrough", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, OUT[1], OUT[0], 3)
    return [float(f[240:, :, 0].mean()) for f in frames]


def test_no_frame_is_lost_when_the_canvas_size_changes(tmp_path):
    frames = tmp_path / "frames"
    frames.mkdir()
    for i, size in enumerate(SIZES):
        Image.new("RGB", size, (red(i), 60, 60)).save(frames / f"{i:04d}.png")
    mark = tmp_path / "mark.png"
    overlay = Image.new("RGBA", OUT, (0, 0, 0, 0))
    overlay.paste((255, 255, 255, 255), (20, 20, 80, 40))
    overlay.save(mark)
    for seconds in (len(SIZES) / 30, 2.0):          # audio as long as the frames, and too short
        write_wav(tmp_path / "s.wav", np.zeros(round(44100 * seconds)))
        encode.encode_mp4(frames, tmp_path / "s.wav", tmp_path / "a.mp4", 30, OUT, mark)
        got = decoded_reds(tmp_path / "a.mp4")
        assert len(got) == len(SIZES)
        assert max(abs(g - red(i)) for i, g in enumerate(got)) < 8
    encode.encode_gif(frames, tmp_path / "a.gif", 30, 15, OUT, mark)
    assert len(decoded_reds(tmp_path / "a.gif")) == len(SIZES) // 2
