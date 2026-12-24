#!/bin/bash
# First boot of the Kwentong Pixel Studio VM. cloud-init runs this once as root; running it
# again is safe. It installs everything that needs no sign-in, then starts the Tailscale
# sign-in and writes its link to the serial log (Azure portal: Boot diagnostics > Serial log)
# and to /var/log/kp-tailscale-login.txt. The steps that need you are in kp-setup.
set -uo pipefail
exec > >(tee -a /var/log/kp-firstboot.log) 2>&1
say() { echo "KP: $*" | tee /dev/console; }

[ -f /etc/kpstudio-vm.env ] && . /etc/kpstudio-vm.env
BRANCH=${KP_STUDIO_BRANCH:-main}
REPO=${KP_STUDIO_REPO:-https://github.com/mgoblimar/kwentong-pixel-studio}
KP_USER=$(getent passwd 1000 | cut -d: -f1)
KP_HOME=$(getent passwd 1000 | cut -d: -f6)
as_user() { sudo -u "$KP_USER" -H bash -lc "$1"; }

say "first boot started for $KP_USER"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q git python3-venv python3-pip ffmpeg jq tmux gh curl rclone systemd-zram-generator

# Compressed swap: 4 GB of RAM is tight for Claude Code plus a render.
cat > /etc/systemd/zram-generator.conf <<'EOF'
[zram0]
zram-size = ram / 2
compression-algorithm = zstd
EOF
systemctl daemon-reload
systemctl start dev-zram0.swap || say "zram not started (not fatal)"

if ! command -v tailscale >/dev/null; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
loginctl enable-linger "$KP_USER"      # the studio and Claude keep running with nobody signed in

if [ ! -d "$KP_HOME/kwentong-pixel-studio/.git" ]; then
  as_user "git clone --branch '$BRANCH' '$REPO' ~/kwentong-pixel-studio"
fi
as_user "cd ~/kwentong-pixel-studio && python3 -m venv .venv && .venv/bin/python -m pip install -q -e '.[dev]'"
if as_user "cd ~/kwentong-pixel-studio && .venv/bin/python -m pytest -q" > /var/log/kp-tests.log 2>&1; then
  say "studio tests pass ($(tail -1 /var/log/kp-tests.log))"
else
  say "studio tests FAILED, see /var/log/kp-tests.log"
fi
if [ ! -x "$KP_HOME/.local/bin/claude" ]; then
  as_user "curl -fsSL https://claude.ai/install.sh | bash" || say "Claude Code install failed; kp-setup tries again"
fi

# Tailscale sign-in. The link stays valid while this service waits; restart it for a new one.
cat > /etc/systemd/system/kp-tailscale-login.service <<'EOF'
[Unit]
Description=Tailscale sign-in for the Kwentong Pixel Studio VM
After=tailscaled.service
Requires=tailscaled.service

[Service]
Type=simple
ExecStart=/bin/sh -c 'tailscale up --ssh --hostname=kp-cloud 2>&1 | sed -u "s|^|KP tailscale: |" | tee /var/log/kp-tailscale-login.txt > /dev/console'
EOF
systemctl daemon-reload
if tailscale status >/dev/null 2>&1; then
  say "Tailscale is already signed in"
else
  systemctl restart kp-tailscale-login.service
  sleep 8
  say "sign in to Tailscale with the link below, then SSH to $KP_USER@kp-cloud and run kp-setup"
  cat /var/log/kp-tailscale-login.txt > /dev/console
fi
say "first boot done"
