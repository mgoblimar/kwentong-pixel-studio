# The studio on an Azure VM, set up from a tablet

This puts Kwentong Pixel Studio and Claude Code on a small Azure virtual machine (VM), reached only through your Tailscale network, so the laptop can stay closed. Everything below works from an Android tablet's browser plus an SSH app. Plan and costs: the "Kwentong Pixel Studio anywhere" doc.

What runs where:

- The VM (B2s: 2 CPUs, 4 GB RAM, Ubuntu 24.04) holds both repos, the studio web page on `127.0.0.1:8000`, and `claude remote-control` inside the content repo.
- `tailscale serve` gives the page a private HTTPS address, `https://kp-cloud.<your-tailnet>.ts.net`. It is never `tailscale funnel`, which would make it public.
- The page refuses every request that is not from your Tailscale login (`ALLOWED_LOGIN`). The VM has no open public ports, not even SSH.

## Before you start

- An Azure for Students subscription, signed up with your UP Mail. That sign-up is yours to do; it asks for no card.
- HTTPS certificates on in the Tailscale admin page (DNS > HTTPS Certificates). The Phase 1 test already needed them.
- An SSH app on the tablet: Termius (Play Store) or Termux (F-Droid, then `pkg install openssh`). No key is needed; Tailscale SSH checks who you are.
- The Tailscale app on the tablet, signed in, with the VPN on.

## 1. Create the VM (portal.azure.com, about 10 minutes)

Open portal.azure.com in the tablet's browser (the desktop site is easier) and choose **Create a resource > Virtual machine**. Change only these:

| Tab | Setting | Value |
| --- | --- | --- |
| Basics | Subscription | Azure for Students |
| Basics | Resource group | Create new: `kp-cloud` |
| Basics | Virtual machine name | `kp-cloud` |
| Basics | Region | (Asia Pacific) Southeast Asia |
| Basics | Image | Ubuntu Server 24.04 LTS - x64 Gen2 |
| Basics | Size | Standard_B2s |
| Basics | Authentication type | SSH public key, username `azureuser`, generate a new key pair (keep the downloaded key as a spare way in) |
| Basics | Public inbound ports | **None** |
| Disks | OS disk size | 64 GiB, Standard SSD |
| Management | Auto-shutdown | On, 1:00 AM, (UTC+08:00) Kuala Lumpur, Singapore |
| Monitoring | Boot diagnostics | Enable with managed storage account |
| Advanced | Custom data | paste all of `deploy/azure/cloud-init.yaml` |

Keep the public IP that Networking adds: the VM needs it to reach the internet, and with no inbound ports nothing can come in. Then **Review + create > Create**.

`cloud-init.yaml` clones the studio's `main` branch. To start on another branch, change `KP_STUDIO_BRANCH=main` near the top before pasting.

## 2. Join the VM to your tailnet

First boot installs Python, ffmpeg, Tailscale, Claude Code and the studio, and runs the tests. It takes about 5 to 10 minutes.

1. In the portal, open the VM, then **Help > Boot diagnostics > Serial log**. Near the end is a line `KP tailscale: ... https://login.tailscale.com/a/...`. If the log still scrolls, wait and reload.
2. Open that link on the tablet and sign in with the same Tailscale account as the tablet.
3. The Tailscale app now lists `kp-cloud`.

If the link is gone or expired: **Operations > Run command > RunShellScript**, run
`systemctl restart kp-tailscale-login; sleep 8; cat /var/log/kp-tailscale-login.txt`, and open the new link.

## 3. Run kp-setup once (SSH app, about 10 minutes)

Connect to host `kp-cloud`, user `azureuser`, no password, with local port 53682 forwarded to `127.0.0.1:53682` (the Google Drive sign-in in step 6 needs it). In Termux that is `ssh -L 53682:127.0.0.1:53682 azureuser@kp-cloud`; in Termius, add a local port forward with those numbers. Tailscale may open a browser page to confirm it is you. Then type:

```sh
kp-setup
```

It walks through seven steps and stops with a plain message if one fails. You can run it again; it skips what is done.

