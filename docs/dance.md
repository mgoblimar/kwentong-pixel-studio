# Dances from a reference video

`kpstudio dance` copies the moves of a dancer in a video into the short's `dance.json`. The file holds movement in body
lengths, not one character's pixels, so any character with a rig can do the same dance.

## Setup, once, in the content repo

```
python -m venv .venv-pose
.venv-pose\Scripts\python -m pip install mediapipe opencv-python-headless
```

Save the model [pose_landmarker_heavy.task](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/latest/pose_landmarker_heavy.task)
in `.venv-pose/models/`. MediaPipe stays out of the studio's own environment; the studio starts it as a separate program.
`ref/` and `.venv-pose/` must be in the content repo's `.gitignore`.

## Steps

1. Save the video in the short's `ref/` folder (`.mp4`, `.mov`, `.webm`, `.mkv` or `.gif`). It is never committed, exported or backed up.
2. `kpstudio dance <NN-slug>`. With several people it stops: look at `ref/people.png`, then add `--person N`.
3. Without sound it stops again and offers tempos. For a looping clip, count the beats in one round and use `--counts N`; the length of the clip then gives the exact tempo. Otherwise use `--bpm`.
4. Look at `ref/sheet.png`: the video with the tracked bones and each character, beat by beat. If beat 1 is off, give `--start` in seconds. A tempo or start that was guessed is marked GUESSED, and `"confirmed": false` in the file.
5. Add the credit: `--dancer`, `--handle`, `--link`, `--choreographer`, `--uploader`, `--asked yes|no`. It is kept when the command runs again.

Other options: `--post-bpm` (tempo of the posted sound: prints the lengths and warns when it is more than 15% from the video),
`--mirror`, `--bold` (1 is as in the video, 1.6 is the default), `--rig tikbalang,kuya`, and `--name x` for a second dance
in `dance-x.json`. Tracking is kept in `ref/`, so only the first run for a dancer is slow (about 0.1 s per frame).

The camera should stand still and show the whole body from the front. When tracking looks weak the command says so. DWPose
on Modal is a possible fallback; it is not built, and it would need the owner's yes, because the video would leave the laptop.

## In a short

```python
from kpstudio import rigs

rigs.draw(ctx, canvas, "kuya", ctx.scene.folder / "dance.json", beat, x, feet)   # beat counts from 0 and repeats
```

`scale=2` draws bigger pixels and `flip=True` faces left. It returns the joints, for a hat or a prop. The beat should come from
the frame number and the posting tempo: `round(t * 30) * bpm / 1800`.

## Rules for the arms

The head is drawn last and hands are kept out of the face. An arm goes in front of or behind the body by its tracked depth, and
changes only while the hand is clear of the body. Hands and feet keep a gap. The command says how far the rules moved the hands.

To fix a beat by hand, add to `"overrides"` in `dance.json` (kept when the command runs again; beats as numbered in the sheet, points in the rig's own pixels):

```json
{"beats": [4, 4], "rig": "kuya", "set": {"near": [60, 50], "near_front": true}}
```

Names: `hip`, `chest`, `neck`, `near`, `far` (hands), `nfoot`, `ffoot`, `nbend`, `fbend`, `nopen`, `fopen`, `tilt`, `near_front`, `far_front`.

## Rigs

`assets/rigs/<name>.json` in the content repo, drawn facing right. Measurements are in native pixels:

| Key | Meaning |
| --- | --- |
| `leg`, `arm` | Full length, hip to sole and shoulder to hand |
| `chest`, `neck` | `[sideways, up]` from the hip |
| `face` | `[x, y, half width, half height]` of the area hands stay out of, from the neck |
| `feet_gap`, `hands_gap`, `bold`, `stiff` | Smallest gaps, size of the moves, and whether the torso keeps its height |
| `type` | `person`: `head` and `body` pictures (no arms painted in) and `colors` for the limbs. `python`: `draw(ctx, pose, t)` in `<name>.py` |

So far: `tikbalang` (his dance rig from 13 Namamasko po) and `kuya` (pictures made by `tools/draw_kuya_rig.py`).

## Credit

The names come only from what was typed into the command. `post.md` gets a `**Dance credit:**` line, with TODO while the
dancer is unknown, and `make` warns; it does not stop. A credit already filled in in `post.md` is never replaced. Credit is not
permission: for a whole routine that people would recognize, ask the dancer first.
