# Backlog

Ideas noted while building, not scheduled yet. Pull one into a phase only when a real short needs it.

| Item | Why | When |
| --- | --- | --- |
| Shared effects library (`kpstudio/fx/` or `assets/effects/`) | Jeepney, dust and eye glow live in 01 Sabit's effects.py. Copying them into a second short would fork them. | The first time a second short needs one of them: move it, import it from both. |
| Effect actors in safe-zone and overlap checks | Checks only see sprite actors; effects can report their own problems through `checks(ctx)`. | If a short leans on effects for its characters. |
| Lowercase and more glyphs in the caption font | Font is uppercase 5x7 plus Ñ and basic punctuation; unknown characters show as `?` and validate warns. | When a caption needs them. |
| Subagent list cost (3.9k tokens per session) | No setting hides global subagents per project. | If Claude Code adds one, or the owner trims `~/.claude/agents`. |
| 01 Sabit audio at -17.7 LUFS | Approved before the loudness pass existed; plays about 4 dB quieter than -14. | Only if the owner ever re-renders it. |
| Copy a kept draft into a short's `art/` from the Art tab | Keepers are still copied by hand, the one step the web page cannot do. | If copying by hand keeps slowing shorts down. |
| Choose the short in the New art form | Runs link to a short only through the folder name, so single prompts often show as not linked. | With the item above. |
