# n8n and the Sheet

## After an export

After a successful export the studio sends one POST to n8n, which adds or updates the row with that title and sets its status to "exported".

It is on when both are there:

- `[n8n] export_url` in the content project's `kpstudio.toml`
- `N8N_EXPORT_TOKEN=` in `secrets.env` (VM: `/var/lib/kpstudio/secrets/secrets.env`, laptop: `C:\Users\<you>\.kpstudio\secrets\secrets.env`)

The file is read at each export, so a changed secret needs no restart.

| Field | From |
| --- | --- |
| `title` | the note's file name, e.g. `31 Round fruits`; renaming the note makes a new row |
| `date`, `youtube_time` | `planned_date`, `planned_time` |
| `facebook_date`, `facebook_time` | the note's own ones, else the planned ones; with only a `facebook_date`, the usual time |
| `tiktok_date`, `tiktok_time` | the note's own ones, else the planned ones |
| `platforms` | `[posting] platforms` without the note's `skip_platforms` and without those the studio already uploaded to, e.g. `youtube, facebook, tiktok`; or `manual` |
| `caption` | title, description and hashtags of `post.md`, as Copy caption gives them |
| `file_name` | the export, e.g. `31-round-fruits.mp4` |

`manual` is for a dance, a `post.md` that says "the export is silent", or a note with `post_by_hand: true`. Add that line for a trending sound before the first export; the studio cannot tell by itself.

Times are Manila time, 24 hours: `09:00`. A note without a time gets `[youtube] publish_time`.

Nothing is sent when the date, platforms or caption is missing (an empty one would clear its cell), when the short is already posted or sent everywhere by the studio, or when the export failed. The export's report says so.

The call runs in the background: 10 seconds at most, tried again once if there is no answer. A failure is one line in the log (`journalctl --user -u kpstudio-web`). 403 means the secret is wrong.

## The Schedule tab

One line per app: a tick, a date and a time. `date` is YouTube's day in the Sheet; without YouTube it is the first other app's. TikTok can have its own day once the Sheet has a `tiktok_date` column; add it only when n8n reads it.

It shows the Sheet's rows. While a row is `exported` and nothing is posted, Save changes its date, times and platforms in the Sheet and in the note, Send caption copies the text of `post.md` to it, and Approve sets it to `approved in studio`, which is what n8n looks for; it must be spelled exactly so. An approval in Telegram is n8n's own and gives `approved`. The studio treats both the same. A `skipped` row has Put back in queue, which makes it `exported` again; it is refused when something is posted already. Everything else is view only. Each button looks at the row again first and stops if it changed.

Approve is refused while a platform is ticked that the studio itself has uploaded to, because n8n would post it a second time. The other way round, the short's page holds back YouTube and Facebook while the row is approved, and after n8n uploaded there. To post it from the studio after all, first set its status to `skipped` in the Sheet.

If the Sheet is down, Approve cannot work: n8n reads it there. Upload on the short's page instead, and do not approve that short later.

### What n8n did

**Check n8n's results** on the Schedule tab copies `youtube_id`, `facebook_id` and `tiktok_sent` into the notes, so the short's page, the board and the series list know about them. On the VM this also happens every hour while the web page runs. On the laptop only the button does it, because two computers changing the same notes would clash in git. It never changes the Sheet, and never replaces what a note has.

An ID means uploaded, not public. n8n leaves a YouTube video private and a Reel a draft when the time is too close, and does not look again later. So the studio says scheduled, private, draft or uploaded, and you mark it as posted; for Facebook, Check Facebook asks the real state. `tiktok_sent` means the video was sent to you on Telegram.

Two optional columns make this exact, if n8n fills them in together with the IDs: `youtube_publish_at` (`2026-12-31 18:00` or `private`) and `facebook_publish_at` (`2026-12-31 18:00` or `draft`). Without them, an upload counts as scheduled only if its time is at least 15 minutes ahead when the studio looks.

### Backup

While the web page runs, the studio saves the tab once a day as `exports/sheet-backup/<date>.csv` and keeps the newest 14. `kpstudio sheet-backup` saves one right now. It only reads the Sheet. On the VM these files go to Google Drive with the videos, so there are three copies: the Sheet, the VM and the backup folder in Drive.

For a small mistake, use File > Version history in the Sheet first. To restore from a file: open the Sheet, File > Import > Upload, choose **Insert new sheet(s)** and untick **Convert text to numbers, dates and formulas**, so the long post IDs stay whole. Then copy the rows you need. Do not replace the Queue tab while n8n is running.

### Setup, once

The studio opens the Sheet as a service account, a robot user that sees only what you share with it.

1. Open [Google Cloud](https://console.cloud.google.com/) with your personal Gmail and make a project, e.g. `kp-sheet`. No billing is needed.
2. APIs & Services > Library: find **Google Sheets API** and press **Enable**.
3. IAM & Admin > Service Accounts > **Create service account**. Name it `kp-studio`, give it no roles, and finish.
4. Open it, then Keys > Add key > Create new key > **JSON**. A file downloads. Never share it or put it in a chat.
5. Open the Sheet, press **Share**, paste the robot's address (`kp-studio@...iam.gserviceaccount.com`) and choose **Editor**.
6. Put the file in the secrets folder of the computer the studio runs on, named `google-sheet.json`. VM: `/var/lib/kpstudio/secrets/`, then `chmod 600` it. Laptop: `C:\Users\<you>\.kpstudio\secrets\`. Delete the download.
7. In the content project's `kpstudio.toml`:

```toml
[sheet]
id = "..."        # the long part of the Sheet's address, between /d/ and /edit
tab = "Queue"
```

8. Row 1 of the Sheet needs the columns `youtube_time`, `facebook_date`, `facebook_time` and `tiktok_time`; their order does not matter.
