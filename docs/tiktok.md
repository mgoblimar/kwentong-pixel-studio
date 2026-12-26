# TikTok inbox (off by default)

Sends a short's exported MP4 to your own TikTok inbox. You then open the notice in the TikTok app, add the caption and sound, and post it there. The studio never posts, and TikTok takes no caption with the video.

**Result: it works.** On 26 December 2026 a video sent from the laptop, through a sandbox without app review, reached the inbox of the owner's own account ("Your content from KP Upload is ready"). The draft opens in the TikTok app on a phone, where a song can be added; on the website the notice cannot be opened. Signing in from the VM is not tried yet. Share to TikTok stays on the card.

## What TikTok's docs say (December 2026)

- A sandbox works without app review, for up to 10 of your own accounts, called target users.
- A sandbox gives no access to posting **public** videos. The docs do not say whether inbox uploads work there, and the upload guide says that the app must be approved for `video.upload`. The try showed that they do.
- At most 5 uploads that you have not posted yet in 24 hours.

## Set up

You do every sign-up and sign-in yourself. Menu names may differ a little.

1. Open <https://developers.tiktok.com>, sign up, then **Manage apps** > **Connect an app**. Choose yourself as the owner.
2. On the app's page, switch the toggle beside its name from **Production** to **Sandbox**, then **Create Sandbox**. Do not submit anything for review.
3. In the sandbox, add the products **Login Kit** and **Content Posting API**. Leave **Direct Post** off.
4. Under **Scopes**, add `video.upload`. TikTok adds `user.info.basic` (picture and display name) by itself; the studio does not ask for it or use it.
5. Under **Login Kit**, add the redirect address that the studio's Connections page shows:
   - laptop, platform **Desktop**: `http://127.0.0.1:8765/connections/tiktok/callback`
   - VM, platform **Web**: `https://<the VM's address>/connections/tiktok/callback`
6. Click **Apply changes**.
7. Under **Sandbox settings** > **Target users**, add your TikTok account. It can take up to an hour to show.
8. Copy the **sandbox's** client key and secret, not the production ones, into `secrets.env` in the secrets folder:

   ```
   TIKTOK_CLIENT_KEY=
   TIKTOK_CLIENT_SECRET=
   ```

9. In the content project's `kpstudio.toml`:

   ```toml
   [tiktok]
   enabled = true
   ```

10. Open **Connections** and press **Connect** under TikTok inbox.

## Use

**Send to TikTok inbox** on a short's TikTok card. It sends the exported MP4 as it is. When TikTok says `SEND_TO_USER_INBOX`, the studio says that TikTok reports it in your inbox; only the TikTok app proves it. The note then gets `tiktok_status: inbox` and `tiktok_at`; after posting, press **Mark posted**.

`check_s` (default 120) is how long the studio waits for that answer. An error shows TikTok's own code and log ID.
