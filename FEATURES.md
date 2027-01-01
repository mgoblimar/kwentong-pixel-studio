# Features

Where to look when something is reported broken: each web tab and MCP tool, how to reach it, what to click, and the main files.
Files are in `kpstudio/`; page templates in `kpstudio/web/templates/`, scripts in `kpstudio/web/static/`. All routes are in `web/app.py`.

Start the page with `kpstudio web --open` inside the content repo (http://127.0.0.1:8765).
`scripts/look.py` saves pictures of the pages marked * in `look/web/`.

Every button runs the same function as the CLI. The status bar along the bottom shows the running action on the left (one runs at a
time) and the last result's title on the right; click the title for the full text, Undo and Close (or Esc). The label beside the name says which studio this is: Laptop, or VM (when `KP_WEB_HOST` is set). Filters and the open image are in the address, so a page can be linked.

**Look:** `static/site.css` for the shapes, `static/themes.css` for the colours: one block of tokens per theme. A new theme is one more block;
`tests/test_themes.py` checks its tokens and contrast. `scripts/look.py --theme <key>` takes the pictures in that theme.
A page with nothing to show has the theme's mascot and a line on what to do next: `.empty` in `site.css`, the picture from `base.html`.
Icons are `static/ui/icons.png`; its grid and order are at the top of `scripts/icons.py`. Fonts and their licences are in `static/fonts/`.

**On the tablet's home screen:** in Chrome, ⋮ menu > Add to Home screen. It opens without the address bar. The icon is `[web] icon` in
`kpstudio.toml`, a square picture, else the `[watermark]` logo.

## Web tabs

### Shorts * `/`
- **Does:** every short from the vault, as a board, a list or the archive, with filters that are kept in the address.
- **Reach:** the first tab, or the name at the top left.
- **Board:** columns Idea, Scripted, Animated and Posting. Posting: posted or scheduled on a platform it goes to, but not posted on all of them.
  A click on a card opens the short; its GIF plays under the pointer. Below 1100 px one column shows at a time: swipe, or use the buttons above it.
- **On a card:** its formats; YT, FB and TT (an extra platform by its first two letters) in the colour of their posting state (white open, yellow
  uploaded, blue scheduled, green posted, grey skipped); and the planned date, red when that day is over and a platform is neither posted, scheduled nor skipped.
- **Badges:** along the bottom of a card, why the short waits on you. A click opens the place where that step is done:
  - Watch: a video nobody approved (Steps). Approve script: an idea whose hook was checked (Steps). Hook: warn, or Hook: fail (Steps)
  - Pick art: an art run with no image kept and some not looked at, while there is no video (the Art tab, for that short)
  - Dance: a dance, or a dance video, nobody approved (Dance). Post: the planned day is today or earlier and a platform is open, not just scheduled (Upload and posting)
  - Checklist 2: open items under `## Checklist` in the note (Note). Not for an idea whose hook is not checked
  - A posted short can only have Post. The number on the Shorts tab in the header is how many shorts have a badge.
- **Old links:** `/review`, the To check tab that was, leads to Waiting on me, and its `#sections` to the matching badge.
- **List** * `/?view=list`: the same shorts as a table. Title, Series and Planned sort it; a platform mark opens the short's Upload and posting tab.
- **Archive** * `/?view=archive`: shorts posted everywhere they go, newest first, by month. A short whose note has no posting date (`yes`) goes by its planned
  date. A new platform in `[posting.extra]` brings them back to Posting, unless its `from` leaves them out.
- **Quick chips:** This week, Overdue, Waiting on me, Missing on Facebook, TikTok or an extra platform, Script only, Dance, No format yet. The number is what a click would show;
  a chip that would show nothing is left out. This week and Overdue take each other's place; the others narrow. A chip that is on is filled, and a click takes it off.
- **Filters** * (`/#filters` opens it): boxes in one group widen, groups narrow. What is on shows once, beside the button: a click removes one, Clear all removes them all.
  Missing: not posted and not skipped, so a scheduled one is missing until its time. Overdue: the planned day is over and the short is not posted everywhere.
  Waiting on me * (`/?mine=yes`): the short has a badge; chips for each kind of badge then show too (`/?reason=hook`, or watch, script, art, dance, post, checklist). Ready to post: approved, with post text, not posted everywhere.
- **Views:** six built-in ones, and your own: Save view keeps the filters under a name in this browser, Copy link copies the address.
- **Keys:** `/` search and `F` filters, not while typing. `Esc` closes the status bar's full text, then Views or Filters.
- **Settings:** `[board] formats`, the values a note's `format` may have (default comedy, legend, inspirational, motivational, lesson).
- **Files:** `index.html`, `board.js`, `views.js` (saved views), `board.py` (rows, filters, views), `review.py` (the reasons behind the badges), `posting.py` (the marks and the date), `workflow.py` (the next step)

### One short * `/short/<series>/<NN-slug>`
- **Does:** the video, the steps from Idea to Posted, the note, and every action for that short.
- **Reach:** a card or a badge on Shorts, or Open short on Write.
- **Click:** the pink button in the Next box, above the tabs, does the next step: Check hook, Set to scripted, Create the scene, Open N drafts or New art, Render frames,
  Make video, Approve this render, Write post, then Mark posted on the first platform that is still open and not scheduled.
  Copy post text and Copy caption are beside that last one.
- **Copy:** Copy post text takes the whole `post.md`. Copy caption takes only its title, description and hashtags, one empty line apart, without labels; a part that is
  missing or still TODO is left out, and so is the dance credit. Both are also under Details > Post text, and copy the saved file, not unsaved text on Upload and posting.
- **Format:** the buttons above the tabs turn a format on or off in the note's `format` list and commit the note. Same as `kpstudio set <short> format=comedy,lesson`.
- **Tabs** (each has a link, such as `#upload`):
  - Steps `#steps`: a row of cels, green when done, pink for now, an outline for to do. Posted lists the open platforms and is done when none is.
    Below it, when they wait on you: the preview to watch, the script with Approve script, and the hook's warnings. A short without a dance has Add a dance video here
  - Dance * `#dance`, only with a dance or a dance video: Read the video, Person N, Make the dance, the beat 1 buttons, Save and update the preview, Approve dance.
    Approved dances > Change it reopens one. Add a dance video adds another. Files of the older dance tool do not count
  - Upload and posting `#upload`: Save date (planned date and time), and the Upload panel described under Uploads
  - Note `#note`: open checklist items, hook, scenes and catch, with Edit note and Open note in Obsidian
  - Details `#details`: All actions (Check hook, Validate, Frames, Rewrite post, Save golden or New scene, Make with its boxes commit and skip hook, and Set status), and folded
    below them Post text (with both copy buttons), Contact sheet and Scene details
- **Files:** `short.html`, `dance.html`, `tabs.js`, `workflow.py`, `review.py`, `dance_check.py`, `dance.py`, `posting.py` (posted or not, per platform), `make.py` (render, encode, approve), `hook.py`, `post.py`

### Write * `/write`
- **Does:** new idea notes, and under Drafts the ideas and scripts to edit; Animated and posted holds the rest, folded.
- **Click:** fill in New idea and press Save idea (an empty number takes the next free one), or a draft's title to edit it.
- **Files:** `write.html`, `write.js`, `drafts.py`

### Edit a note * `/write/<series>/<NN-slug>`
- **Reach:** a title on Write, or Edit note on a short.
- **Click:** Save note. It is refused if the note changed after the page was opened; Restore unsaved text brings back what was typed.
- **Shows:** what the studio reads from the note, and the frontmatter (read-only).
- **Files:** `edit.html`, `write.js`, `drafts.py`

### Schedule * `/schedule` (only with `[sheet] id` in `kpstudio.toml`)

- **Does:** shows the Google Sheet n8n posts from, by status and date, and how a row differs from its note. While a row is `exported` and nothing is posted:
  Save (per app a tick, a date and a time, in the Sheet and the note), Send caption (from `post.md`), Approve (n8n then posts). A `skipped` row has Put back in queue. No MCP tool or CLI command does these. Setup: `docs/n8n.md`.
- **Sections and filters:** each status has its own colour, icon and one line of meaning: waiting, awaiting approval, approved, manual sent, uploaded, skipped, posted, then any other. Filter by section, app or title, with counts; the filter is in the address, and unsaved edits stay.
- **Files:** `schedule.html`, `schedule.js` (filters), `schedule.py` (rows, rules, buttons), `sheet.py` (Google Sheets), `notify.py` (what an export sends to n8n)
- **What n8n did:** Check n8n's results copies the Sheet's IDs into the notes (`results.py`); the VM does it every hour too. Uploaded, scheduled, private or draft, never posted: that stays the owner's Mark posted, Check Facebook or a passed schedule. Copied once per upload (`n8n_copied` in the note), so what you undo stays undone.
- **Backup:** while the page runs, one CSV of the Sheet a day in `exports/sheet-backup/`, the newest 14

### Series * `/series`, and `/series/<name>` for one *
- **Does:** parts, posted count and warnings; for one series also its trailer and a row per part, with YT, FB and TT: open, uploaded, scheduled, posted or skipped. View only.
- **Click:** a series title, then a part to open its short. Fields are changed with `kpstudio set`.
- **Files:** `series.html`, `series.py`, `posting.py`

### Art * `/art`
- **Does:** makes pixel art on Modal and keeps the drafts. Opens on Drafts, or on Make while there are none.
- **Make** * `/art?view=make`: five steps. Kind (sets Scene, the size and the tips), Describe it (three boxes, or Edit prompt for one box sent as is; the prompt
  that will be sent shows below), Look and Size, Match your sprites (up to 4 pictures from `assets/`, without `reference/`), Count and seed with an estimate.
  Dry run is free; Generate asks first and costs Modal credits. An example fills the form in one tap, own ones first.
- **Drafts** * `/art?view=drafts`: filters, and Group by short or by kind (`&group=short`). Keep, Fix later or Reject under an image; the image for the large view: Cleaned or
  Raw, zoom, Reuse settings, Copy to art/, Copy to assets (kind, category and name; commits the image and `assets/catalog.toml`), and on a kept draft Save as example
  (commits `art/examples.toml`).
- **Batches** * `/art?view=batches`: the batch files of unposted shorts that have not been run. Dry run (free), Run on Modal (asks first, costs credits).
  Run another batch file takes any path, such as one that has been run. New batch (`&new=1`) is the Make form with Add to batch; Save batch writes `shorts/<series>/art-<from>-<to>.toml`, never over a file, and does not commit it.
- **Keys in the large view:** ← → move, K keep, F fix later, R reject, T raw or cleaned, + − zoom, 0 fit, Esc close.
- **Settings:** `[art] cost_per_hour` for the estimate (0.74, an L4).
- **Files:** `art.html` (views, large view), `art_make.html`, `make.js` (the form), `art.js` (marks, large view), `artmake.py` (form, tips, examples, new batch), `static/art-examples.toml`,
  `gallery.py` (drafts, Copy to assets), `review.py` (batches not run yet), `art.py`, `art_modal.py` (runs on Modal)

### Assets * `/assets`
- **Does:** what is in the content repo's `assets/`, which shorts use it, and what does not fit the name format (`docs/assets.md`).
- **Filters** * (`/assets#filters` opens them): Type, Category, Character, Used by short, Used by series, No use found, Animated or still, Size (a sprite is 64 px wide
  or less), Source, Tag, Added, and Doesn't fit the format. Boxes in one group widen, groups narrow; all of it is in the address, as on Shorts, with the same chips and keys.
  Reference material shows only with Type or Source Reference. "No use found" does not prove a file is unused.
- **An animation** * is one tile with its number of frames. It plays under the pointer and in the large view, not with reduced motion on.
- **Click:** an image to see it large; below it, Tags, Source and Credit with Save tags. A sound or a palette has Edit tags. It writes and commits only `assets/catalog.toml`.
- **Renaming:** `kpstudio assets-tidy` lists what breaks the format and writes nothing; `--write` does the moves. CLI only.
- **Settings:** `[assets] prop_categories`.
- **Files:** `assets.html`, `assets.js`, `board.js` (drawer and keys), `assets.py` (files, use, catalog), `assetview.py` (tiles, filters), `assetformat.py` (the format), `tidy.py` (renaming),
  `sprites.py` (old names, from `assets/moved.toml`)

### Uploads: Connections * `/connections`, and the Upload panel on a short's Upload and posting tab
- **Does:** signs in to YouTube and Facebook, uploads a short's exported MP4 as a private or scheduled video and as a draft or
  scheduled Reel, and shares it to TikTok from the tablet. The panel shows once a short has a video. Setup: `docs/youtube.md`,
  `docs/facebook.md`.
- **Click:** Connections > Connect, Reconnect or Disconnect. After the Facebook sign-in, choose the Page.
- **With n8n:** an app n8n is going to post to (the row is approved), or has uploaded to, cannot be uploaded to here. The page uses a copy of the Sheet up to a minute old; the upload itself reads it again. TikTok stays open, as n8n only sends the owner the video.
- **Post text:** Title, Caption and Hashtags save to `post.md` (Save text, or by uploading). Make keeps that file; Rewrite post asks
  before replacing your own text, and the CLI and MCP refuse to.
- **YouTube card:** choose Silent or Studio sound, Not made for kids, and the AI label. The answers go in
  the note. Upload to selected sends the ticked cards in the background; the box before it says when the video goes public.
  Once uploaded: Send thumbnail again, I deleted it on YouTube (clears the note's upload fields), and Upload again for a second copy.
- **Facebook card:** Facebook Reels. The title is the first line of the text. A song cannot be added to an uploaded draft, so
  a dance or a silent export starts with Facebook unticked and Keep as draft ticked. Its own sound and AI label. Scheduled when the planned date is 30 minutes to 29 days ahead, else a
  Draft to publish in Meta Business Suite. Refuses a video that is not 3 to 90 seconds and 9:16, and more than 30 Reels in 24 hours
  (counted per computer). Silent sends a copy with a silent track.
- **Studio sound:** both cards send `<slug>_studio.mp4`, a copy next to the export with the same picture and its music and effects at
  -14 LUFS (`[audio] loudness_lufs`), 48 kHz stereo. Made at the first upload that needs it, and again when the export or its sound
  changes. An export without sound gets the mix of `scene.json` (music presets, sound effects). The export itself never changes, and
  TikTok gets that one. Not for a short that needs a song: a dance, or a `post.md` that says the export is silent.
- **Posted, per platform:** each card has Mark posted (date, optional time and link), Undo, and Not posting here / Post here after all.
  Same as `kpstudio posted`. An upload with a schedule counts as posted once its time has passed (`<platform>_publish_at` in the note).
  The note's `status` becomes posted when no platform is open, and goes back to animated when an undo opens one; a schedule that passes
  changes `status` only at the next mark or check. `[posting] platforms` in `kpstudio.toml` lists the platforms (default: all three).
- **Extra platforms:** a line under `[posting.extra]` in `kpstudio.toml`, such as `instagram = { name = "Instagram", from = "2027-01-01" }`, adds a card with
  Mark posted, Undo and Not posting here, in the CLI and MCP too (`kpstudio posted <short> instagram`). Never an upload. With `from`, only shorts planned
  on that day or later go there. The note gets `posted_<key>` and `<key>_url`. A wrong line is left out, and Settings says why.
- **Check Facebook:** on the Facebook card, reads the Reel's date, link and state from Facebook into the note. Nothing changes there.
- **Notes from before this:** `kpstudio migrate-posting` shows what it would fill in; `--write` does it, in one commit.
- **Status without the page:** the `upload_status` MCP tool and `kpstudio upload-status` read the note's upload and posting fields. Neither can upload.
- **Status:** Not sent, Uploading, Processing, Sent, Draft, Scheduled, Posted, Not posting here, or Failed with the reason. The app cannot see whether YouTube is
  done; for Facebook it waits up to 2 minutes for the answer, and clears the note when Facebook could not use the video.
- **TikTok card:** Share to TikTok copies the caption (as Copy TikTok caption does: caption, dance credit and hashtags, no title) and opens Android's share sheet with the MP4. It needs the https address;
  a browser that cannot share files gets Download. "Shared" is kept in the note (`tiktok_status`), like "In your inbox"; neither means posted.
- **TikTok inbox (a try, off by default):** with `[tiktok] enabled = true`, Send to TikTok inbox on the TikTok card sends the MP4 to
  the owner's own TikTok inbox, to finish and post there. It uses a TikTok sandbox, without app review. Result: it worked on 26 December
  2026, from the laptop to the owner's own account. The draft opens only in the TikTok app, where a song can be added. TikTok takes no caption, and at most 5 unposted videos in 24 hours. Setup: `docs/tiktok.md`.
- **Privacy and terms pages:** `docs/privacy.html` and `docs/terms.html`, for the links that the Meta and TikTok apps ask for. GitHub Pages serves `docs/`.
- **Sign-in end:** a Google app in Testing ends it 7 days after Connect. Connections shows the day; the short's page warns in the last day.
- **Token store:** `tokens.json` (encrypted) and `secrets.env` (client ID and secret) in the `[secrets]` folder, outside both repos.
  `kpstudio connections` makes the folder and says what is missing.
- **Files:** `connections.html`, `upload.html`, `upload.js`, `posting.py` (states, marking), `upload/migrate.py`, `upload/panel.py` (cards, answers, status), `upload/sound.py` (studio-sound copy), `post.py` (saving the text),
  `upload/youtube.py`, `upload/facebook.py` and `upload/tiktok.py` (sign-in, upload), `upload/secrets.py` (token store),
  `deploy/azure/kp-setup.sh` (the key on the VM)

### Settings * `/settings`
- **Does:** picks the colour theme: Mochi Cat, Shark and Ocean, Bakery and Fruit, Dreamy Pastels, or the dark Tikbalang.
- **Reach:** the gear at the right of the header.
- **Click:** Use on this device keeps a theme in this browser only. Follow the default goes back to `kpstudio.toml`.
- **Default:** `[web] theme` (`"mochi"`), and `[web] dark_theme` (`"tikbalang"`) on a device that prefers dark. The browser's own bar and
  the home screen app always take the frame colour of `theme`. A wrong name counts as not set, and this page says so.
- **Saved views of Shorts:** the views saved in this browser, to open or delete.
- **Mascots:** `[web] mascots` maps a theme to an image in `assets/`, for example `mascots = { mochi = "assets/<path>.png" }`. It shows in the
  header and on the theme's card; a theme without one shows none.
- **Files:** `settings.html`, `settings.js`, `views.js`, `web/themes.py`, `static/themes.css`, and the script in `base.html` that picks the theme

## MCP tools

Reached through `kpstudio mcp`, registered in the content repo's `.mcp.json`. All are in `mcp_server.py`. `short` is `NN-slug` or `series/NN-slug`.
"Commits" means a git commit of just those files in the content repo.

| Tool | Does | CLI | On the page |
| --- | --- | --- | --- |
| `list_shorts` | shorts by status or series | `shorts` | Shorts |
| `get_short` | one short: note, shots, exports | `show` | One short |
| `upload_status` | what the note says about the uploads, and whether it is posted, per platform; read-only | `upload-status` | the Upload panel's cards |
| `new_short` | writes `scene.json` from the note's timed scenes | `new` | Create the scene |
| `check_hook` | Haiku judges the hook line | `hook` | Check hook |
| `list_sprites` | sprite and animation names | `sprites` | Assets |
| `list_sounds` | music, moods and sound effects | `sounds` | Assets (files only) |
| `validate_scene` | checks `scene.json`, renders nothing | `validate` | Validate |
| `render_frames` | frames and the contact sheet | `frames` | Render frames |
| `make_short` | the whole video; commits unless `commit=false`; tells n8n if that is set up (`notify.py`, `docs/n8n.md`) | `make` | Make video |
| `write_post` | rewrites `post.md` with Haiku | `post` | Write post |
| `set_status` | sets the note's status; commits | `status` | Set status |
| `set_posted` | marks a short as posted on one platform, undoes that, or skips the platform; commits | `posted` | Mark posted, Undo, Not posting here |
| `set_fields` | sets episode fields in the note; commits | `set` | Save date (planned date and time) |
| `list_series`, `get_series` | parts and warnings | `series [name]` | Series |
| `add_teaser` | adds or redoes the last shot, the next creature as a silhouette | `teaser` | none |
| `write_trailer` | writes the series trailer's note and scene, once | `trailer` | none |
| `save_golden` | stores the approved output and which video it was | `golden` | Approve this render |
| `gen_art`, `gen_art_batch` | drafts on a Modal GPU; costs credits (`dry_run` is free) | `art`, `art-batch` | Art: Make, Batches |
| `copy_art` | puts a cleaned draft in the short's `art/` | `art-copy` | Copy to art/ |
| `extract_dance` | a dance from the video in the short's `ref/` | `dance` | One short > Dance |

Only in the CLI: `sheet-backup` (the web page does it daily), `pixelize` (redo the cleanup of a raw image, free), `assets-tidy`, `migrate-posting`, `connections`, `web`, `mcp`. Only on the page: Upload, Check Facebook, Connect and Disconnect,
Save idea and Save note, the marks on drafts, New batch, Copy to assets, Save as example and Save tags.

## Art endpoint (Modal app `kp-art-api`)

- **Does:** lets an agent on another computer (Hermes) request pixel art over HTTPS: `GET /refs`, `POST /generate`. Nothing is saved in the content project. Request and answer: README, "Art endpoint".
- **Costs:** each `/generate` spends Modal credits without asking the owner. One request at a time, at most 4 images. `/refs` uses no GPU.
- **Style:** always `klein-plain` with 1 to 4 references, whatever `[art] model` says.
- **Files:** `art_api.py` (checks, prompt, previews), `art_api_modal.py` (the deployed app; its GPU half is `art_modal.py`), `scripts/art_refs.py` (puts references and the palette in the Volume `kp-art-refs`)

## Inbox (`scripts/pull_inbox.py`)

- **Does:** pulls the repo in `[inbox] repo` (Hermes's idea notes) next to the content project and lists the notes not in the vault yet. `add` makes the vault note with status idea and the next number (or `--number`), the cleaned sprites and `scene.json`.
- **Numbers:** `[vault] reserved = { tikbalang = "41-51" }` keeps numbers for shorts that have no note yet; the next number skips them, here and on the Write tab. Typing one still works.
- **Commits nothing**, and never writes to the inbox. The note's Source line is how a note counts as already added.
- **Files:** `scripts/pull_inbox.py`; it uses `drafts.py` (new note), `art.py` (cleanup) and `shorts.py` (`scene.json`). The steps Claude follows are the skill `hermes-inbox` in the content repo.
