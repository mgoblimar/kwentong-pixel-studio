"""The fallback tracker: DWPose on Modal, for a clip MediaPipe cannot follow. dance.py calls it only after a yes for
that clip, because the picture leaves the computer. `modal` is optional (docs/art.md, Setup).

It runs on processors, not a GPU: a dance is a few hundred frames. Model and code are Apache 2.0; the weights are part
of the container image, checked by their hash. Nothing is written to a volume.
No `from __future__ import annotations`: Modal reads the parameter types at runtime."""

# pyright: reportMissingImports=false
import modal

WEIGHTS = "https://huggingface.co/yzd-v/DWPose/resolve/1a7144101628d69ee7a3768d1ee3a094070dc388/"
FILES = {"dw-ll_ucoco_384.onnx": "724f4ff2439ed61afb86fb8a1951ec39c6220682803b4a8bd4f598cd913b1843",
         "yolox_l.onnx": "7860ae79de6c89a3c1eb72ae9a2756c0ccfbe04b7791bb5880afabd97855a411"}
CORES = 8
# the 17 body points of COCO in the numbering of MediaPipe, which the rest of the app uses
POINTS = (0, 2, 5, 7, 8, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)
LOOK = 5                     # frames between two looks for people; between them the box follows the points

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "libgl1", "libglib2.0-0")
    .pip_install("rtmlib==0.0.16", "onnxruntime", "numpy")
    .run_commands(*[f"mkdir -p /models && curl -fsSL --retry 3 -o /models/{name} {WEIGHTS}{name} && echo '{sha}  /models/{name}' | sha256sum -c"
                    for name, sha in FILES.items()])
)
app = modal.App("kpstudio-dance", image=image)


def overlap(a, b) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    both = max(0, w) * max(0, h)
    return both / max(1e-6, (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both)


class Follower:
    """One pass through the frames in one direction. people(frame) gives boxes, pose(frame, box) 17 points and scores."""

    def __init__(self, people, pose, box: list[float]):
        self.people, self.pose, self.box, self.last, self.count, self.unsure, self.gone = people, pose, box, None, 0, True, 0

    def step(self, frame) -> list | None:
        import numpy as np
        if self.count % LOOK == 0 or self.unsure:
            best = max(self.people(frame), key=lambda b: overlap(b, self.box), default=None)
            if best is not None and overlap(best, self.box) > 0.25:
                self.box = [float(v) for v in best]
        self.count += 1
        xy, sure = self.pose(frame, self.box)
        middle, tall = xy[[5, 6, 11, 12]].mean(0), max(1.0, float(np.ptp(xy[:, 1])))
        reach = min(0.5, 0.25 + 0.02 * self.gone) * tall                    # a dancer who was gone may have moved
        self.unsure = float(sure[5:].mean()) < 0.3 or (self.last is not None and np.linalg.norm(middle - self.last) > reach)
        if self.unsure:                                                    # gone, or jumped to somebody else
            self.gone += 1
            return None
        moved = np.zeros(2) if self.last is None else middle - self.last
        self.last, self.gone = middle, 0
        seen, room = xy[sure > 0.3], 0.08 * tall
        tight = np.concatenate([seen.min(0) - room, seen.max(0) + room])
        slow = np.array(self.box) + np.tile(moved, 2)
        slow += (tight - slow) * 0.05                                      # grows at once, shrinks slowly: a hand it is unsure of stays inside
        self.box = [float(v) for v in (*np.minimum(tight, slow)[:2], *np.maximum(tight, slow)[2:])]
        out = [[0.0, 0.0, 0.0, 0.0] for _ in range(33)]
        for i, (x, y), s in zip(POINTS, xy, sure):
            out[i] = [round(float(x), 2), round(float(y), 2), 0.0, round(min(1.0, max(0.0, float(s))), 2)]
        return out


@app.function(cpu=CORES, memory=4096, timeout=20 * 60)
def track(clip: bytes, first: int, box: list[float]) -> dict:
    import tempfile

    import onnxruntime
    from rtmlib import YOLOX, RTMPose

    from kpstudio.dance_track import follow

    find = YOLOX("/models/yolox_l.onnx", (640, 640), det_mode="multiclass", score_thr=0.3, backend="onnxruntime")
    body = RTMPose("/models/dw-ll_ucoco_384.onnx", (288, 384), backend="onnxruntime")
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = CORES                                   # by itself it counts the cores of the whole machine
    for tool in (find, body):
        tool.session = onnxruntime.InferenceSession(tool.onnx_model, options, providers=["CPUExecutionProvider"])

    def people(frame):
        boxes, kinds = find(frame)
        return [b for b, kind in zip(boxes, kinds) if kind == 0]

    def pose(frame, area):
        xy, sure = body(frame[:, :, ::-1], [area])                         # the pose model takes RGB, the detector BGR
        return xy[0][:17], sure[0][:17]

    with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
        f.write(clip)
        f.flush()
        return follow(f.name, first, lambda fps: Follower(people, pose, box))


def run(clip: bytes, first: int, box: list[float]) -> dict:
    """One short-lived app; prints nothing, so it is safe inside the MCP server's stdio."""
    with app.run():
        return track.remote(clip, first, box)
