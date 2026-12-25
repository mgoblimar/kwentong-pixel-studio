# Kwentong Pixel Studio

A local app that turns a short's `scene.json` into an MP4, GIF, `post.md` and an updated vault note. One Python package, `kpstudio`, holds every action; the CLI, the MCP server and the web page all call the same functions. No database, no Docker: the content project's files are the only state.

## Content project

The app works on a separate content repo, usually next to this one at `../kwentong-pixel` (vault, assets, `shorts/<series>/<NN-slug>/`). It finds it from `kpstudio.toml` in that repo or the `KP_PROJECT` environment variable, never from relative paths. Read content files only when the current step needs them.

## Layout

| Path | Holds |
| --- | --- |
| `deploy/azure/` | cloud-init, first boot, kp-setup and kp-backup (copy-only rclone backup of files not in git to Google Drive) for the Azure VM (docs/azure.md); run `build.py` after editing a script |
| `kpstudio/` | config, schema, validate, draw (helpers, assets, backgrounds), render (frames, effects, camera, contact sheet), sprites (auto index), text (pixel-font captions), audio (mix, loudness, library), synth (music presets, sfx), encode (ffmpeg, swap), watermark (channel name and MP4 owner tags, added while encoding), golden, vault (note fields, render log), gitops, make (pipeline), shorts (vault list, show, scaffold), series (series notes, episode fields, warnings, trailer date), teaser (silhouette teaser shot, series trailer), post (Haiku post.md), hook (Haiku check of the note's frame 1 line), art (pixel-art cleanup, runs) and art_modal (Modal GPU app), dance (reference video to dance.json, tempo, credit), dance_track (MediaPipe, run in the content repo's `.venv-pose`), rigs (a dance on a character, arm rules), mcp_server, cli, workflow (a short's steps and what is next, from its files), gallery (art runs: filters, review marks, reuse), review (what waits on the owner, for the To check tab), assets (read-only list of `assets/` and who uses each file), drafts (Write tab: new idea notes, note text edits), web (FastAPI page: app, templates, static) |
| `docs/backlog.md` | Ideas noted but not scheduled; read before adding features |
| `docs/art.md` | Modal setup, models, licenses and costs for `kpstudio art` |
| `docs/dance.md` | Setup, steps, rigs, overrides and credit for `kpstudio dance` |
| `tests/` | Validator tests, series notes and part label, silhouette, teaser, finale and trailer, the Sabit golden-frame test, one MCP and one web smoke test, workflow steps, art gallery and marks, assets page and refused paths, hook check with a fake Haiku, art with a fake GPU, dances with a made-up dancer |
| `.venv/` | Python 3.12 with Pillow, numpy, fastapi, uvicorn, jinja2, mcp, pytest; modal (optional `[art]` extra). On Linux the programs are in `.venv/bin/`, not `.venv\Scripts\` |

## Commands

- Setup: `python -m venv .venv` then `.venv\Scripts\python -m pip install -e ".[dev,art]"`; `modal setup` once for art
- Tests: `.venv\Scripts\python -m pytest -q`
- CLI, run inside the content repo: `kpstudio shorts`, `kpstudio show|new|hook|validate|frames|make|post|golden <NN-slug>`, `kpstudio status <NN-slug> <idea|scripted|animated|posted>`, `kpstudio set <NN-slug> key=value...` (episode fields only), `kpstudio series [name]`, `kpstudio teaser <NN-slug>`, `kpstudio trailer <series> [--dry-run]`, `kpstudio sprites [query]`, `kpstudio sounds [query]`, `kpstudio art "<prompt>" [--count --seed --grid --scene --model --strength --lock-scene]`, `kpstudio art-batch <file.toml> [--dry-run]`, `kpstudio pixelize <raw.png>`, `kpstudio art-copy <run>/<seedN> <NN-slug> [--name]` (cleaned draft into the short's `art/`, never overwrites), `kpstudio dance <NN-slug> [--person --counts --bpm --start --post-bpm --rig --name --handle --link]`. `make --no-commit` skips git, `--skip-hook` ignores a failed hook check.
- MCP: `kpstudio mcp` (stdio), registered in the content repo's `.mcp.json`; tools mirror the CLI and return the same text.
- Art: runs land in `[art] out` (default `art-out/`, not in git); nothing is written to `assets/`. `--model kwentong` is the channel's own LoRA; `[art] cleanup` and `palette` pick the cleanup (docs/art.md). Tests never call Modal (fake generator).
- Dance: the video sits in the short's `ref/` (never committed, exported or backed up); `dance.json` holds movement in body lengths plus the credit, and `rigs.draw` in effects.py puts it on a rig from `assets/rigs/`. The dancer's name is only ever typed by the owner; without one `post.md` says TODO and `make` warns. DWPose on Modal only after asking. Web part (To check) not built yet.
- Web: `kpstudio web [--port N] [--open]` serves 127.0.0.1 only (port from `[web] port`, default 8765); tabs `/` (board by status), `/review` (To check: scripts to approve, hook warnings, art batches not run, drafts to pick, previews, open checklist items; worked out from the files, posted shorts left out), `/write` (new idea form and the idea and script notes; `/write/<series>/<slug>` edits a note's text), `/series` (list, and `/series/<name>` table with warnings), `/art` (gallery, large view, New art form) and `/assets` (view only); filters and the open item live in the URL. Buttons call the same functions and show the same text; one action at a time (`/status` says what runs); non-local Host or cross-site Origin gets 403. For the tailnet (`tailscale serve`, never funnel), two environment variables, never in a repo: `KP_WEB_HOST` accepts one extra https host, `ALLOWED_LOGIN` refuses every request without that Tailscale login (localhost too); the host without the login does not start. A local `.claude/launch.json` (not in git) can run it against the content repo for the browser preview.
- Review marks: keep, fix or reject, saved in `<run>/review.json` in the art folder. A mark only labels or hides an image; nothing is deleted or changed.
- Web front end: plain JS, no build step. `site.js` swaps `<main>` after an action (`kp:loaded` event), so pages keep scroll, focus and open sections. Colours are the variables at the top of `site.css`, light and dark. Below 1100 px the tabs get their own row and the board two columns; `pointer: coarse` raises touch targets to 44 px. A button with `data-keep-on-fail` keeps what was typed when its action fails, and an action that returns `url` (Report.link) opens that page. Pixel art is `.pixel`, at whole-number zoom.
- Project settings live in the content repo's `kpstudio.toml` (canvas, gif, audio loudness, watermark, safe zone, sprite roots, vault notes glob, git commit). New behaviour goes behind a setting there, not a hardcoded path, so other projects can reuse the app.
- Series: a vault note with `kind: series` (series, title, parts, label "Part {n}/{parts}", follow_line, finale_line, trailer, playlist_youtube), found by `[vault] series` (default `*/*.md`). Episodes are notes whose `series` matches; position is `part`, else `number`. Warnings: parts planned out of order, missing planned_date, teaser not pointing at the next part, trailer under `[series] trailer_lead_days` (default 2) before Part 1. The last part's teaser is the season 2 one (`finale_creature` and `finale_line` in the series note), so `auto` there is not a warning. A note with `kind: trailer` is the series trailer, not a part.
- Part label: scene.json `"label": "PART 1/10"` (or a caption spec) is drawn on every frame; y from `[series] label_y` (default 27, so 208-280 px of 1920). Validate errors when it leaves the safe zone or differs from the series note's label for the part, and warns outside `[series] label_band` (200-300 px) or when a caption overlaps it.
- Silhouette: an actor with `"silhouette": true` (or `[r,g,b]`, or `{"color", "rim"}`) is drawn as one dark shape. `[creatures]` in kpstudio.toml maps a creature name in slug form (`white-lady`) to `sprite` and signature `sound`; `[teaser]` sets length_s (1.75), background, color, rim and y.
- Teaser: `teaser` appends or replaces the last shot `teaser` (next part's first creature, its sound tagged `"shot": "teaser"`, the follow line under it). Trailer: `trailer` writes `<series folder>/Shorts/00 Trailer.md` and `shorts/<series>/00-trailer/scene.json` from the series note's `## Trailer` beats (the beat that mentions a silhouette becomes one cut per part); it never overwrites.
- A short's custom drawing lives in its own `effects.py` (functions `f(ctx, canvas, t, a)` plus optional `checks(ctx)`); see `shorts/tikbalang/01-sabit/effects.py` in the content repo.

## Fixed decisions

- Canvas 135x240, 8x scale, 30 fps. A shot may override `canvas` on purpose; a short may add an `effects.py` for custom layers.
- Render native-size frames, one contact sheet, then ffmpeg nearest-neighbor upscale to 1080x1920. Encode to a temp file, then swap (the MP4 may be open in a player).
- The app edits only vault frontmatter (status, series, number, slug, posted_youtube, posted_tiktok, and the episode fields creature, teaser, planned_date, pinned_youtube, pinned_tiktok, lore_check) and the `## Render log` section. Edit frontmatter line by line; never re-dump YAML. The one new note it writes on its own is the series trailer, once, never over an existing one. The Write tab (`drafts`) writes the owner's own text: a new idea note (exclusive create, never over a file, a number not already used in the series) and a note's text below the frontmatter, refused when the note changed after the page opened; the frontmatter lines stay as they were.
- Git: commit only the paths the app wrote (`git add <paths>`), never `-A`.
- `post.md` is written by Haiku through `claude -p --model haiku`, run lean from a temp folder (`--tools "" --strict-mcp-config --setting-sources ""`, no slash commands, no session). `make` writes it only if missing; `post` rewrites it. Tests never call it (`[post] enabled = false`).
- Hook check: `[hook] mode` is off, warn or block (default off). `frames` only warns; `make` stops on a fail in block mode. The verdict is kept in the short's `hook.json` until the hook line or rules change; shorts with `golden.json` are skipped; a missing Haiku never blocks.
- Tools return short text, never images, except the contact sheet when asked.
- Never post, upload, or sign in to YouTube or TikTok.

## How to work here

- Build order: phases 0 to 5 in the plan; each phase is a fresh, small session. Show the plan for a phase before changing files.
- Keep tests small and useful: validator cases, the golden-frame check, one smoke test per entry point. No coverage target, no planner or review agents unless asked.
- Skip the global "research first" step (gh search, registries) unless a new dependency is being chosen.
- Windows laptop with little RAM: stream work, do not hold all frames in memory.
- Writing style: plain, professional and brief. Commits use conventional types (feat, fix, chore, docs, test).
