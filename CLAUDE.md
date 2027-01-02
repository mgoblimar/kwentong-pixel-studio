# Kwentong Pixel Studio

A local app that turns a short's `scene.json` into an MP4, GIF, `post.md` and an updated vault note. Every action is one function in `kpstudio`; the CLI, the MCP server and the web page all call it and show the same text. No database: the content project's files are the only state.

Bug reports: find the tab or tool in `FEATURES.md`. How a part works: the text at the top of its module. Setup and models: `docs/art.md`, `docs/assets.md`, `docs/dance.md`, `docs/azure.md`, `docs/youtube.md`, `docs/facebook.md`, `docs/tiktok.md`, `docs/n8n.md`. What is kept on which computer: `docs/where.md`. Before adding a feature: `docs/backlog.md`.

## Content project

A separate git repo, usually `../kwentong-pixel` (vault, assets, `shorts/<series>/<NN-slug>/`), found from its `kpstudio.toml` or `KP_PROJECT`, never from relative paths. Read content files only when the step needs them. New behaviour goes behind a setting in that file, so other projects can reuse the app.

"Pull the Hermes inbox": follow `.claude/skills/hermes-inbox/SKILL.md` in the content repo.

## Ask first

- Before pushing anything but tested, finished work to `main`. That one is pushed without asking, then `kp-setup update` on the VM (`ssh azureuser@kp-cloud`), so the VM stays up to date. If it fails, say so at once.
- Before anything that costs Modal credits.
- Before `--send` / `send_to_modal`: it sends the dancer's picture off this computer, so the owner must say yes to that very clip.
- Before adding to the exceptions in `pyproject.toml`, or turning a lint or type rule off.

## Never

- Press Upload, Connect or the Schedule tab's Approve, or start an upload or a sign-in any other way: only the owner does, on the web page. No MCP tool or CLI command may upload. Nothing is sent to TikTok, except to the owner's own inbox with that button while `[tiktok] enabled` is on.
- Read, print or ask for `secrets.env`, `tokens.json` or `token.key`; they stay in the `[secrets]` folder, outside both repos.
- Guess a dancer's name. Only the owner types it; without one `post.md` says TODO.
- Commit, export or back up a short's `ref/` (other people's videos).
- Put `KP_WEB_HOST` or `ALLOWED_LOGIN` in a repo, or serve the page with `tailscale funnel`.
- Overwrite the owner's files: new notes, art copies and trailers are created once.

## Fixed decisions

- Canvas 135x240, 8x scale, 30 fps. A shot may override `canvas` on purpose. Custom drawing goes in the short's own `effects.py`; `shorts/tikbalang/01-sabit/effects.py` in the content repo is the example.
- Upscale with nearest-neighbor only. Encode to a temp file, then swap: the MP4 may be open in a player.
- The app edits only the vault frontmatter fields in `vault.FIELDS` and the `## Render log` section, line by line; never re-dump YAML. Only the Write tab changes a note's text, and only with the owner's own words.
- Git in the content repo: commit only the paths the app wrote, never `add -A`.
- An approval belongs to the exact output (`golden.json`, the fingerprint in `dance.json`). If the output changes, the owner approves again on the short's page (Steps or Dance tab); the board's badges lead there.
- Haiku runs lean through `claude -p` (no tools, MCP or settings). If it is missing, nothing is blocked.
- Tools return short text, never images, except the contact sheet when asked.
- The web page listens on 127.0.0.1 only. Plain JS, no build step; pixel art at whole-number zoom; 44 px targets on touch.

## Working here

- Python is in `.venv\Scripts\` (Linux: `.venv/bin/`). Set up with `pip install -e ".[dev,art]"`.
- A hook runs ruff and pyright on each edited Python file. Before a commit: `.venv\Scripts\python scripts\check.py` (lint, types, all tests, under a minute).
- After a visible change: `.venv\Scripts\python scripts\look.py [NN-slug]`, then open the pictures in `look/` and judge those, not the diff. It checks an exported video too, but never renders one.
- Tests never call Modal, Haiku or Google. Keep them small: no coverage target, no planner or review agents unless asked.
- After editing a script in `deploy/azure/`, run its `build.py`.
- Little RAM on this laptop: stream work, never hold all frames in memory.
- Show the plan before a big change. Skip the global "research first" step unless choosing a new dependency.
- Comments only for what the code can't say: a reason, a unit, an outside link.
- Writing style: plain, professional and brief. Commits: feat, fix, chore, docs, test.
