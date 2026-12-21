# Art: `kpstudio art`

Draft pixel art on a Modal GPU, then clean it up on the laptop. Same action from the CLI, the MCP tool `gen_art` and the web page's Art tab.

## Setup (once)

```powershell
.venv\Scripts\python -m pip install -e ".[art]"
.venv\Scripts\modal setup
```

`modal setup` opens the browser to sign in to Modal. That step is the account owner's.

## Use

```powershell
kpstudio art "cute chibi shiba inu wearing a salakot, holding a small philippine flag" --count 4
kpstudio art "jeepney on a manila street at night" --scene --grid 64
kpstudio pixelize art-out\<run>\seed7_raw.png --grid 64 --no-clean
```

A run folder `art-out/<date>-<slug>/` holds `seedN_raw.png` (what the model made), `seedN_<grid>px.png` (the sprite, transparent background), `seedN_<grid>px_x<scale>.png` (preview) and `prompt.txt` (model, seeds, prompt, to remake a good one). Copy a keeper into `assets/` or a short's `art/` by hand.

| Option | What it does |
| --- | --- |
| `--count` | images per run, 1 to 8 |
| `--seed` | repeat a result; seeds go N, N+1, ... |
| `--grid` | sprite width in pixels (default `[art] grid`, 48) |
| `--scene` | backgrounds: keep the background, no crop |
| `--model` | `klein-plain` (default), `klein` (with pixel LoRA), `sdxl` |
| `--raw-prompt` | send the prompt as is, no "pixel art sprite, ..." template |

`pixelize` redoes the cleanup for free: `--no-clean` keeps single-pixel details like eye shines, `--bg-tol 60` removes more background.

## Batch: many prompts, one Modal run

`kpstudio art-batch <file.toml>` (MCP `gen_art_batch`, or the web page's Art tab) takes prompts for any number of shorts. The model loads once, so only the first prompt waits for it: in a test on 2026-12-21 the first prompt took 49 s and the next two 2 s each.

```toml
# shorts/tikbalang/art-06-10.toml; an optional model = "klein" goes above the first table
[[art]]
short = "06-bayad-po"      # short and name make the run folder's name
name = "interior"
prompt = "inside of an empty jeepney, ..."
scene = true               # the rest is optional: count, seed, grid, scene, raw_prompt
count = 4
```

The file must be inside the content project. It is checked in full before the GPU starts; `--dry-run` does only that. Raw images are saved as each prompt finishes, so a failure keeps the earlier ones and names what is missing. For a long batch use the CLI, since an MCP client may time out.

## Models, licenses, cost

- **FLUX.2 [klein] 4B** and **Limbicnation/pixel-art-lora**: Apache 2.0, fine for a monetized channel. 4 steps per image.
- **Backup `sdxl`**: SDXL base (CreativeML Open RAIL++-M) + nerijs/pixel-art-xl (CreativeML Open RAIL-M) + LCM LoRA. Commercial use allowed, with their use limits.
- **GPU**: L4 (24 GB), set by `[art] gpu`; use `L40S` on out-of-memory. Modal stops it after 60 s idle. Weights are cached in the Modal Volume `[art] volume`, so only the first run downloads them.
- **Cost**: Modal's Starter plan includes $30/month of credits; an L4 is about $0.74 an hour (modal.com/pricing, December 2026).

## If something goes wrong

- **"modal is not installed" / "not signed in"**: run the setup above.
- **Background not removed**: the model drew a checkerboard. Try `--raw-prompt` with "plain white background" in the prompt.
