#!/bin/bash
# kp-setup: the steps on the Kwentong Pixel Studio VM that need you. Run it over Tailscale SSH
# as the VM's user (not root). Every step checks what is already done, so it is safe to run
# again. `kp-setup update [branch]` moves the studio to a branch and restarts it.
set -uo pipefail

STUDIO=$HOME/kwentong-pixel-studio
CONTENT=$HOME/kwentong-pixel
PORT=8000
CONTENT_REPO=${KP_CONTENT_REPO:-mgoblimar/kwentong-pixel}
UNITS=$HOME/.config/systemd/user
step() { printf '\n== %s\n' "$*"; }
ask() { local a; read -r -p "$1 [y/N] " a; [[ $a =~ ^[Yy] ]]; }
die() { echo "Stopped: $*" >&2; exit 1; }
# A sign-in that failed leaves an entry without a token, so look for the token, not the name
drive_ready() { rclone config dump 2>/dev/null | jq -e '(.kpdrive.token // "") | length > 0' >/dev/null; }
drive_signin() {
  local id secret half
  read -r -p "Client ID: " id
  read -r -s -p "Client secret (stays hidden while you paste): " secret; echo
  id=$(tr -d '[:space:]' <<<"$id"); secret=$(tr -d '[:space:]' <<<"$secret")
  half=$((${#secret} / 2))   # nothing shows while pasting, so it is easy to paste twice
  if [ "$half" -gt 0 ] && [ "${secret:0:half}" = "${secret:half}" ]; then secret=${secret:0:half}; echo "It was pasted twice; using one copy."; fi
  [[ $id == *.apps.googleusercontent.com ]] || { echo "The client ID should end in .apps.googleusercontent.com"; return 1; }
  [[ $secret == GOCSPX-* ]] || { echo "The client secret should start with GOCSPX-"; return 1; }
  # rclone prints the finished entry with its token, so its normal output is dropped; the link still shows
  rclone config create kpdrive drive scope=drive.file client_id="$id" client_secret="$secret" >/dev/null
  drive_ready
}
[ "$(id -u)" -ne 0 ] || die "run kp-setup as your own user, not with sudo"

export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}   # for systemctl --user over SSH

if [ "${1:-}" = "update" ]; then
  branch=${2:-main}
  git -C "$STUDIO" fetch -q origin || die "could not reach GitHub"
  git -C "$STUDIO" switch -q "$branch" || die "no branch $branch on GitHub, or the studio has local changes"
  git -C "$STUDIO" pull -q --ff-only || die "the studio has local commits; it was not updated"
  "$STUDIO/.venv/bin/python" -m pip install -q -e "${STUDIO}[dev]"
  (cd "$STUDIO" && .venv/bin/python -m pytest -q | tail -1)
  systemctl --user restart kpstudio-web.service && echo "studio restarted on $branch"
  exit 0
fi

step "1/7 Tailscale"
tailscale status >/dev/null 2>&1 || die "Tailscale is not signed in; open the link in /var/log/kp-tailscale-login.txt"
HOST=$(tailscale status --json | jq -r '.Self.DNSName | rtrimstr(".")')
LOGIN=$(tailscale status --json | jq -r '.User[(.Self.UserID|tostring)].LoginName')
echo "This VM is $HOST, owned by $LOGIN."
echo "Only $LOGIN will be able to open the studio page."
ask "Is $LOGIN your Tailscale login?" || die "sign the VM in with your own Tailscale account first"

step "2/7 GitHub sign-in (for the private content repo)"
if ! gh auth status >/dev/null 2>&1; then
  echo "A one-time code shows next. Open github.com/login/device on the tablet and type it in."
  gh auth login --hostname github.com --git-protocol https --web || die "GitHub sign-in did not finish"
fi
gh auth setup-git
if [ -z "$(git config --global user.email)" ]; then
  # GitHub's private no-reply address, so commits made here never carry a personal email
  me=$(gh api user)
  git config --global user.name "$(jq -r '.name // .login' <<<"$me")"
  git config --global user.email "$(jq -r '"\(.id)+\(.login)@users.noreply.github.com"' <<<"$me")"
  echo "git commits from this VM: $(git config --global user.name) <$(git config --global user.email)>"
fi

step "3/7 Content repo"
if [ ! -d "$CONTENT/.git" ]; then
  gh repo clone "$CONTENT_REPO" "$CONTENT" || die "could not clone $CONTENT_REPO"
fi
[ -f "$CONTENT/kpstudio.toml" ] || die "$CONTENT has no kpstudio.toml"
echo "content repo: $(git -C "$CONTENT" log --oneline -1)"

# The upload sign-ins (docs/youtube.md). The key that encrypts them is kept by systemd-creds; a small
# service decrypts it to /run, which is memory, so the plain key is never on the disk.
SECRETS=/var/lib/kpstudio/secrets
CRED=/etc/credstore.encrypted/kpstudio-key
sudo install -d -m 700 -o "$(id -un)" -g "$(id -gn)" /var/lib/kpstudio "$SECRETS"
sudo install -d -m 700 /etc/credstore.encrypted
if ! sudo systemd-creds decrypt --name=kpstudio-key "$CRED" - >/dev/null 2>&1; then
  # a key this VM can no longer open is replaced; YouTube then needs a new sign-in
  head -c 32 /dev/urandom | base64 -w0 | tr '+/' '-_' | sudo systemd-creds encrypt --name=kpstudio-key - "$CRED.new" \
    && sudo mv "$CRED.new" "$CRED" || die "could not make the key for the upload sign-ins"
fi
sudo tee /etc/systemd/system/kp-secrets.service >/dev/null <<UNIT
[Unit]
Description=Key for the studio's upload sign-ins, decrypted to /run/kpstudio

[Service]
Type=oneshot
RemainAfterExit=yes
User=$(id -un)
UMask=0077
RuntimeDirectory=kpstudio
RuntimeDirectoryMode=0700
LoadCredentialEncrypted=kpstudio-key:$CRED
ExecStart=/usr/bin/install -m 400 \${CREDENTIALS_DIRECTORY}/kpstudio-key /run/kpstudio/kpstudio-key

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload && sudo systemctl enable kp-secrets.service && sudo systemctl restart kp-secrets.service \
  || echo "The upload key did not load; YouTube uploads stay off. See: journalctl -u kp-secrets"
"$STUDIO/.venv/bin/kpstudio" --project "$CONTENT" connections

step "4/7 Studio web page"
mkdir -p "$HOME/.config/kpstudio" "$UNITS"
umask 077
printf 'KP_WEB_HOST=%s\nALLOWED_LOGIN=%s\n' "$HOST" "$LOGIN" > "$HOME/.config/kpstudio/web.env"
umask 022
cat > "$UNITS/kpstudio-web.service" <<EOF
[Unit]
Description=Kwentong Pixel Studio web page (127.0.0.1:$PORT, opened to the tailnet by tailscale serve)

[Service]
WorkingDirectory=$CONTENT
EnvironmentFile=$HOME/.config/kpstudio/web.env
ExecStart=$STUDIO/.venv/bin/kpstudio --project $CONTENT web --port $PORT
Restart=on-failure

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now kpstudio-web.service
systemctl --user restart kpstudio-web.service
sleep 3
code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")
[ "$code" = 403 ] && echo "studio is running, and refuses requests without your login (good)" \
  || die "the studio did not answer as expected (HTTP $code); see: journalctl --user -u kpstudio-web"
# tailnet only. Never `tailscale funnel`, which would put the page on the public internet.
sudo tailscale serve --bg "$PORT" >/dev/null
tailscale serve status
echo "Open https://$HOST on the tablet and add it to the home screen."

step "5/7 Claude Code"
CLAUDE=$HOME/.local/bin/claude
[ -x "$CLAUDE" ] || curl -fsSL https://claude.ai/install.sh | bash
if [ ! -s "$HOME/.claude/.credentials.json" ] && ask "Sign in to Claude Code now? It opens in this window; trust the folder, then type /exit"; then
  (cd "$CONTENT" && "$CLAUDE")
fi
# Linux path for the kpstudio tools in this folder; local scope wins over the repo's .mcp.json
(cd "$CONTENT" && "$CLAUDE" mcp remove --scope local kpstudio >/dev/null 2>&1;
 "$CLAUDE" mcp add --scope local kpstudio -- "$STUDIO/.venv/bin/kpstudio" --project "$CONTENT" mcp >/dev/null) \
  && echo "kpstudio tools set for Claude Code in $CONTENT"
cat > "$UNITS/claude-remote.service" <<EOF
[Unit]
Description=Claude Code remote control in $CONTENT, inside tmux (attach: tmux attach -t claude)

[Service]
Type=forking
WorkingDirectory=$CONTENT
ExecStart=/usr/bin/tmux new-session -d -s claude -c $CONTENT $CLAUDE remote-control
ExecStop=/usr/bin/tmux kill-session -t claude

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
if ask "Start Claude remote control now, and on every boot?"; then
  systemctl --user enable --now claude-remote.service && echo "running; tmux attach -t claude shows it (Ctrl+B then D to leave)"
fi

step "6/7 Backup to Google Drive (your UP Mail account)"
command -v rclone >/dev/null || sudo apt-get install -y -q rclone
if ! drive_ready; then
  echo "This uses your own Google app, because rclone's shared one is often full (docs/azure.md, step 3)."
  echo "Google opens a page at http://127.0.0.1:53682 in your browser. That only works if this SSH"
  echo "session forwards port 53682: ssh -L 53682:127.0.0.1:53682 azureuser@kp-cloud"
  echo "Pick your UP Mail account. The studio can then see only the files it puts in Drive."
  if ask "Sign in to Google Drive now? Have the app's client ID and secret ready"; then
    drive_signin || echo "Drive sign-in did not finish; run kp-setup again"
  fi
fi
if drive_ready; then
  cat > "$UNITS/kp-backup.service" <<UNIT
[Unit]
Description=Copy exports, art and other files not in git to Google Drive

[Service]
Type=oneshot
ExecStart=/usr/local/bin/kp-backup
UNIT
  cat > "$UNITS/kp-backup.timer" <<UNIT
[Unit]
Description=kp-backup every hour while the VM is on

[Timer]
OnBootSec=15min
OnUnitActiveSec=1h

[Install]
WantedBy=timers.target
UNIT
  # one more copy when the VM stops (Stop in the Azure app, or auto-shutdown), while the network is still up
  sudo tee /etc/systemd/system/kp-backup-shutdown.service >/dev/null <<UNIT
[Unit]
Description=Copy to Google Drive before the VM stops
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
User=$(id -un)
ExecStart=/bin/true
ExecStop=/usr/local/bin/kp-backup
TimeoutStopSec=600

[Install]
WantedBy=multi-user.target
UNIT
  systemctl --user daemon-reload && systemctl --user enable --now kp-backup.timer
  sudo systemctl daemon-reload && sudo systemctl enable --now kp-backup-shutdown.service
  echo "First copy now (later ones are quick)..."
  /usr/local/bin/kp-backup; tail -4 "$HOME/.local/state/kp-backup.log"
  echo "Drive folder: Kwentong Pixel backup. Copy only: nothing is deleted there."
fi

step "7/7 Modal (art), optional"
if [ ! -f "$HOME/.modal.toml" ] && ask "Set up Modal for New art now? You sign in to Modal yourself"; then
  "$STUDIO/.venv/bin/python" -m pip install -q -e "${STUDIO}[art]" && "$STUDIO/.venv/bin/modal" token new
fi

step "Done"
echo "Studio: https://$HOST"
echo "Logs:   journalctl --user -u kpstudio-web -u claude-remote; backup: ~/.local/state/kp-backup.log"
echo "Later:  kp-setup update tablet-ui   (once that branch is on GitHub)"
