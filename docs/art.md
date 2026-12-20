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

## Models, licenses, cost

- **FLUX.2 [klein] 4B** and **Limbicnation/pixel-art-lora**: Apache 2.0, fine for a monetized channel. 4 steps per image.
- **Backup `sdxl`**: SDXL base (CreativeML Open RAIL++-M) + nerijs/pixel-art-xl (CreativeML Open RAIL-M) + LCM LoRA. Commercial use allowed, with their use limits.
- **GPU**: L4 (24 GB), set by `[art] gpu`; use `L40S` on out-of-memory. Modal stops it after 60 s idle. Weights are cached in the Modal Volume `[art] volume`, so only the first run downloads them.
- **Cost**: Modal's Starter plan includes $30/month of credits; an L4 is about $0.74 an hour (modal.com/pricing, December 2026).

## If something goes wrong

- **"modal is not installed" / "not signed in"**: run the setup above.
- **Background not removed**: the model drew a checkerboard. Try `--raw-prompt` with "plain white background" in the prompt.
