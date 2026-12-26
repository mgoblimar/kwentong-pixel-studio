#!/bin/bash
# kp-backup: copy everything GitHub does not hold (exports, Modal art, renders, other untracked
# files) from both repos on the VM to the Google Drive folder "Kwentong Pixel backup".
# Copy only: nothing is ever deleted or moved on the Drive side. Secrets (.env, tokens, the uploads secrets folder) and
# things that can be rebuilt (.venv, caches, raw frame folders) stay out, and so do dance
# references in ref/ (other people's videos and pictures made from them). Other files in ref/ are copied.
# Runs from a timer, at shutdown, and by hand: kp-backup [--dry-run]
set -uo pipefail

REMOTE=${KP_BACKUP_REMOTE:-kpdrive}
FOLDER=${KP_BACKUP_FOLDER:-Kwentong Pixel backup}
STUDIO=$HOME/kwentong-pixel-studio
CONTENT=$HOME/kwentong-pixel
LOG=$HOME/.local/state/kp-backup.log
SKIP='(^|/)(\.git|\.venv|__pycache__|\.pytest_cache|node_modules|\.claude|frames|\.venv-pose)/|^shorts/[^/]+/[^/]+/ref/([^/]+\.(mp4|mov|webm|mkv|gif)|(people|sheet|where)[^/]*\.png|(people|preview|track)[^/]*\.json)$|\.egg-info/|(^|/)\.env(\..*)?$|(^|/)\.modal\.toml$|(^|/)secrets/|(^|/)(secrets\.env|tokens\.json|token\.key)|\.pyc$'
mkdir -p "$(dirname "$LOG")"
exec >>"$LOG" 2>&1
echo "== $(date '+%Y-%m-%d %H:%M') kp-backup $*"
command -v rclone >/dev/null || { echo "rclone is not installed; run kp-setup"; exit 1; }
rclone listremotes | grep -qx "$REMOTE:" || { echo "no rclone remote $REMOTE; run kp-setup (Drive step)"; exit 1; }
exec 9>"$HOME/.local/state/kp-backup.lock"
flock -n 9 || { echo "another backup is running"; exit 0; }
DRY=(); [ "${1:-}" = "--dry-run" ] && DRY=(--dry-run)

copy_untracked() {   # repo folder, name on Drive
  local repo=$1 name=$2 list
  [ -d "$repo/.git" ] || return 0
  list=$(mktemp)
  { git -C "$repo" ls-files --others --exclude-standard
    git -C "$repo" ls-files --others --ignored --exclude-standard; } | grep -Ev "$SKIP" | sort -u > "$list"
  echo "$name: $(wc -l < "$list") files not in git"
  [ -s "$list" ] && rclone copy "${DRY[@]}" --files-from-raw "$list" --update --transfers 4 --stats-one-line \
    "$repo" "$REMOTE:$FOLDER/$name"
  rm -f "$list"
}

copy_untracked "$CONTENT" kwentong-pixel
copy_untracked "$STUDIO" kwentong-pixel-studio

# exports or art kept outside the content repo (a path in kpstudio.toml) are copied as they are
if [ -x "$STUDIO/.venv/bin/python" ] && [ -f "$CONTENT/kpstudio.toml" ]; then
  "$STUDIO/.venv/bin/python" - "$CONTENT" <<'EOF' | while IFS= read -r dir; do
import sys
from pathlib import Path
from kpstudio import art
from kpstudio.config import load_project
p = load_project(Path(sys.argv[1]))
root = p.root.resolve()
for d in (p.path("exports"), p.root / art.settings(p)["out"]):
    d = Path(d).resolve()
    if d.is_dir() and not d.is_relative_to(root):
        print(d)
EOF
    echo "outside the repo: $dir"
    rclone copy "${DRY[@]}" --update --transfers 4 --stats-one-line --exclude ".env*" \
      --exclude "secrets/**" --exclude "secrets.env*" --exclude "tokens.json*" --exclude "token.key*" "$dir" "$REMOTE:$FOLDER/outside/$(basename "$dir")"
  done
fi
echo "done"
