# Uploading to YouTube

The Upload button on a short's page sends its exported MP4 to your channel as a private video, or a scheduled one when the note has a `planned_date`. Nothing is uploaded unless you press it.

## 1. Make the Google app (console.cloud.google.com, about 10 minutes)

Use the personal Gmail account. Make a new project: `kp-backup` is published, and this one stays in Testing.

1. console.cloud.google.com/projectcreate: name it `kp-upload`, location **No organization**. Check that it stays selected at the top of the page in every step below.
2. **APIs & Services > Library > YouTube Data API v3 > Enable**.
3. **Google Auth Platform > Get started**: app name `kp-upload`, your Gmail as support and contact email, audience **External**.
4. **Audience > Test users > Add users**: the Google account that owns the channel. Leave the status on **Testing**.
5. **Data Access > Add or remove scopes**: `https://www.googleapis.com/auth/youtube.upload`, then save. No other scope.
6. **Clients > Create client > Web application**, name `kpstudio`. Under **Authorized redirect URIs** add the address the Connections page shows, once for each place you open the studio:
   - Laptop: `http://127.0.0.1:8765/connections/youtube/callback`
   - VM: `https://kp-cloud.<your-tailnet>.ts.net/connections/youtube/callback`
7. Keep the client ID and client secret on screen for the next step.

## 2. Put the client ID and secret in secrets.env

Type them only into this file, never into a chat, a repo or `kpstudio.toml`.

| Where | File |
| --- | --- |
| Laptop | `C:\Users\<you>\.kpstudio\secrets\secrets.env` |
| VM | `/var/lib/kpstudio/secrets/secrets.env` |

`kpstudio connections`, run in the content repo, makes the folder and an empty `secrets.env`, and says what is missing. On the VM, `kp-setup` runs it. A VM made before this feature has the old scripts, so first run:

```sh
kp-setup update
sudo install -m 755 ~/kwentong-pixel-studio/deploy/azure/kp-setup.sh /usr/local/bin/kp-setup
sudo install -m 755 ~/kwentong-pixel-studio/deploy/azure/kp-backup.sh /usr/local/bin/kp-backup
kp-setup
nano /var/lib/kpstudio/secrets/secrets.env
```

Fill in the two lines and save:

```
YOUTUBE_CLIENT_ID=...apps.googleusercontent.com
YOUTUBE_CLIENT_SECRET=...
```

## 3. Connect

Open **Connections** and press **Connect**. Google warns that it has not verified the app; it is your own, so choose **Continue**, and pick the account or channel to upload to. The page then shows the day the sign-in ends.

In Testing, Google ends the sign-in 7 days after you connect. Press **Reconnect** before or after that. The short's page warns when less than a day is left.

## What is uploaded

- **Title:** from `post.md`, cut to 100 characters, without `<` and `>`.
- **Description:** the description, the source note, the dance credit and the hashtags. The hashtags are also the tags.
- A `post.md` with TODO in one of these is refused.
- **Private or scheduled:** with a `planned_date` that is at least 30 minutes ahead, the video is private and YouTube makes it public that day at the note's `planned_time` (like `"19:00"`), or at `publish_time` without one. A date that has passed, no date, or a short already posted on YouTube stays private.
- The note gets `youtube_id`, `youtube_status` (`private` or `scheduled`), `uploaded_at` and, when scheduled, `youtube_publish_at`. With a `youtube_id` a short is not uploaded again.
- **Deleted videos:** the app cannot see your channel, so it does not notice a video you delete in YouTube Studio. Press **I deleted it on YouTube** on the short's page afterwards; it clears these fields, `posted_youtube` and `youtube_url`, and sends nothing to YouTube.
- **Sound:** Silent sends a copy without an audio track, made in the short's `render/` folder; the exported MP4 is never changed. Studio sound sends `<slug>_studio.mp4`, a copy next to the export with the same picture and its music and effects at -14 LUFS (`[audio] loudness_lufs`). A short that needs a song (it has a `dance*.json`, or `post.md` says "the export is silent") can only go out Silent; the others start on Studio sound.
- **AI label:** YouTube's "altered or synthetic content" answer, for videos that look real. It is off unless you tick it.
- **Upload again** sends a second video and puts the new id in the note. The first one stays on YouTube until you delete it there.
- If the connection breaks for good, upload again from the same panel. It continues the same video.

- **Made for kids:** the answer in `made_for_kids`. It is your legal statement, so the panel asks at every upload, with **Not made for kids** ticked unless `made_for_kids` says otherwise. Your answer is saved in the note as `made_for_kids`.
- **Thumbnail:** your own `thumbnail.png` or `thumbnail.jpg` in the short's folder, `shorts/<series>/<NN-slug>/`. It must be 9:16, at least 640 high (1080x1920 is good) and at most 50 MB. Without one, YouTube picks a frame. YouTube needs to finish processing first, so the app waits `thumbnail_wait_s` and then sends it. If it does not show after a few minutes, press **Send thumbnail again** on the short's page. The channel must be verified (youtube.com/verify).
- **Playlist:** set it yourself in YouTube Studio. Google allows it only with a permission that can also change and delete videos, which this app does not ask for.

## Settings (kpstudio.toml, all optional)

```toml
[secrets]
dir = "/var/lib/kpstudio/secrets"        # Linux
dir_windows = "~/.kpstudio/secrets"      # Windows

[posting]
platforms = ["youtube", "tiktok", "facebook"]   # where a short goes; skip_platforms in a note takes one off

[posting.extra]            # marked by hand, never uploaded to
instagram = { name = "Instagram", from = "2027-01-01" }   # from: only shorts planned on that day or later

[youtube]
enabled = true
sign_in_days = 7           # 0 once the Google app is published
publish_time = "18:00"
utc_offset = "+08:00"
made_for_kids = false      # where the box on the panel starts
thumbnail_wait_s = 120     # raise it if thumbnails often do not show
```

## How the sign-in is kept

`tokens.json` is encrypted. On the VM the key is kept by `systemd-creds` and decrypted to memory by `kp-secrets.service`. On Windows the key is `token.key` in the same folder, and only your Windows account can open the folder. The backup and git leave all of it out, so on a new computer you connect again.

**Disconnect** also takes the permission back at Google, which ends the sign-in on the laptop and the VM together.
