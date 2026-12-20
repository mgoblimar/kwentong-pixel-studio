# Kwentong Pixel Studio

A local app that turns a short's `scene.json` into an MP4, GIF, `post.md` and an updated vault note. One Python package, `kpstudio`, holds every action; the CLI, the MCP server and the web page all call the same functions. No database, no Docker: the content project's files are the only state.

## Content project

The app works on a separate content repo, by default `../kwentong-pixel` (vault, assets, `shorts/<series>/<NN-slug>/`). It finds it from `kpstudio.toml` in that repo or the `KP_PROJECT` environment variable, never from relative paths. Read content files only when the current step needs them.

## Layout

| Path | Holds |
| --- | --- |
| `kpstudio/` | config (find content repo), schema (scene.json), validate, draw (helpers, assets, backgrounds), render (frames, effects, contact sheet), audio (numpy mix), encode (ffmpeg, swap), golden, make (pipeline), cli. Later: sprites, vault, post, art, mcp_server, web/ |
| `tests/` | Validator tests, the Sabit golden-frame test, one MCP smoke test |
| `.venv/` | Python 3.12 with Pillow, numpy, fastapi, uvicorn, jinja2, mcp, pytest |

## Commands

- Setup: `python -m venv .venv` then `.venv\Scripts\python -m pip install -e ".[dev]"`
- Tests: `.venv\Scripts\python -m pytest -q`
- CLI, run inside the content repo: `kpstudio validate|frames|make|golden <NN-slug>`
- A short's custom drawing lives in its own `effects.py` (functions `f(ctx, canvas, t, a)` plus optional `checks(ctx)`); see `shorts/tikbalang/01-sabit/effects.py` in the content repo.

## Fixed decisions

- Canvas 135x240, 8x scale, 30 fps. A shot may override `canvas` on purpose; a short may add an `effects.py` for custom layers.
- Render native-size frames, one contact sheet, then ffmpeg nearest-neighbor upscale to 1080x1920. Encode to a temp file, then swap (the MP4 may be open in a player).
- The app edits only vault frontmatter (status, series, number, slug, posted_youtube, posted_tiktok) and the `## Render log` section. Edit frontmatter line by line; never re-dump YAML.
- Git: commit only the paths the app wrote (`git add <paths>`), never `-A`.
- `post.md` is written by Haiku through `claude -p --model haiku`, run lean (no tools, no MCP).
- Tools return short text, never images, except the contact sheet when asked.
- Never post, upload, or sign in to YouTube or TikTok.

## How to work here

- Build order: phases 0 to 5 in the plan; each phase is a fresh, small session. Show the plan for a phase before changing files.
- Keep tests small and useful: validator cases, the golden-frame check, one smoke test per entry point. No coverage target, no planner or review agents unless asked.
- Skip the global "research first" step (gh search, registries) unless a new dependency is being chosen.
- Windows laptop with little RAM: stream work, do not hold all frames in memory.
- Writing style: plain, professional and brief. Commits use conventional types (feat, fix, chore, docs, test).
