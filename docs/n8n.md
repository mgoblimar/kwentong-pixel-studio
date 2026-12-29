# n8n: tell the Sheet that an export finished

After a successful export the studio sends one POST to n8n, which adds or updates the row with that title and sets its status to "exported".

It is on when both are there:

- `[n8n] export_url` in the content project's `kpstudio.toml`
- `N8N_EXPORT_TOKEN=` in `secrets.env` (VM: `/var/lib/kpstudio/secrets/secrets.env`, laptop: `C:\Users\<you>\.kpstudio\secrets\secrets.env`)

The file is read at each export, so a changed secret needs no restart.

| Field | From |
| --- | --- |
| `title` | the note's file name, e.g. `31 Round fruits`; renaming the note makes a new row |
| `date` | `planned_date` |
| `platforms` | `[posting] platforms` without the note's `skip_platforms`, e.g. `youtube, facebook, tiktok`; or `manual` |
| `caption` | title, description and hashtags of `post.md`, as Copy caption gives them |
| `file_name` | the export, e.g. `31-round-fruits.mp4` |

`manual` is for a dance, a `post.md` that says "the export is silent", or a note with `post_by_hand: true`. Add that line for a trending sound before the first export; the studio cannot tell by itself.

Nothing is sent when a field is missing (an empty one would clear its cell), when the short is already posted, or when the export failed. The export's report says so.

The call runs in the background: 10 seconds at most, tried again once if there is no answer. A failure is one line in the log (`journalctl --user -u kpstudio-web`). 403 means the secret is wrong.
