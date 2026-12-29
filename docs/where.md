# Where things live

The studio runs in two places, and each has its own copy of the notes and videos. The word next to the studio's name in the header says which one you are looking at: **VM** or **Laptop**.

| Thing | Its home | How it gets elsewhere |
| --- | --- | --- |
| Notes, `scene.json`, art, settings | GitHub, `kwentong-pixel` | `git pull` and `git push` on each computer |
| The studio's code | GitHub, `kwentong-pixel-studio` | VM: `kp-setup update`. Laptop: `git pull` |
| Videos made on the VM | the VM's `exports/` | copied to Google Drive every hour and when the VM stops: **My Drive > Kwentong Pixel backup > kwentong-pixel > exports** |
| Videos made on the laptop | the laptop's `exports/` | Drive for desktop: **Computers > My Laptop > exports** |
| When and where a short goes out | the Google Sheet, tab Queue | the Schedule tab shows and edits it, and keeps the note the same |
| Passwords, keys, sign-ins | the secrets folder of each computer | never copied. VM: `/var/lib/kpstudio/secrets`. Laptop: `C:\Users\<you>\.kpstudio\secrets` |

Videos are not in git, so a `git pull` never brings one over. Make a short on one computer only, or there are two different videos with the same name.
