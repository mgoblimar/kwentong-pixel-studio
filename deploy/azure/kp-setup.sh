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

step "1/6 Tailscale"
tailscale status >/dev/null 2>&1 || die "Tailscale is not signed in; open the link in /var/log/kp-tailscale-login.txt"
HOST=$(tailscale status --json | jq -r '.Self.DNSName | rtrimstr(".")')
LOGIN=$(tailscale status --json | jq -r '.User[(.Self.UserID|tostring)].LoginName')
echo "This VM is $HOST, owned by $LOGIN."
echo "Only $LOGIN will be able to open the studio page."
ask "Is $LOGIN your Tailscale login?" || die "sign the VM in with your own Tailscale account first"

step "2/6 GitHub sign-in (for the private content repo)"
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

step "3/6 Content repo"
if [ ! -d "$CONTENT/.git" ]; then
  gh repo clone "$CONTENT_REPO" "$CONTENT" || die "could not clone $CONTENT_REPO"
fi
[ -f "$CONTENT/kpstudio.toml" ] || die "$CONTENT has no kpstudio.toml"
echo "content repo: $(git -C "$CONTENT" log --oneline -1)"

step "4/6 Studio web page"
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

step "5/6 Claude Code"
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

step "6/6 Modal (art), optional"
if [ ! -f "$HOME/.modal.toml" ] && ask "Set up Modal for New art now? You sign in to Modal yourself"; then
  "$STUDIO/.venv/bin/python" -m pip install -q -e "${STUDIO}[art]" && "$STUDIO/.venv/bin/modal" token new
fi

step "Done"
echo "Studio: https://$HOST"
echo "Logs:   journalctl --user -u kpstudio-web -u claude-remote"
echo "Later:  kp-setup update tablet-ui   (once that branch is on GitHub)"