1. Tailscale: shows the VM's address and your login, and asks you to confirm the login. Only that login can open the page.
2. GitHub: shows a one-time code. Open github.com/login/device and type it in. Commits from the VM use your GitHub no-reply address.
3. Content repo: clones `mgoblimar/kwentong-pixel` into `~/kwentong-pixel`.
4. Studio: starts the web page as a service, checks that it refuses requests without your login, and runs `tailscale serve`.
5. Claude Code: you sign in once and trust the folder, then `/exit`. It points the kpstudio tools at the VM's paths and can start `claude remote-control` in tmux at every boot.
6. Google Drive backup: you sign in to Google with your UP Mail in the tablet's browser (the page opens at `127.0.0.1:53682`, through the forwarded port). It sets up the hourly copy and a copy at shutdown, then makes the first one.
7. Modal, optional: installs the art extra and runs `modal token new`, which you finish in the browser.

Open `https://kp-cloud.<your-tailnet>.ts.net` on the tablet and add it to the home screen.

## Every day

1. Azure app (or the portal): open `kp-cloud`, tap **Start**. Wait about 2 minutes.
2. Open the studio from the home screen. Claude remote control shows up in the Claude app.
3. When done, tap **Stop** so it shows "Stopped (deallocated)". Compute billing stops then; the disk and IP still cost a little. Auto-shutdown at 1:00 AM catches a forgotten one.

The credit left is under Education > Overview in the portal.

## Backups to Google Drive and the laptop

`kp-backup` copies everything GitHub does not hold, from both repos, to the Drive folder **Kwentong Pixel backup** in your UP Mail account: exports (MP4, GIF, post.md), Modal art, renders and any other file that is not in git. It runs every hour while the VM is on, once more when the VM stops, and by hand with `kp-backup` (`kp-backup --dry-run` lists without copying).

- Copy only: nothing in that Drive folder is ever deleted or moved, even when a file is deleted on the VM. Drive keeps older versions of a file that changed.
- Left out on purpose: `.env` files, the Modal token, `.venv`, caches and raw `frames/` folders (the renderer makes them again).
- The sign-in uses Google's narrowest Drive permission, so the VM sees only the files it put there, not the rest of your Drive.
- Log: `~/.local/state/kp-backup.log` on the VM.

Code, scene.json and notes are in git, so they reach the laptop with `git pull`, not through Drive.

### On the laptop (once, when you're back)

1. Install Google Drive for desktop (google.com/drive/download) and sign in with your UP Mail.
2. In its settings, keep **Stream files** (it uses little disk). In File Explorer, open the Google Drive drive, right-click **Kwentong Pixel backup**, then **Offline access > Available offline**, so the files are kept on the laptop.
3. That folder is now a local copy that keeps itself up to date. To use a VM render in the laptop's studio, copy it from there into the content repo's `exports/`.
4. Pull main in both repos.

If your laptop's exports folder already sits inside Google Drive, it stays as it is: the VM's copies go to their own folder, so the two never overwrite each other.

## Updating the studio

```sh
kp-setup update            # pull main and restart
kp-setup update tablet-ui  # switch to a branch, run the tests, restart
```

Pull before working on the laptop again, and commit on one machine at a time. The content repo is committed on the VM; push it from there when you want the laptop to see it.

## If something is off

- Page says "This page is not open to this login": the tablet is signed in to Tailscale as someone else. `cat ~/.config/kpstudio/web.env` on the VM shows the allowed login.
- Page does not load: `systemctl --user status kpstudio-web` and `tailscale serve status` on the VM.
- Claude: `tmux attach -t claude` shows the remote-control window (Ctrl+B then D to leave it).
- First-boot log: `/var/log/kp-firstboot.log`; tests: `/var/log/kp-tests.log`.
- Drive sign-in page does not open: the SSH session is not forwarding port 53682. Reconnect with the forward and run `kp-setup` again. If Google says your school blocks the app, UP's Google admin has turned off third-party Drive access; the backup then needs another Google account.
