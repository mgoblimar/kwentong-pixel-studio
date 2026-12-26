"""Web page smoke test: list, short page, an action, media limits, local-only guard."""

import io
import re

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from kpstudio.config import ProjectError
from kpstudio.web.app import BACKGROUND, FRAME, HERE, create_app, serve

from test_phase3 import NOTE, add_note

LOCAL = "http://127.0.0.1:8765"


def test_web_pages_actions_and_guards(project, make_short):
    make_short()
    add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test"), "01 Test.md")
    client = TestClient(create_app(project.root), base_url=LOCAL)

    page = client.get("/")
    assert page.status_code == 200 and "/short/demo/01-test" in page.text

    page = client.get("/short/demo/01-test")
    assert page.status_code == 200 and "He struts through a mall." in page.text and 'data-action="make"' in page.text
    assert all(f'<section class="tab" id="{tab}"' in page.text and f'href="#{tab}"' in page.text for tab in ("steps", "upload", "note", "details"))

    result = client.post("/action/demo/01-test/validate").json()
    assert result["ok"] and "01-test: valid" in result["text"]
    assert not client.post("/action/demo/01-test/status", data={"status": "nope"}).json()["ok"]

    assert client.get("/media/demo/01-test/contact").status_code == 404          # not rendered yet
    assert client.get("/media/demo/01-test/..%2F..%2Fkpstudio.toml").status_code == 404
    assert client.get("/short/demo/99-missing").status_code == 404

    assert client.post("/action/demo/01-test/validate", headers={"Origin": "https://evil.example"}).status_code == 403
    assert TestClient(create_app(project.root), base_url="http://evil.example").get("/").status_code == 403


def test_board_filters_status_and_broken_scene(project, make_short):
    folder = make_short()
    add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test"), "01 Test.md")
    add_note(project.root, NOTE.replace("He struts through a mall.", "A <b>parol</b> glows."), "02 Parol.md")
    client = TestClient(create_app(project.root), base_url=LOCAL)
    assert "/short/demo/02-parol" in client.get("/?q=glows").text and "/short/demo/01-test" not in client.get("/?q=glows").text
    assert "<b>parol</b>" not in client.get("/").text                             # note text is escaped
    assert "No shorts match" in client.get("/?series=nope").text and "No shorts match" in client.get("/?status=posted").text

    assert client.get("/status").json() == {"running": "", "seconds": 0, "last": None}
    client.post("/action/demo/01-test/validate")
    assert client.get("/status").json()["last"]["ok"]
    assert client.get("/still/demo/01-test").status_code == 404

    (folder / "scene.json").write_text("{broken")
    assert "Fix scene.json" in client.get("/").text or "fix scene.json" in client.get("/").text
    page = client.get("/short/demo/01-test")
    assert page.status_code == 200 and "not valid JSON" in page.text


TAILNET, LOGIN = "studio.example.ts.net", {"Tailscale-User-Login": "me@example.com"}


def test_tailnet_host_and_login(project, make_short, monkeypatch):
    make_short()
    monkeypatch.setenv("KP_WEB_HOST", TAILNET)
    with pytest.raises(ProjectError, match="ALLOWED_LOGIN"):
        create_app(project.root)
    monkeypatch.setenv("ALLOWED_LOGIN", "me@example.com")
    app = create_app(project.root)
    tablet = TestClient(app, base_url=f"https://{TAILNET}")
    assert tablet.get("/").status_code == 403
    assert tablet.get("/", headers={"Tailscale-User-Login": "you@example.com"}).status_code == 403
    assert ">VM</span>" in tablet.get("/", headers=LOGIN).text
    assert TestClient(app, base_url=LOCAL).get("/").status_code == 403            # no way around it on localhost
    assert TestClient(app, base_url="https://evil.example").get("/", headers=LOGIN).status_code == 403

    action = "/action/demo/01-test/validate"
    assert tablet.post(action, headers={**LOGIN, "Origin": f"https://{TAILNET}"}).json()["ok"]
    for origin in ("https://evil.example", f"http://{TAILNET}", "null"):
        assert tablet.post(action, headers={**LOGIN, "Origin": origin}).status_code == 403

    monkeypatch.setenv("KP_WEB_HOST", f"https://{TAILNET}")
    with pytest.raises(ProjectError, match="bare host name"):
        create_app(project.root)


def test_serve_listens_on_loopback_only(project, monkeypatch):
    seen = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **options: seen.update(options))
    serve(project.root, 8000)
    assert seen["host"] == "127.0.0.1" and seen["port"] == 8000


def test_buttons_that_spend_modal_credits_ask_first():
    # "new" on a short's page only scaffolds scene.json; on the art page it starts a GPU
    buttons = [(page.name, b) for page in (HERE / "templates").glob("*.html")
               for b in re.findall(r"<button\b.*?</button>", page.read_text(encoding="utf-8"), re.S)]
    spending = [b for page, b in buttons if "dry_run=on" not in b
                and ('data-action="batch"' in b or page == "art.html" and 'data-action="new"' in b)]
    assert len(spending) >= 3 and all("data-confirm=" in b for b in spending)


def test_the_header_says_laptop(project, make_short):
    make_short()
    assert ">Laptop</span>" in TestClient(create_app(project.root), base_url=LOCAL).get("/").text


def test_colours_come_from_the_theme_only():
    css = (HERE / "static" / "site.css").read_text(encoding="utf-8")
    rest = css[:css.index('[data-theme="mochi"] {')] + css[css.index(":root {"):]
    pages = [page.read_text(encoding="utf-8") for page in (HERE / "templates").glob("*.html")]
    assert not [found for text in (rest, *pages) for found in re.findall(r"(?<!&)#[0-9a-fA-F]{6}\b|(?:color|background): ?#[0-9a-fA-F]{3}\b|\brgba?\(", text)]
    assert all(f"{name}: {colour};" in css for name, colour in (("--bg", BACKGROUND), ("--frame", FRAME)))       # app.py repeats these two


def test_home_screen_icon(project, make_short):
    make_short()
    client = TestClient(create_app(project.root), base_url=LOCAL)
    assert '<link rel="manifest" href="/app.webmanifest">' in client.get("/").text
    app = client.get("/app.webmanifest").json()

    def picture(src):
        return Image.open(io.BytesIO(client.get(src).content)).convert("RGB")

    assert [picture(i["src"]).size for i in app["icons"]] == [(192, 192), (512, 512)] and app["display"] == "standalone"
    assert picture("/icon-192.png").getpixel((0, 0)) == (25, 60, 62)             # no logo set: the plain sign
    toml = project.root / "kpstudio.toml"
    toml.write_text(toml.read_text() + '\n[web]\nicon = "assets/box.png"\n')
    assert picture("/icon-192.png").getpixel((0, 0)) == (200, 50, 50)
    assert client.get("/icon-9999.png").status_code == 404
