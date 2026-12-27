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

1. Add the video on the short's page ("Add a dance video", on the Steps tab, or on the Dance tab once it has one), or save it in the short's `ref/` folder yourself (`.mp4`, `.mov`, `.webm`, `.mkv` or `.gif`). It is never committed or exported, and the VM backup skips it.
2. `kpstudio dance <NN-slug>`. With several people it stops: look at `ref/people.png`, then add `--person N`.
3. Without sound it stops again and offers tempos. For a looping clip, count the beats in one round and use `--counts N`; the length of the clip then gives the exact tempo. Otherwise use `--bpm`.
4. Look at `ref/sheet.png`: the video with the tracked bones and each character, beat by beat. If beat 1 is off, give `--start` in seconds. A tempo or start that was guessed is marked GUESSED, and `"confirmed": false` in the file.
5. Watch `ref/preview.mp4`, made by the same run: the video beside each character at the posting tempo, with a click on every beat (higher on the first of eight). A looping dance plays twice, so the seam shows.
6. Add the credit: `--dancer`, `--handle`, `--link`, `--choreographer`, `--uploader`, `--asked yes|no`. It is kept when the command runs again.
7. Approve it, on the short's Dance tab or with `--approve`.

What a later run leaves out (dancer, tempo, beat 1, characters, size) is kept from `dance.json`, so `kpstudio dance <NN-slug> --handle @name` only adds the credit.

## On the Dance tab

A short has this tab once it has a video in `ref/` or a dance; its card on Shorts has a Dance badge until the dance is approved. There you read the video, pick
the dancer from the numbered picture, set the tempo, move beat 1, change the size of the moves, mirror, choose the characters and fill in the credit.
Every change makes the preview again. Under it are the things to watch for: weak tracking, a guessed tempo, a posting tempo far from the video's,
hands kept out of the face, hands on top of each other, a sliding foot, a jump where the dance starts over, and a missing credit.

The approval belongs to the dance as it was watched: any change to the moves, by hand too, asks for a new preview and approval. Changing only the credit
does not. A change to the rig itself does not either, so look again after editing one. Without an approval `make` warns and goes on.
Approved dances stay under "Approved dances", where "Change it" brings one back. A short with only files of the older `tools/dance_ref.py` (18-dance-1) has no Dance tab.

Other options: `--post-bpm` (tempo of the posted sound: prints the lengths and warns when it is more than 15% from the video),
`--mirror`, `--bold` (1 is as in the video, 1.6 is the default), `--rig tikbalang,kuya`, and `--name x` for a second dance
in `dance-x.json`. Tracking is kept in `ref/`, so only the first run for a dancer is slow (about 0.1 s per frame).

The camera should stand still and show the whole body from the front. When tracking looks weak the command says so and
names the fallback below.

## Adding a video on the page

A video is at most 200 MB and 180 seconds (`upload_mb` and `upload_s` under `[dance]` in `kpstudio.toml`). The page checks that it is really a
video, gives it a plain file name, and never replaces a file. It refuses when git does not ignore the `ref/` folders.

## A hard clip: DWPose on Modal

For a clip the tracking on this computer cannot follow, the Dance tab offers "Track with DWPose on Modal", and the command has `--pose dwpose`.
**The video leaves this computer for it, so it needs the owner's yes each time a clip is sent**: the page asks first, and the command sends nothing
without `--send`. Claude may add `--send` (`send_to_modal` in the MCP tool) only after the owner said yes to that clip.

- Sent: the picture of the whole clip, at most 720 lines high, everybody in it included. Not sent: the sound, the file name and details, the credit.
- Modal keeps what a function receives and returns for up to 7 days ([Modal's security page](https://modal.com/docs/guide/security)). The studio stores nothing there itself.
- The result stays in `ref/track-N-dwpose.json`, so changing the tempo or the characters sends nothing again. If that file is deleted, or the video changes, it asks again.
- `--pose local`, or "Use this computer's tracking", goes back. Either change needs a new approval when the moves differ.
- DWPose has no depth. Where both trackings see a hand in the same place, the local depth is used; elsewhere the hand counts as level with the shoulders, so check arms that cross the body.
- Setup is the one for art (`docs/art.md`): the `[art]` extra and `modal setup`. It runs on 8 processor cores, not a GPU. The first run builds the image, which takes a few minutes.

Model and code: [DWPose](https://github.com/IDEA-Research/DWPose) and [rtmlib](https://github.com/Tau-J/rtmlib), both Apache 2.0.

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

To fix a beat by hand, add to `"overrides"` in `dance.json` (kept when the command runs again; then `kpstudio dance <NN-slug> --preview`; beats as numbered in the sheet, points in the rig's own pixels):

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
| `type` | `person`: `head` and `body` pictures (no arms painted in) and `colors` for the limbs. `sprite`: one picture, no limbs. `python`: `draw(ctx, pose, t)` in `<name>.py` |
| `like` | Another rig to take everything from that is not given here |
| `skirt`, `legs` | `skirt: true`: the body picture goes on below the waist (the pivot) and follows the legs. `legs: false`: a gown to the floor |
| `shorts`, `sleeve` | How much of the leg and arm is covered, 0 to 1 |
| `shoulders` | Half the width between the shoulders, for someone seen from the front |

For a `sprite`: `foot` (column in the middle of the feet), `give` (first and last row that squash and stretch; rows below it stand
still), `bounce`, `lean`, `sway`, `nod`, `hop` (pixels), `head` (columns between which the nod starts and is full), `face` (rows above
it lean as one piece) and `back` (a picture behind that does not move).

| Who | What they can copy |
| --- | --- |
| `tikbalang`; `kuya`, `ate`, `nanay`, `tatay`, `bunso`; `binata`, `dalaga`, `aling`, `mang`, `manong`, `kid_a` to `kid_e`; `guard` | The whole dance |
| `white_lady`, `maria_makiling` | Arms, lean, sway, bounce and hops. A kick only pushes the hem out. Turns are not tracked |
| `tiyanak`, `aswang`, `sigbin`, `sarimanok`, `bakunawa`, `cat`, `dog` | The rhythm only: bounce, lean and nod on the beat. `aswang` and `bakunawa` do not hop |

Bernardo Carpio, and Malakas and Maganda, have no rig: their sprites include scenery or each other. Pictures are made by
`tools/draw_kuya_rig.py` and `tools/draw_dance_rigs.py` in the content repo; the second one also writes the rigs of the barangay people.

## Credit

The names come only from what was typed into the command. `post.md` gets a `**Dance credit:**` line, with TODO while the
dancer is unknown, and `make` warns; it does not stop. A credit already filled in in `post.md` is never replaced. Credit is not
permission: for a whole routine that people would recognize, ask the dancer first.
