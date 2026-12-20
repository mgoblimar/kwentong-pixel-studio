# Backlog

Ideas noted while building, not scheduled yet. Pull one into a phase only when a real short needs it.

| Item | Why | When |
| --- | --- | --- |
| Shared effects library (`kpstudio/fx/` or `assets/effects/`) | Jeepney, dust and eye glow live in 01 Sabit's effects.py. Copying them into a second short would fork them. | The first time a second short needs one of them: move it, import it from both. |
| Private git remotes for both repos | Only copy of the history is on the laptop. `exports/` is not in git; it relies on the Drive sync. | Whenever the owner creates the GitHub repos; then `git remote add` and push. |
| Effect actors in safe-zone and overlap checks | Checks only see sprite actors; effects can report their own problems through `checks(ctx)`. | If a short leans on effects for its characters. |
| Lowercase and more glyphs in the caption font | Font is uppercase 5x7 plus Ñ and basic punctuation; unknown characters show as `?` and validate warns. | When a caption needs them. |
| `kpstudio new` scaffold (scene.json from the vault note) | Phase 3 adds `new_short` as an MCP tool; the CLI can share it. | Phase 3. |
| Subagent list cost (3.9k tokens per session) | No setting hides global subagents per project. | If Claude Code adds one, or the owner trims `~/.claude/agents`. |
| 01 Sabit audio at -17.7 LUFS | Approved before the loudness pass existed; plays about 4 dB quieter than -14. | Only if the owner ever re-renders it. |
