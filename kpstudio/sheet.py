"""The Google Sheet n8n posts from, read and changed cell by cell with a service account.

A service account is a Google robot user: it sees only what is shared with its address. Its key is google-sheet.json in the
[secrets] folder. Settings: [sheet] id (from the Sheet's address) and tab in kpstudio.toml; without an id the feature is off.
Columns are found by the names in row 1, so they may stand in any order. Setup: docs/n8n.md.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote, urlencode

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from kpstudio.config import Project
from kpstudio.upload import UploadError, secrets, youtube

KEY = "google-sheet.json"
SCOPE = "https://www.googleapis.com/auth/spreadsheets"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://sheets.googleapis.com/v4/spreadsheets"
TIMEOUT_S = 15
_tokens: dict[str, tuple[str, float]] = {}       # robot's address -> access token and when it ends; memory only
_last: dict[str, tuple[Table | None, float, str]] = {}      # Sheet id -> last good copy, when it was asked, and why that failed


class SheetError(UploadError):
    """The Sheet cannot be read or changed. Never holds the key or a token."""


@dataclass(frozen=True)
class Row:
    number: int                  # as in the Sheet, counted from 1
    values: dict[str, str]

    def get(self, column: str) -> str:
        return self.values.get(column, "")

    @property
    def version(self) -> str:
        return hashlib.sha256(json.dumps(self.values, sort_keys=True).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Table:
    columns: list[str]
    rows: list[Row]


def settings(project: Project) -> dict:
    return {"id": "", "tab": "Queue", **project.settings.get("sheet", {})}


def enabled(project: Project) -> bool:
    return bool(settings(project)["id"])


def link(project: Project) -> str:
    return f"https://docs.google.com/spreadsheets/d/{quote(str(settings(project)['id']), safe='')}/edit"


def robot(project: Project) -> tuple[str, rsa.RSAPrivateKey]:
    path = secrets.folder(project) / KEY
    try:
        found = json.loads(path.read_text(encoding="utf-8-sig"))
        key = serialization.load_pem_private_key(found["private_key"].encode(), None)
        email = str(found["client_email"])
    except FileNotFoundError:
        raise SheetError(f"The Sheet's key is not there yet: {path}. Steps: docs/n8n.md in the studio.") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnsupportedAlgorithm):
        raise SheetError(f"{path} is not a service account key from Google Cloud") from None
    if not isinstance(key, rsa.RSAPrivateKey):
        raise SheetError(f"{path} is not a service account key from Google Cloud")
    return email, key


def access_token(email: str, key: rsa.RSAPrivateKey) -> str:
    kept, ends = _tokens.get(email, ("", 0.0))
    if ends > time.time() + 60:
        return kept
    now = int(time.time())
    claims = {"iss": email, "scope": SCOPE, "aud": TOKEN_URL, "iat": now, "exp": now + 3600}
    text = b".".join(base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b"=") for part in ({"alg": "RS256", "typ": "JWT"}, claims))
    signed = text + b"." + base64.urlsafe_b64encode(key.sign(text, padding.PKCS1v15(), hashes.SHA256())).rstrip(b"=")
    body = urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": signed.decode()}).encode()
    try:
        reply = youtube.send("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body, TIMEOUT_S)
    except OSError:
        raise SheetError("Google did not answer; check the internet connection") from None
    token = reply.json().get("access_token")
    if reply.status != 200 or not token:
        raise SheetError(f"Google refused the Sheet's key ({reply.status}). Was it deleted, or is this computer's clock wrong?")
    _tokens[email] = (token, now + 3600)
    return token


def call(project: Project, method: str, path: str, body: dict | None = None) -> dict:
    email, key = robot(project)
    headers = {"Authorization": f"Bearer {access_token(email, key)}", "Content-Type": "application/json"}
    url = f"{API}/{quote(str(settings(project)['id']), safe='')}/{path}"
    try:
        reply = youtube.send(method, url, headers, json.dumps(body).encode() if body is not None else None, TIMEOUT_S)
    except OSError:
        raise SheetError("Google Sheets did not answer." + (" The change may or may not be saved; reload before trying again." if body else "")) from None
    if reply.status == 200:
        return reply.json()
    if reply.status == 401:
        _tokens.pop(email, None)
    why = {403: f"share it with {email} as Editor, and turn on the Google Sheets API in the robot's project",
           404: "check [sheet] id in kpstudio.toml", 400: "check [sheet] tab in kpstudio.toml", 429: "too many requests; wait a minute"}
    raise SheetError(f"Google Sheets answered {reply.status}: {why.get(reply.status, 'try again later')}")


def area(project: Project, cell: str = "") -> str:
    tab = "'" + str(settings(project)["tab"]).replace("'", "''") + "'"
    return f"{tab}!{cell}" if cell else tab


def letter(index: int) -> str:
    """0 -> A, 26 -> AA."""
    out, n = "", index + 1
    while n:
        n, rest = divmod(n - 1, 26)
        out = chr(65 + rest) + out
    return out


def read(project: Project) -> Table:
    lines = call(project, "GET", f"values/{quote(area(project), safe='')}").get("values", [])
    if not lines or "title" not in lines[0]:
        raise SheetError(f"the tab {settings(project)['tab']} has no title column in row 1")
    columns = [str(c).strip() for c in lines[0]]
    rows = [Row(n, {c: str(line[i]).strip() if i < len(line) else "" for i, c in enumerate(columns) if c})
            for n, line in enumerate(lines[1:], 2) if any(str(v).strip() for v in line)]
    table = Table(columns, rows)
    _last[str(settings(project)["id"])] = table, time.monotonic(), ""
    return table


def peek(project: Project, max_age: float) -> tuple[Table | None, str]:
    """The Sheet as read at most max_age seconds ago, and why it could not be read. For a page that has to open anyway:
    without an answer it gives the last good copy, and a failure is kept for max_age too, so not every page waits for it."""
    key = str(settings(project)["id"])
    table, asked, problem = _last.get(key, (None, float("-inf"), ""))
    if time.monotonic() - asked < max_age:
        return table, problem
    try:
        return read(project), ""
    except (UploadError, OSError) as exc:
        _last[key] = table, time.monotonic(), str(exc)
        return table, str(exc)


def change(project: Project, title: str, seen: str, values: dict[str, str], check: Callable[[Row], str], optional: tuple[str, ...] = ()) -> None:
    """Write some cells of the row with this title. seen is the version() the page showed, and check says why not, or ''.
    optional columns may be missing from the Sheet.
    Both look at the row as it is right now, because n8n and the owner's phone change it too."""
    table = read(project)
    found = [r for r in table.rows if r.get("title") == title]
    if len(found) != 1:
        raise SheetError(f"the Sheet has {len(found)} rows called '{title}'; it needs exactly one")
    row = found[0]
    if row.version != seen:
        raise SheetError("this row was changed in the meantime, so nothing was saved; look at it again")
    if why := check(row):
        raise SheetError(why)
    values = {c: v for c, v in values.items() if c in table.columns or c not in optional}
    if missing := [c for c in values if c not in table.columns]:
        raise SheetError(f"the Sheet has no column {', '.join(missing)} yet; add it to row 1")
    # RAW: '09:00' stays that text; otherwise Google makes a clock value of it that n8n reads differently
    call(project, "POST", "values:batchUpdate", {"valueInputOption": "RAW", "data": [
        {"range": area(project, f"{letter(table.columns.index(c))}{row.number}"), "values": [[v]]} for c, v in values.items()]})
    after = next((r for r in read(project).rows if r.number == row.number), None)
    if after is None or after.get("title") != title:
        raise SheetError(f"the rows moved while saving. Check row {row.number} in the Sheet: it may have got the change meant for '{title}'")
