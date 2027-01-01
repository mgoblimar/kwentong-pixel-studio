# Kwentong Pixel Studio

Turn a scene plan into a finished vertical pixel-art video. An AI agent (or you) writes a small `scene.json`; `kpstudio` checks it, renders it, mixes the sound and encodes the MP4. New art comes from a GPU on [Modal](https://modal.com).

<p align="center">
  <img src="docs/demo.gif" width="270" height="480" alt="A Tikbalang, a horse-headed creature of Filipino folklore, chases a full jeepney at night and ends up hanging off the back">
</p>
<p align="center"><em>"01 Sabit", a 14-second short made with kpstudio.</em></p>

```
Markdown note ──> scene.json ──> validate ──> frames ──> audio mix ──> MP4 + GIF
                      ▲
        sprites ◄── pixel cleanup ◄── raw images from a Modal GPU
```

- **Built for agents.** 21 MCP tools cover the whole loop. They return short text, not images, so a session stays cheap; the agent can ask for one contact sheet when it needs to look.
- **Checked before rendering.** The validator finds timeline gaps, missing sprites (with "did you mean" hints), actors out of frame, overlapping characters, text under the platform's buttons, and unknown sounds.
- **Real pixel art.** Frames render at native size (135x240 by default) and are upscaled with nearest-neighbor to 1080x1920. Generated images are snapped to a pixel grid and a fixed palette.
- **Sound included.** Seeded chiptune music and retro effects are generated locally, then the mix is normalized to a loudness target.
- **Plain files only.** No database and no server to host. Your content folder is the only state.

The CLI, the MCP server and the local web page all call the same functions.

## Requirements

- Python 3.12 or newer
- [ffmpeg](https://ffmpeg.org) on your `PATH`
- Optional: a [Modal](https://modal.com) account, to generate art
- Optional: the [Claude Code](https://code.claude.com) CLI (`claude`), to write post drafts and check hooks

Developed on Windows 11. The tests also pass on Ubuntu 24.04; macOS is untested.

## Setup

```sh
git clone https://github.com/mgoblimar/kwentong-pixel-studio.git
cd kwentong-pixel-studio
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -e ".[art]"           # leave out [art] if you will not generate images
```

## Quick start

The studio works on a separate content folder, marked by a `kpstudio.toml`. This makes a 4-second video with one sprite, no GPU needed.

1. Create a folder with these two files:

   `my-shorts/kpstudio.toml`

   ```toml
   [project]
   name = "My Shorts"

   [post]
   enabled = false    # true writes post.md with the claude CLI

   [git]
   commit = false     # true commits each render's sources
   ```

   `my-shorts/vault/Demo/Shorts/01 Hello.md`

   ```markdown
   ---
   status: scripted
   ---
   **Hook:** A red box slides into frame.

   ## Scenes
   1. The box slides in. (0-2s)
   2. It stops and says hello. (2-4s)
   ```

2. From inside `my-shorts`, add a sprite and scaffold the scene:

   ```sh
   mkdir assets
   python -c "from PIL import Image; Image.new('RGBA', (16, 16), (228, 59, 68, 255)).save('assets/box.png')"
   kpstudio new 01-hello
   ```

3. In `shorts/demo/01-hello/scene.json`, replace `shots` and `audio`:

   ```json
   "shots": [
     {"id": "s1", "start_s": 0, "end_s": 2,
      "actors": [{"id": "box", "sprite": "box", "path": [[0, 20, 110], [2, 60, 110]]}]},
     {"id": "s2", "start_s": 2, "end_s": 4, "text": "HELLO",
      "actors": [{"id": "box", "sprite": "box", "x": 60, "y": 110}]}
   ],
   "audio": {"music": {"preset": "calm", "mood": "warm", "gain": 0.5}}
   ```

4. Render it:

   ```sh
   kpstudio validate 01-hello
   kpstudio make 01-hello
   ```

The MP4 and GIF are in `exports/demo/01-hello/`.

## Content folder

| Path | Holds |
| --- | --- |
| `kpstudio.toml` | Settings: `[canvas]`, `[gif]`, `[audio]`, `[watermark]`, `[safe_zone]`, `[sprites]`, `[vault]`, `[git]`, `[post]`, `[hook]`, `[art]`, `[web]`, `[secrets]`, `[youtube]`, `[facebook]`, `[posting]`, `[board]`. All are optional. |
| `vault/<Series>/Shorts/NN Title.md` | One Markdown note per short. Works as an Obsidian vault, but Obsidian is not needed. |
| `assets/` | Sprites, `backgrounds/`, and `audio/` |
| `shorts/<series>/<NN-slug>/` | `scene.json`, plus an optional `effects.py` for custom drawing |
| `exports/<series>/<NN-slug>/` | MP4, GIF and `post.md` |

`kpstudio` uses `--project <folder>`, then the `KP_PROJECT` environment variable, then the nearest `kpstudio.toml` from the current folder upward.

A short's `effects.py` is Python code that runs when the short is validated or rendered. Only open content folders you trust.

## CLI commands

A short is `NN-slug` or `series/NN-slug`.

| Command | What it does |
| --- | --- |
| `kpstudio shorts [--status S] [--series S]` | List shorts |
| `kpstudio show <short>` | Note, shots, exports and last render |
| `kpstudio new <short>` | Create `scene.json` from the note's timed scenes |
| `kpstudio validate <short>` | Check `scene.json` without rendering |
| `kpstudio frames <short>` | Render native frames and a contact sheet |
| `kpstudio make <short> [--no-commit] [--skip-hook]` | Everything: frames, mix, MP4, GIF, export, render log |
| `kpstudio golden <short>` | Store hashes of an approved render, to catch later changes |
| `kpstudio status <short> <idea\|scripted\|animated\|posted>` | Set the note's status |
| `kpstudio posted <short> <youtube\|facebook\|tiktok> [--date] [--time] [--url] [--undo] [--skip\|--unskip]` | Mark a short as posted on one platform, or skip the platform |
| `kpstudio migrate-posting [--write]` | Fill the posting fields of older notes; shows a table first |
| `kpstudio hook <short>` | Check the opening line against your rules (uses `claude`) |
| `kpstudio post <short>` | Write the title, description and hashtags (uses `claude`) |
| `kpstudio series [name]` | Series notes, or one series part by part with warnings and the trailer date |
| `kpstudio set <short> key=value...` | Set episode fields (creature, teaser, planned_date, ...) in the note |
| `kpstudio teaser <short>` | End the part with the next creature's silhouette and the follow line (the finale gets the season 2 creature) |
| `kpstudio trailer <series> [--dry-run]` | Write the series trailer short and its note from the series data; never overwrites |
| `kpstudio sprites [query]` | Search sprites and animations |
| `kpstudio sounds [query]` | List sound files and generated presets |
| `kpstudio art "<prompt>" [options]` | Generate pixel art on Modal |
| `kpstudio art-batch <file.toml> [--dry-run]` | Many prompts in one Modal run |
| `kpstudio pixelize <raw.png> [options]` | Redo the pixel cleanup locally, for free |
| `kpstudio art-copy <run>/<seedN> <short> [--name N]` | Copy a cleaned draft into a short's `art/` folder |
| `kpstudio assets-tidy [--only FOLDER] [--write]` | Files in `assets/` that break the name format, with their new path and who names them. Writes nothing without `--write`. See `docs/assets.md`. |
| `kpstudio web [--port N] [--open]` | Local web page, on 127.0.0.1 only: shorts board with the next step, a Write tab for new ideas and note text, art gallery with review marks, assets browser. Works on a tablet. |
| `kpstudio connections` | Make the secrets folder and show the YouTube and Facebook sign-ins ([docs/youtube.md](docs/youtube.md), [docs/facebook.md](docs/facebook.md)) |
| `kpstudio mcp` | MCP server on stdio |

### Open the web page from another device

The page listens on 127.0.0.1 only. To reach it from your own devices, publish it inside your [Tailscale](https://tailscale.com) network and name the one address and login to accept:

```sh
export KP_WEB_HOST=my-machine.my-tailnet.ts.net    # PowerShell: $env:KP_WEB_HOST = "..."
export ALLOWED_LOGIN=me@example.com                # your Tailscale login
kpstudio web --port 8000
tailscale serve --bg 8000                          # never funnel, which is public
```

With `ALLOWED_LOGIN` set, any request without that login gets a 403, `http://127.0.0.1:8000` on the same machine included. `KP_WEB_HOST` without `ALLOWED_LOGIN` stops the page from starting.

To run it on a small cloud VM, so a tablet can use it with the laptop off, see [docs/azure.md](docs/azure.md).

## Use it from an AI agent (MCP)

Add this to your MCP client's config, for example `.mcp.json` in the content folder for Claude Code:

```json
{
  "mcpServers": {
    "kpstudio": {
      "command": "/path/to/kwentong-pixel-studio/.venv/Scripts/kpstudio",
      "args": ["mcp"],
      "env": {"KP_PROJECT": "/path/to/my-shorts"}
    }
  }
}
```

On macOS/Linux the command is in `.venv/bin/`.

| Tool | What it does |
| --- | --- |
| `list_shorts`, `get_short` | Find a short and read its plan and state |
| `new_short` | Scaffold `scene.json` from the note |
| `list_sprites`, `list_sounds` | Look up names to use in `scene.json` |
| `validate_scene` | Check the scene without rendering |
| `render_frames` | Render frames; `contact_sheet=true` returns the image |
| `make_short` | Render, mix, encode and export |
| `gen_art`, `gen_art_batch` | Generate pixel art on Modal (costs credits) |
| `copy_art` | Copy a cleaned draft into a short's `art/` folder |
| `check_hook`, `write_post` | Check the opening line; write the post draft |
| `set_status`, `save_golden` | Mark progress; lock an approved render |
| `list_series`, `get_series`, `set_fields` | Series parts and warnings; set episode fields in a note |
| `add_teaser`, `write_trailer` | Silhouette teaser at the end of a part; the series trailer (`dry_run=true` to preview) |

The usual loop is: `new_short`, edit `scene.json`, `validate_scene`, `render_frames`, `make_short`. No tool uploads or posts anything; uploading to YouTube is a button on the web page, for you to press.

## Art on Modal

Sign in once:

```sh
modal setup
```

Then, from the content folder:

```sh
kpstudio art "jeepney on a manila street at night" --scene --count 4
kpstudio art "shiba inu wearing a straw hat"
```

Each run starts a temporary Modal app, so there is nothing to deploy. The app loads the model on an L4 GPU, returns the raw images and stops after 60 idle seconds. Model weights are kept in a Modal Volume, so only the first run downloads them. A batch file sends many prompts to one warm container, so the model loads once. The pixel cleanup runs on your computer.

Results go to `art-out/`. Copy the ones you like into a short with `kpstudio art-copy` or the web page, or into `assets/` by hand to share them between shorts.

| Model | Notes |
| --- | --- |
| `klein-plain` | FLUX.2 [klein] 4B. The default. |
| `klein` | The same model with a public pixel-art LoRA |
| `sdxl` | SDXL with a public pixel-art LoRA |
| `kwentong` | The author's own LoRA. **Its weights are not in this repo**, so it works only if you put your own LoRA at `lora/kwentong-v1.safetensors` in your Modal Volume. |

Modal bills GPU time by use; see [modal.com/pricing](https://modal.com/pricing). Options, batch files, costs and model licenses are in [docs/art.md](docs/art.md).

## Art endpoint

An optional web endpoint, so an agent on another computer can request art. It uses `klein-plain` with your own sprites as style references.

```sh
python scripts/art_refs.py --project ../my-content --sprite hero_idle_0 --scene assets/backgrounds/room.png --upload
modal deploy -m kpstudio.art_api_modal
```

Every request needs a Modal proxy auth token, made in the Modal dashboard, in the headers `Modal-Key` and `Modal-Secret`. Anyone with the token can spend your credits.

`GET /refs` returns the reference names: `{"sprite": ["hero_idle_0"], "scene": ["room"]}`

`POST /generate` takes JSON:

| Field | Value |
| --- | --- |
| `prompt` | What to draw, up to 1000 characters. The style wording is added around it. |
| `refs` | 1 to 4 names from `/refs` |
| `count` | 1 to 4, default 2 |
| `seed` | Optional; the images use `seed`, `seed + 1` and so on. Random when left out. |
| `mode` | `"sprite"` (default; cut out, about 48 px wide) or `"scene"` (about 240 px wide) |

It returns:

```json
{"model": "klein-plain", "mode": "sprite", "prompt": "<as sent to the model>", "refs": ["hero_idle_0"], "seeds": [7],
 "preview_scale": 8, "images": [{"seed": 7, "raw_png": "<base64>", "preview_png": "<base64>", "width": 48, "height": 61}]}
```

`width` and `height` are the pixel art's own size; the preview is 8 times larger. `preview_png` is null if the cleanup failed. Errors have a `detail`: 422 for a bad field, 400 for an unknown reference, 502 when the GPU run failed.

The first request after a pause waits about a minute for the model to load, and requests run one after another. Let the client follow redirects: Modal answers with one after 150 seconds. Both containers stop after 60 idle seconds.

## Tests

```sh
pip install -e ".[dev,art]"
python -m pytest -q
```

The tests never call Modal, Claude or Google. One test compares a render with a private content folder and is skipped without it.

## License

The code is [MIT](LICENSE). The demo GIF is from the Kwentong Pixel shorts and is not covered by it: all rights reserved. The image models have their own licenses; see [docs/art.md](docs/art.md).
