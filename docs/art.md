# Art: `kpstudio art`

Draft pixel art on a Modal GPU, then clean it up on the laptop. Same action from the CLI, the MCP tool `gen_art` and the web page's Art tab, where Make asks for it in five steps.

## Setup (once)

```powershell
.venv\Scripts\python -m pip install -e ".[art]"
.venv\Scripts\modal setup
```

On Linux and macOS the programs are in `.venv/bin/` instead of `.venv\Scripts\`.

`modal setup` opens the browser to sign in to Modal. Agents should leave that step to the account owner.

## Use

```powershell
kpstudio art "cute chibi shiba inu wearing a salakot, holding a small philippine flag" --count 4
kpstudio art "jeepney on a manila street at night" --scene --grid 64
kpstudio pixelize art-out\<run>\seed7_raw.png --grid 64 --no-clean
```

A run folder `art-out/<date>-<slug>/` holds `seedN_raw.png` (what the model made), `seedN_<width>px.png` (the sprite, transparent background), `seedN_<width>px_x<scale>.png` (preview) and `prompt.txt` (model, seeds, prompt and, from the Make form, kind and the three parts, to remake a good one). Keepers go into `assets/` or a short's `art/` from the large view.

| Option | What it does |
| --- | --- |
| `--count` | images per run, 1 to 8 |
| `--seed` | repeat a result; seeds go N, N+1, ... |
| `--grid` | sprite width in pixels (default `[art] grid`, 48; `kwentong` keeps its own pixels, so leave it out) |
| `--scene` | backgrounds: keep the background, no crop |
| `--model` | `kwentong` (the channel's trained style), `klein-plain` (default), `klein` (with pixel LoRA), `sdxl` |
| `--strength` | percent of a trained style, 10 to 150 (default 100); not for `klein-plain` |
| `--lock-scene` | lock a scene to the palette too; leave it off for night scenes, where greys shift |
| `--ref` | a sprite name or image to match, up to 4 times; not for `sdxl` |
| `--dry-run` | show the prompt and an estimate, no GPU |
| `--raw-prompt` | send the prompt as is, no "pixel art sprite, ..." template |

`pixelize` redoes the cleanup for free: `--no-clean` keeps single-pixel details like eye shines, `--bg-tol 60` removes more background.

## Make: the form and its examples

- The prompt is subject, details and setting with commas between, inside the model's template from `art.MODELS`. The page asks the studio for it while you type, so it is the prompt that is sent.
- Kind Background is `--scene`; the others are cut out. Size Scene is the model's own pixels for `kwentong` and 128 px wide for the others.
- The estimate is 49 s for the first image and 2 s for each next one, at `[art] cost_per_hour` (0.74). A cold start takes longer.
- Examples: the studio's are in `kpstudio/web/static/art-examples.toml`, yours in the content repo's `art/examples.toml`, which Save as example adds to:

```toml
[[example]]
kind = "prop"                # character, prop, background or effect
subject = "a mango tree"     # with details and setting; or one prompt = "...", sent as is
details = "thick grey trunk"
model = "kwentong"
size = 64                    # a width, or "scene"
```

## Cleanup

`[art] cleanup` in the content repo's `kpstudio.toml`:

- `"proper"`: the proper-pixel-art package (MIT, in the `[art]` extra) samples one colour per drawn pixel. Props lose their background, are cropped and locked to the `[art] palette` file; scenes keep their colours unless `--lock-scene`. `--no-clean` has no effect, since lone pixels are always kept.
- `"classic"` (default): the built-in Pillow cleanup in the Endesga 32 palette.

## Kwentong style

`kwentong` is FLUX.2 klein 4B with a LoRA trained on 2026-12-22 on 30 frames of shorts 01 to 11 (version "light", 2000 steps). It draws at 1024 px on an 8 px grid, so a scene comes out about 128 px wide. The weights are not in this repo. The file is `lora/kwentong-v1.safetensors` in the `[art] volume`; to replace it, upload a new one with `modal volume put`. Training, comparison and dataset scripts are in the content repo's `tools/` (`build_lora_dataset.py`, `train_lora_modal.py`, `compare_lora_modal.py`). With `--raw-prompt`, start the prompt with `kwpx, pixel art,`.

## Batch: many prompts, one Modal run

`kpstudio art-batch <file.toml>` (MCP `gen_art_batch`, or the web page's Art tab) takes prompts for any number of shorts. The model loads once, so only the first prompt waits for it: in a test on 2026-12-21 the first prompt took 49 s and the next two 2 s each.

```toml
# shorts/tikbalang/art-06-10.toml; optional model = "kwentong" and strength = 80 go above the first table
[[art]]
short = "06-bayad-po"      # short and name make the run folder's name
name = "interior"
prompt = "inside of an empty jeepney, ..."
scene = true               # the rest is optional: count, seed, grid, scene, raw_prompt, lock_scene
count = 4
```

New batch on the Art tab writes such a file, `shorts/<series>/art-<from>-<to>.toml`, without committing it.

The file must be inside the content project. It is checked in full before the GPU starts; `--dry-run` does only that. Raw images are saved as each prompt finishes, so a failure keeps the earlier ones and names what is missing. For a long batch use the CLI, since an MCP client may time out.

## Models, licenses, cost

- **FLUX.2 [klein] 4B** and **Limbicnation/pixel-art-lora**: Apache 2.0, fine for a monetized channel. 4 steps per image.
- **Backup `sdxl`**: SDXL base (CreativeML Open RAIL++-M) + nerijs/pixel-art-xl (CreativeML Open RAIL-M) + LCM LoRA. Commercial use allowed, with their use limits.
- **GPU**: L4 (24 GB), set by `[art] gpu`; use `L40S` on out-of-memory. Modal stops it after 60 s idle. Weights are cached in the Modal Volume `[art] volume`, so only the first run downloads them.
- **Cost**: Modal's Starter plan includes $30/month of credits; an L4 is about $0.74 an hour (modal.com/pricing, December 2026).

## If something goes wrong

- **"modal is not installed" / "not signed in"**: run the setup above.
- **Background not removed**: the model drew a checkerboard. Try `--raw-prompt` with "plain white background" in the prompt.

## Review drafts

The web page's Art tab shows every run, newest first. Filter by style, type, short, date or a word from the prompt. A run belongs to a short when its folder name starts with the short's slug, as batch runs do; others show as not linked.

Mark each image Keep, Fix later or Reject, on the tile or in the large view (keys K, F, R; T switches raw and cleaned). Marks are saved in the run's `review.json`. Reject only hides the image; no file is deleted, and the Rejected filter brings it back.

Copy to art/ in the large view (or `kpstudio art-copy`, MCP `copy_art`) puts the cleaned sprite, at its own size, into a short's `art/` folder and shows the `scene.json` line for it. It never overwrites a file. Copy to assets does the same for `assets/`: it checks the name against `docs/assets.md`, refuses one that a sprite or an older short already uses, notes `source = "generated"` and the prompt in `assets/catalog.toml`, and commits both files. A background still needs its `.json`.

Reuse settings fills Make from an image. Older runs may lack the kind, type, strength or Lock colours; the page asks, or shows them as unknown.
