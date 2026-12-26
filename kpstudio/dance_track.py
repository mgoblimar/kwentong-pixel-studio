"""Finds people in a reference video and follows one of them. Run by dance.py as a script in the pose
environment ([dance] env), which has MediaPipe and OpenCV; it imports nothing from kpstudio, and the app
never imports it, so those packages stay out of the main environment.

  python dance_track.py people <model> <video> <people.json> <people.png>
  python dance_track.py track  <model> <video> <track.json> <start frame> <left,top,right,bottom>

People are looked for in single frames, because the video mode of MediaPipe settles on one person. The
chosen one is then followed in video mode with everything outside a moving box painted over."""

from __future__ import annotations

# pyright: reportMissingImports=false
import json
import sys
from pathlib import Path

import numpy as np

SAMPLES = 12                 # frames looked at for people
WORK_H = 960                 # small pictures are found better enlarged
LOST_S = 0.7                 # this long without the dancer is reported as lost
HIPS, SHOULDERS, ANKLES = (23, 24), (11, 12), (27, 28)


def finder(model: str, video: bool, people: int):
    from mediapipe.tasks.python import BaseOptions, vision
    return vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_buffer=Path(model).read_bytes()), num_poses=people,
        running_mode=vision.RunningMode.VIDEO if video else vision.RunningMode.IMAGE,
        min_pose_detection_confidence=0.3, min_pose_presence_confidence=0.3, min_tracking_confidence=0.3))


def picture(frame):
    import cv2
    import mediapipe as mp
    k = max(1, round(WORK_H / frame.shape[0]))
    big = cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC) if k > 1 else frame
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(big, cv2.COLOR_BGR2RGB))


def pixels(marks, size) -> np.ndarray:
    """33 x 4: x, y, z in pixels (z below 0 is toward the camera) and how visible the point is."""
    w, h = size
    return np.array([[p.x * w, p.y * h, p.z * w, p.visibility or 0] for p in marks])


def box_of(body: np.ndarray, size) -> list[float]:
    """The body with room for an arm or a leg that swings out before the next frame."""
    w, h = size
    (x0, y0), (x1, y1) = body[:, :2].min(0), body[:, :2].max(0)
    room = 0.12 * (y1 - y0)
    return [max(0, x0 - room), max(0, y0 - room), min(w, x1 + room), min(h, y1 + room)]


def middle(body: np.ndarray) -> np.ndarray:
    return body[list(HIPS + SHOULDERS), :2].mean(0)


def same(a: np.ndarray, b: np.ndarray) -> bool:
    return np.linalg.norm(middle(a) - middle(b)) < 0.25 * np.ptp(a[:, 1])


def people(model: str, video: str, out: str, still: str) -> None:
    import cv2
    cap = cv2.VideoCapture(video)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    step, best, n = max(1, total // SAMPLES), None, 0
    with finder(model, False, 6) as find:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if n % step == 0:
                size = frame.shape[1], frame.shape[0]
                bodies: list[np.ndarray] = []
                for marks in find.detect(picture(frame)).pose_landmarks:
                    body = pixels(marks, size)
                    if not any(same(body, other) for other in bodies):    # one person is sometimes found twice
                        bodies.append(body)
                if best is None or len(bodies) > len(best[1]):
                    best = n, sorted(bodies, key=lambda b: middle(b)[0]), frame, size
            n += 1
    if best is None:
        raise SystemExit(f"no frames could be read from {video}")
    at, bodies, frame, size = best
    boxes = [box_of(b, size) for b in bodies]
    thick = max(2, size[1] // 200)
    for i, (x0, y0, x1, y1) in enumerate(boxes, 1):
        cv2.rectangle(frame, (int(x0), int(y0)), (int(x1), int(y1)), (60, 220, 255), thick)
        spot = int(x0) + 3 * thick, int(y0) + 16 * thick
        for color, width in (((0, 0, 0), 4 * thick), ((60, 220, 255), 2 * thick)):
            cv2.putText(frame, str(i), spot, cv2.FONT_HERSHEY_SIMPLEX, 0.5 * thick, color, width)
    if not cv2.imwrite(still, frame):
        raise SystemExit(f"could not write {still}")
    Path(out).write_text(json.dumps({"frame": at, "boxes": [[round(v, 1) for v in b] for b in boxes]}), encoding="utf-8")


class Follower:
    """One pass through the frames in one direction."""

    def __init__(self, model: str, fps: float, box: list[float]):
        self.find, self.fps, self.box, self.last, self.count = finder(model, True, 1), fps, box, None, 0

    def step(self, frame) -> list | None:
        size = frame.shape[1], frame.shape[0]
        x0, y0, x1, y1 = (int(v) for v in self.box)
        only = np.full_like(frame, 128)
        only[y0:y1, x0:x1] = frame[y0:y1, x0:x1]
        found = self.find.detect_for_video(picture(only), round(self.count * 1000 / self.fps)).pose_landmarks
        self.count += 1
        if not found:
            return None
        body = pixels(found[0], size)
        if self.last is not None and not same(self.last, body):            # jumped to somebody else
            return None
        self.last, goal = body, box_of(body, size)
        self.box = [a + (b - a) * 0.5 for a, b in zip(self.box, goal)]     # the box glides, so one bad frame cannot move it far
        return [[round(float(v), 2) for v in p] for p in body]


def follow(video: str, first: int, make) -> dict:
    """One dancer through the whole video: forward from frame `first`, then back from it to the start. make(fps) gives
    something with step(frame), which returns the points or None. Also used on Modal, by dance_modal.py."""
    import cv2
    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    before, points, size, n = [], [], None, 0
    ahead = make(fps)
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        size = frame.shape[1], frame.shape[0]
        if n < first:                                                      # kept small, looked at backwards afterwards
            before.append(cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])[1])
        else:
            points.append(ahead.step(frame))
        n += 1
    if not points:
        raise SystemExit(f"no frames could be read from {video}")
    if before:
        back = make(fps)
        points = [back.step(cv2.imdecode(j, cv2.IMREAD_COLOR)) for j in reversed(before)][::-1] + points
    gap, lost = 0, None
    for i, p in enumerate(points):
        gap = 0 if p else gap + 1
        if gap > LOST_S * fps and lost is None:
            lost = round((i - gap + 1) / fps, 2)
    return {"fps": fps, "size": size, "lost_s": lost, "points": points}


def track(model: str, video: str, out: str, start: str, box: str) -> None:
    area = [float(v) for v in box.split(",")]
    Path(out).write_text(json.dumps(follow(video, int(start), lambda fps: Follower(model, fps, area))), encoding="utf-8")


if __name__ == "__main__":
    {"people": people, "track": track}[sys.argv[1]](*sys.argv[2:])
