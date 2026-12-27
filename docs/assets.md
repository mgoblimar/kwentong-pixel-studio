# Assets: folders and names

One format for every file in the content repo's `assets/`. The rules are in `kpstudio/assetformat.py`.

| Path | Example |
| --- | --- |
| `characters/<who>/<who>_<pose>_<frame>.png`, or without a frame | `characters/kid_a/kid_a_clap_0.png` |
| `backgrounds/<place>_<time>.png`, its `.json` beside it, one flat folder | `backgrounds/balete_tree_night.png` |
| `props/<category>/<thing>_<variant>.png` | `props/vehicles/car_bus.png` |
| `effects/<effect>_<frame>.png` | `effects/dust_0.png` |
| `palettes/<name>.hex` or `.gpl` | `palettes/kwentong_v1.hex` |
| `brand/<name>` | `brand/profile_64.png` |
| `audio/music/<mood>_<name>.wav` | `audio/music/calm_river.wav` |
| `audio/sfx/<action>_<name>.wav` | `audio/sfx/slam_door.wav` |
| `rigs/<who>.json`, with its pictures in `rigs/art/` and code in `rigs/<who>.py` | `rigs/kid_a.json` |

- Names: a-z, 0-9 and `_` only; ñ becomes n. No spaces, dates or seeds. Subject first, then detail, then variant; the frame number last, without leading zeros.
- A time is one of day, night, dawn, sunrise, morning, noon, afternoon, sunset, dusk, evening.
- Categories: `[assets] prop_categories` in `kpstudio.toml`; by default food, holiday, home, toys, nature, vehicles, signs.
- Left alone: `raw/` (originals), `reference/<source>/`, and `generated/`, where the studio finds its own sounds again by the seed in their names.

## Tags

`assets/catalog.toml` is optional. The Assets page writes it, or type it:

```toml
[[asset]]
path = "assets/props/vehicles/car_bus.png"
tags = ["edsa", "traffic"]
source = "drawn"        # drawn, generated, cs125 or other
credit = ""
```

Copy to assets on the Art tab adds an entry with `source = "generated"` and the `prompt`; saving tags keeps the prompt.

The entry of an animation's first frame counts for all its frames.

## Renaming

`kpstudio assets-tidy [--only props]` lists, and writes nothing:

- **To move:** the new path is certain. Files of the same name (a sound's `.txt`, a sheet's `.json`) go along.
- **Stays, code names it:** an `effects.py` or a rig's `.py` names the file, or builds a path that fits it. Code is not rewritten.
- **Needs a name from me:** the name does not say the category, the time or the character.

`--write` moves them with `git mv` and updates the open shorts, backgrounds, rigs, `kpstudio.toml`, art batches and the catalog. A short that is posted,
approved or without a note keeps its `scene.json`; its old names go into `assets/moved.toml`, where the studio looks them up, so keep that file.
Then every short is validated and each posted one must still lead to the same files, or everything is moved back. It ends in one commit.
Scripts elsewhere in the project, such as `tools/`, are named in the list and not changed.
