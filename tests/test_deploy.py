"""Azure VM files: cloud-init matches its scripts, the scripts parse, and nothing opens the page publicly."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

AZURE = Path(__file__).parent.parent / "deploy" / "azure"
BASH = shutil.which("bash") or "bash"    # the full path: Windows would start WSL's bash for the bare name


def load_build():
    import importlib.util
    spec = importlib.util.spec_from_file_location("azure_build", AZURE / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cloud_init_is_built_from_the_scripts():
    text = (AZURE / "cloud-init.yaml").read_text(encoding="utf-8")
    assert text == load_build().build(), "run: python deploy/azure/build.py"
    assert text.startswith("#cloud-config\n") and "KP_STUDIO_BRANCH=main" in text


def test_backup_leaves_the_upload_secrets_out():
    text = (AZURE / "kp-backup.sh").read_text(encoding="utf-8")
    skip = re.compile(re.search(r"^SKIP='(.+)'$", text, re.M).group(1))
    for path in ("secrets/tokens.json", "secrets/anything", "x/secrets/secrets.env", "secrets.env", "tokens.json", "tokens.json.part", "token.key"):
        assert skip.search(path), path
    assert not skip.search("exports/tikbalang/01-sabit/01-sabit.mp4") and not skip.search("art-out/secrets-of-the-kapre/seed1.png")
    outside = text[text.index("outside the repo:"):]
    assert all(f'--exclude "{x}"' in outside for x in ("secrets/**", "secrets.env*", "tokens.json*", "token.key*"))


def test_scripts_keep_the_page_on_the_tailnet():
    for script in ("firstboot.sh", "kp-setup.sh", "kp-backup.sh"):
        text = (AZURE / script).read_text(encoding="utf-8")
        assert not re.search(r"^\s*[^#\n]*tailscale funnel", text, re.M)    # funnel is public; only a comment may name it
    setup = (AZURE / "kp-setup.sh").read_text(encoding="utf-8")
    assert "ALLOWED_LOGIN=" in setup and "KP_WEB_HOST=" in setup and "tailscale serve --bg" in setup
    assert "umask 077" in setup                                              # the env file is readable by its owner only


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_scripts_parse():
    for script in ("firstboot.sh", "kp-setup.sh", "kp-backup.sh"):
        assert subprocess.run([BASH, "-n", str(AZURE / script)]).returncode == 0


FAKE_RCLONE = """#!/bin/bash
log="$HOME/rclone-calls"
case "$1" in
  listremotes) echo "kpdrive:" ;;
  *) echo "ARGS $*" >> "$log"
     for ((i=1; i<=$#; i++)); do
       if [ "${!i}" = "--files-from-raw" ]; then j=$((i+1)); cat "${!j}" >> "$log"; fi
     done ;;
esac
"""


@pytest.mark.skipif(not all(shutil.which(x) for x in ("bash", "git", "flock")), reason="needs bash, git and flock")
def test_backup_copies_only_what_git_lacks_and_never_deletes(tmp_path):
    home, bin_dir = tmp_path / "home", tmp_path / "bin"
    content = home / "kwentong-pixel"
    for d in (content / "exports" / "tikbalang", content / "art-out" / "run1", content / "shorts" / "t" / "01" / "frames",
              content / ".venv" / "lib", content / "shorts" / "t" / "01" / "ref", content / ".venv-pose" / "models", bin_dir):
        d.mkdir(parents=True)
    (content / ".gitignore").write_text("art-out/\n.env\n.venv/\n.venv-pose/\n")
    (content / "kpstudio.toml").write_text("[canvas]\nw = 135\n")
    (content / "note.md").write_text("tracked")
    git = lambda *a: subprocess.run(["git", "-C", str(content), *a], check=True, capture_output=True)
    git("init", "-q")
    git("add", "note.md", ".gitignore", "kpstudio.toml")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")
    for f in ("exports/tikbalang/01.mp4", "art-out/run1/seed1.png", "shorts/t/01/frames/0001.png", ".env", ".venv/lib/x.py",
              "shorts/t/01/ref/reference.mp4", "shorts/t/01/ref/sheet-a.png", "shorts/t/01/ref/goat.jpg", ".venv-pose/models/pose.task"):
        (content / f).write_text("data")
    (bin_dir / "rclone").write_text(FAKE_RCLONE)
    (bin_dir / "rclone").chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin"}
    done = subprocess.run(["bash", str(AZURE / "kp-backup.sh")], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    calls = (home / "rclone-calls").read_text()
    assert "exports/tikbalang/01.mp4" in calls and "art-out/run1/seed1.png" in calls
    assert "note.md" not in calls and ".env" not in calls and "frames/" not in calls and ".venv" not in calls and "reference.mp4" not in calls
    assert "sheet-a.png" not in calls and "shorts/t/01/ref/goat.jpg" in calls
    assert "ARGS copy " in calls and "Kwentong Pixel backup/kwentong-pixel" in calls
    assert not any(word in calls for word in ("ARGS sync", "ARGS move", "--delete", "ARGS purge"))


FAKE_SIGNIN = """#!/bin/bash
case "$1 $2" in
  "config create") echo "$*" >> "$HOME/created"; [ -e "$HOME/refuse" ] || touch "$HOME/token" ;;
  "config dump") if [ -e "$HOME/token" ]; then echo '{"kpdrive":{"token":"t"}}'; else echo '{"kpdrive":{}}'; fi ;;
esac
"""


@pytest.mark.skipif(not all(shutil.which(x) for x in ("bash", "jq")), reason="needs bash and jq")
@pytest.mark.parametrize("secret, refuse, ok, created", [
    ("GOCSPX-abc", False, True, True), ("GOCSPX-abcGOCSPX-abc", False, True, True),
    ("GOCSPX-abc", True, False, True), ("wrong", False, False, False)])
def test_drive_signin_checks_the_secret_and_the_token(tmp_path, secret, refuse, ok, created):
    setup = (AZURE / "kp-setup.sh").read_text(encoding="utf-8")
    functions = setup[setup.index("drive_ready()"):setup.index('[ "$(id -u)"')]
    (tmp_path / "rclone").write_text(FAKE_SIGNIN)
    (tmp_path / "rclone").chmod(0o755)
    if refuse:
        (tmp_path / "refuse").touch()
    env = {"HOME": str(tmp_path), "PATH": f"{tmp_path}:/usr/bin:/bin"}
    done = subprocess.run(["bash", "-c", functions + "\ndrive_signin"], env=env, capture_output=True, text=True,
                          input=f"1-a.apps.googleusercontent.com\n{secret}\n")
    assert (done.returncode == 0) is ok, done.stderr
    assert (tmp_path / "created").exists() is created
    if created:
        assert (tmp_path / "created").read_text().strip().endswith("client_secret=GOCSPX-abc")
    assert "GOCSPX-abc" not in done.stdout + done.stderr
