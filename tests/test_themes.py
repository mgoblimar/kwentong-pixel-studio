"""Every theme in themes.css: all tokens, readable contrast. Then the [web] settings, the Settings page and mascots."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from kpstudio.web import themes
from kpstudio.web.app import create_app

TOKENS = {"bg", "panel", "raise", "frame", "on-frame", "ink", "text", "muted", "link", "focus", "accent", "on-accent",
          "posted", "sched", "uploaded", "skip", "bad", "hi", "lo"}
TEXT = [("text", "bg"), ("text", "panel"), ("text", "raise"), ("muted", "bg"), ("muted", "panel"), ("link", "bg"), ("link", "panel"),
        ("bad", "panel"), ("on-accent", "accent"), ("ink", "posted"), ("ink", "sched"), ("ink", "uploaded"), ("on-frame", "frame")]


def luminance(color: str) -> float:
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one: str, two: str) -> float:
    low, high = sorted((luminance(one), luminance(two)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", themes.every().values(), ids=lambda t: t.key)
def test_tokens_and_contrast(theme):
    assert set(theme.colors) == TOKENS and all(len(c) == 7 for c in theme.colors.values()) and theme.name != theme.key
    if not theme.dark:
        assert theme.colors["ink"] == theme.colors["text"]
    pairs = [(a, b, 4.5) for a, b in TEXT] + [("focus", "bg", 3)] + ([("hi", "panel", 3)] if theme.dark else [("ink", "skip", 4.5)])
    low = [f"{a} on {b}: {found:.2f}, want {least}" for a, b, least in pairs
           if (found := contrast(theme.colors[a], theme.colors[b])) < least]
    assert not low


def test_every_block_is_read():
    css = themes.CSS.read_text(encoding="utf-8")
    assert css.count("[data-theme=") == css.count("color-scheme:") == len(themes.every())
    assert {"mochi", "shark", "bakery", "dreamy", "tikbalang"} <= set(themes.every())


def client_with(project, web: str) -> TestClient:
    toml = project.root / "kpstudio.toml"
    toml.write_text(toml.read_text() + "\n[web]\n" + web)
    return TestClient(create_app(project.root), base_url="http://127.0.0.1:8765")


def test_defaults(project):
    client = client_with(project, "")
    page = client.get("/settings").text
    assert '<html lang="en" data-theme="mochi">' in page and 'dark.matches ? "tikbalang" : "mochi"' in page
    assert '<meta name="theme-color" content="#D8C3B0">' in page and client.get("/app.webmanifest").json()["theme_color"] == "#D8C3B0"
    assert page.count("data-use-theme=") == len(themes.every()) and "/mascot/" not in page and 'class="problem"' not in page
    assert client.get("/mascot/mochi").status_code == 404


def test_settings_from_the_toml(project):
    sprite = Image.new("RGBA", (30, 40))
    sprite.paste((200, 50, 50, 255), (5, 10, 15, 30))              # 10x20 inside transparent margins
    sprite.save(project.root / "assets" / "shark.png")
    client = client_with(project, 'theme = "shark"\ndark_theme = "nope"\nmascots = { shark = "assets/shark.png", mochi = "kpstudio.toml", '
                                  'bakery = "assets/../kpstudio.toml", dreamy = "assets/tone.wav" }\n')
    page = client.get("/settings").text
    assert 'data-theme="shark">' in page and 'theme = "shark"' in page and '"nope" is not a theme'.replace('"', "&#34;") in page
    assert '<meta name="theme-color" content="#B8C0F0">' in page and client.get("/app.webmanifest").json()["theme_color"] == "#B8C0F0"
    assert '[data-theme="shark"] { --mascot: url("/mascot/shark"); --mascot-w: 40px; --mascot-h: 80px;' in client.get("/").text      # for the empty states
    assert 'width="40" height="80"' in page                       # 4x, a whole number
    assert Image.open(io.BytesIO(client.get("/mascot/shark").content)).size == (10, 20)
    assert [client.get(f"/mascot/{key}").status_code for key in ("mochi", "bakery", "dreamy", "tikbalang", "nope")] == [404] * 5
