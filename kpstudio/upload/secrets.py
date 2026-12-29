"""The secrets folder: tokens.json (encrypted sign-ins) and secrets.env (the owner's client IDs and secrets).

It sits outside both repos: [secrets] dir in kpstudio.toml, or dir_windows on Windows, because one kpstudio.toml
serves the VM and the laptop. Each entry in tokens.json is encrypted on its own (Fernet). The key comes from:
  VM:      systemd-creds. kp-setup makes kp-secrets.service, which decrypts it to /run/kpstudio (memory, not disk).
  Windows: token.key in the folder, which only the owner's Windows account can open.
Without a key nothing falls back to plain text. Values are never logged, printed or put in an error.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from kpstudio import gitops
from kpstudio.config import Project
from kpstudio.upload import UploadError

WINDOWS = os.name == "nt"
DEFAULTS = {"dir": "/var/lib/kpstudio/secrets", "dir_windows": "~/.kpstudio/secrets"}
TOKENS, ENV, KEY = "tokens.json", "secrets.env", "token.key"
CREDENTIAL = "kpstudio-key"                       # its name in systemd-creds
RUN_KEY = Path("/run/kpstudio") / CREDENTIAL
CLIENT = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET")
TEMPLATE = ("# From Google Cloud: Google Auth Platform > Clients. Steps: docs/youtube.md in the studio.\n"
            "# Paste each value after the = sign. Never share this file.\n" + "".join(f"{k}=\n" for k in CLIENT) +
            "# From the Meta app: App settings > Basic. Steps: docs/facebook.md in the studio.\nFACEBOOK_APP_ID=\nFACEBOOK_APP_SECRET=\n"
            "# Only if n8n is told about exports: docs/n8n.md in the studio.\nN8N_EXPORT_TOKEN=\n")
_lock = threading.Lock()


class SecretsError(UploadError):
    """The folder, the key or a stored sign-in cannot be used."""


def folder(project: Project) -> Path:
    cfg = {**DEFAULTS, **project.settings.get("secrets", {})}
    path = Path(cfg["dir_windows" if WINDOWS else "dir"]).expanduser()
    if not path.is_absolute():
        raise SecretsError("[secrets] in kpstudio.toml needs a full path, outside the project")
    return path


def refuse_tracked(path: Path) -> None:
    """Stop when the folder is in a git repository that would pick the files up."""
    if gitops.run(path, "rev-parse", "--is-inside-work-tree").returncode != 0:
        return
    if any(gitops.run(path, "check-ignore", "-q", str(path / name)).returncode != 0 for name in (TOKENS, ENV, KEY, "google-sheet.json")):
        raise SecretsError(f"{path} is in a git repository that does not ignore it; move it out, or add it to .gitignore")


def lock_down(path: Path) -> None:
    """Only this account may open the folder and what is made in it."""
    if not WINDOWS:
        path.chmod(0o700)
        return
    who = f"{os.environ.get('USERDOMAIN', '.')}\\{os.environ.get('USERNAME') or os.getlogin()}"
    done = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{who}:(OI)(CI)F"], capture_output=True, text=True)
    if done.returncode != 0:
        raise SecretsError(f"could not limit {path} to your Windows account; nothing was saved")


def write_private(path: Path, data: bytes) -> None:
    """Written beside the target and swapped in, so a crash never leaves half a file. 0600 from the first byte."""
    part = path.with_name(path.name + ".part")
    part.unlink(missing_ok=True)
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(data)
    os.replace(part, path)


def prepare(project: Project) -> Path:
    """Make the folder and an empty secrets.env. A secrets.env that is there keeps its text."""
    path = folder(project)
    try:
        path.mkdir(parents=True, exist_ok=True)
        refuse_tracked(path)
        lock_down(path)
        env = path / ENV
        if env.exists():
            env.chmod(0o600)
        else:
            write_private(env, TEMPLATE.encode())
    except OSError as exc:
        raise SecretsError(f"cannot use {path} ({exc.strerror}); on the VM, run kp-setup") from None
    return path


def lines(path: Path) -> dict[str, str]:
    """secrets.env as {name: value}; empty when it is missing or cannot be read."""
    found = {}
    try:
        text = path.read_text(encoding="utf-8-sig")     # Notepad may add a BOM
    except (OSError, ValueError):
        text = ""
    for line in text.splitlines():
        name, _, value = line.partition("=")
        found[name.strip()] = value.strip().strip("\"'")
    return found


def value(project: Project, name: str) -> str:
    """One line of secrets.env, '' when it is not filled in."""
    return lines(folder(project) / ENV).get(name, "")


def client(project: Project, names: tuple[str, str] = CLIENT) -> tuple[str, str]:
    """An app's ID and secret from secrets.env; names are their lines there."""
    path = folder(project) / ENV
    found = lines(path)
    if missing := [k for k in names if not found.get(k)]:
        raise SecretsError(f"{' and '.join(missing)} missing in {path}")
    return found[names[0]], found[names[1]]


def cipher(project: Project, create: bool = False) -> Fernet:
    given = os.environ.get("CREDENTIALS_DIRECTORY")     # set by systemd when a unit loads the key itself
    places = [Path(given) / CREDENTIAL] if given else []
    places.append(folder(project) / KEY if WINDOWS else RUN_KEY)
    try:
        path = next((p for p in places if p.is_file()), None)
        if path is None:
            if not (WINDOWS and create):
                raise SecretsError("the token key is missing" + ("" if WINDOWS else "; run kp-setup on the VM"))
            path = places[-1]
            write_private(path, Fernet.generate_key())
        return Fernet(path.read_bytes().strip())
    except OSError as exc:
        raise SecretsError(f"the token key cannot be read ({exc.strerror})") from None
    except ValueError:
        raise SecretsError("the token key is damaged") from None


def _entries(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise SecretsError(f"{path} cannot be read") from None
    return data if isinstance(data, dict) else {}


def load(project: Project, name: str) -> dict | None:
    """A stored sign-in, or None when there is none."""
    sealed = _entries(folder(project) / TOKENS).get(name)
    if sealed is None:
        return None
    try:
        return json.loads(cipher(project).decrypt(sealed.encode()))
    except (InvalidToken, ValueError, AttributeError):
        raise SecretsError("the saved sign-in does not fit this computer's key") from None


def save(project: Project, name: str, data: dict | None) -> None:
    """Store one sign-in; None removes it."""
    with _lock:
        path = prepare(project) / TOKENS
        entries = _entries(path)
        if data is None:
            entries.pop(name, None)
        else:
            entries[name] = cipher(project, create=True).encrypt(json.dumps(data).encode()).decode()
        try:
            write_private(path, json.dumps(entries, indent=1).encode())
        except OSError as exc:
            raise SecretsError(f"could not write {path} ({exc.strerror})") from None
