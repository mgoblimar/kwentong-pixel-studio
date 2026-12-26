# Facebook Reels

The Facebook card on a short's page sends its exported MP4 to your Page as a Reel: scheduled when the note has a `planned_date` that Facebook accepts, else a draft. Nothing is uploaded unless you press it.

## 1. Put the privacy page online

Meta needs a public privacy address before the app can go Live. On GitHub: **Settings > Pages > Deploy from a branch**, branch `main`, folder `/docs`, **Save**. After a minute or two these open:

- Privacy policy: `https://mgoblimar.github.io/kwentong-pixel-studio/privacy.html`
- Data deletion instructions: `https://mgoblimar.github.io/kwentong-pixel-studio/privacy.html#delete`

`docs/.nojekyll` must stay: without it GitHub would also turn `privacy.md` (kp-backup's) into `privacy.html`.

## 2. Make the Meta app (developers.facebook.com/apps)

Use the Facebook account that manages the Page. Meta renames its menus now and then.

1. **Create app**, name `kp-upload` (names with "Facebook" or "FB" are refused), your email. Use case: **Manage everything on your Page**.
2. **Use cases > Customize**: add `pages_read_engagement` and `pages_manage_posts`; `pages_show_list` is there already. The studio asks only for these three, whatever else is listed.
3. **Facebook Login for Business > Settings > Valid OAuth Redirect URIs**: the address the Connections page shows, `https://kp-cloud.<your-tailnet>.ts.net/connections/facebook/callback`. Keep Client OAuth login, Web OAuth login and Strict mode on.
   The laptop's `http://localhost:8765/connections/facebook/callback` needs no entry, but Meta accepts it only until the app is Live. So connect the laptop before step 5 of this list, or use the VM only.
4. **App settings > Basic**: the two addresses from part 1 under **Privacy Policy URL** and **User data deletion** (choose the instructions URL), a category, and an icon without Facebook's logo. **App ID** and **App secret** are on this page too.
5. Go **Live** (Publish) only after a first draft has worked. Until then only people with a role on the app can see its posts. The app needs no App Review while you, its administrator, are the only user.

## 3. Put the App ID and secret in secrets.env

Type them only into this file, never into a chat, a repo or `kpstudio.toml`. Add the two lines if the file does not have them:

```
FACEBOOK_APP_ID=...
FACEBOOK_APP_SECRET=...
```

Laptop: `C:\Users\<you>\.kpstudio\secrets\secrets.env`. VM: `/var/lib/kpstudio/secrets/secrets.env`.

## 4. Connect

**Connections > Facebook > Connect**, allow the three permissions and tick the Page, then choose it in the studio. Only that Page's token is kept, encrypted like the YouTube sign-in. It has no end date, but Facebook can end it, for example after a password change; then the studio says Reconnect. **Disconnect** removes it from this computer. The permission itself is removed at facebook.com/settings?tab=business_tools.

If Facebook asks for a login configuration, make one under **Facebook Login for Business > Configurations** (user access token, the same three permissions) and put its ID in `config_id` below.

## What is uploaded

- **Text:** a Reel shows no title of its own, so the title is the first line. Then the same as on YouTube: the description, source note, dance credit and hashtags from `post.md`. TODO in one of these is refused.
- **Scheduled or draft:** scheduled at the note's `planned_time`, or `[youtube] publish_time` without one, when `planned_date` is 30 minutes to 29 days ahead. Otherwise, or when the short is already posted on Facebook, it is a draft that you publish in Meta Business Suite.
- **Its own date:** `facebook_date` and `facebook_time` in the note replace the planned ones for Facebook only: `kpstudio set <short> facebook_date=2026-12-28 facebook_time=14:00`.
- **Checks:** 3 to 90 seconds, 9:16, at least 540x960, 24 to 60 frames a second.
- **Sound:** Facebook asks for 48 kHz stereo AAC, and its docs do not say whether a video without an audio track is accepted. So the studio sends a copy: Studio sound is the same `<slug>_studio.mp4` as for YouTube (-14 LUFS), Silent has a silent track and is made in the short's `render/` folder. The exported MP4 is never changed.
- **Keep as draft:** shown when the Reel would be scheduled. It starts ticked for a short that needs a song (it has a `dance*.json`, or `post.md` says "the export is silent"), and Facebook itself starts unticked there, so it does not go out without its song.
- **Songs:** Facebook's upload cannot attach a song from its music library. Meta Business Suite's editor for an uploaded draft has only Trim and Crop (seen December 2026), so a Reel that needs a song is made by hand on Facebook. Which songs a Page may use is up to Facebook, and it can mute or block a Reel over its music.
- **AI label:** Facebook's "created or edited using AI". It is off unless you tick it.
- **Limit:** at most 30 Reels in 24 hours, as Facebook allows per Page. The laptop and the VM count separately.
- **Check Facebook** reads the Reel back and writes `facebook_publish_at`, `facebook_url` and, once it is public, `posted_facebook` in the note. It changes nothing on Facebook.
- The note gets `facebook_id`, `facebook_status` (`draft` or `scheduled`), `facebook_publish_at` when scheduled, `facebook_at`, `facebook_sound` and `facebook_ai`. With a `facebook_id` a short is not uploaded again, except with **Upload again**. After deleting a Reel, press **I deleted it on Facebook**.
- After sending, the studio waits up to `check_s` seconds for Facebook to accept the video. If Facebook could not use it, the note is cleared and the card says why.

## Settings (kpstudio.toml, all optional)

```toml
[facebook]
enabled = true
config_id = ""       # a Facebook Login for Business configuration, used in place of the permission list
check_s = 120
```
