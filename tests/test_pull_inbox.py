"""Ideas from the inbox repo: what is new, and the note, sprite and scene.json made from one. No network."""

import importlib.util
from pathlib import Path

import pytest
from PIL import Image

from kpstudio import shorts, vault
from kpstudio.config import ProjectError, load_project

from test_phase3 import add_note

spec = importlib.util.spec_from_file_location("pull_inbox", Path(__file__).parents[1] / "scripts" / "pull_inbox.py")
assert spec and spec.loader
pull_inbox = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pull_inbox)

IDEA = """---
series: Demo
status: idea-from-hermes
number: new
slug: new-mud
facebook_ai: false
---
# Mud

**Hook (first second):** He wants the mud.

## Lore (sourced)
- A claim from the web.

## Scenes
1. He sees it (0-3 s)
2. He falls in (3-7 s)

## The catch
It was not mud.
"""
NAME = "2026-12-31-mud.md"
ART = {"cow-1.png": "assets/characters/animals/cow_stand.png"}


@pytest.fixture
def setup(project):
    add_note(project.root)      # demo part 02
    toml = project.root / "kpstudio.toml"
    toml.write_text(toml.read_text() + '\n[inbox]\nrepo = "https://example.test/me/my-inbox.git"\n')
    p = load_project(project.root)
    inbox = pull_inbox.inbox_dir(p)
    (inbox / "notes").mkdir(parents=True)
    (inbox / "art" / "mud").mkdir(parents=True)
    (inbox / "notes" / NAME).write_text(IDEA, encoding="utf-8")
    picture = Image.new("RGB", (512, 512), (255, 255, 255))
    picture.paste((228, 59, 68), (128, 128, 384, 384))
    picture.save(inbox / "art" / "mud" / "cow-1.png")
    return p, inbox


def files(folder: Path) -> dict[Path, bytes]:
    return {f.relative_to(folder): f.read_bytes() for f in folder.rglob("*") if f.is_file()}


def test_add_makes_note_sprite_and_scene_and_leaves_the_inbox_alone(setup):
    pytest.importorskip("proper_pixel_art")
    p, inbox = setup
    before = files(inbox)
    assert inbox == p.root.parent / "my-inbox"
    assert "1 new note(s)" in pull_inbox.listing(inbox, pull_inbox.new_notes(p, inbox))[-1]

    pull_inbox.add(p, inbox, NAME, ART)
    note = p.root / "vault" / "Demo Series" / "Shorts" / "03 Mud.md"
    text = vault.read(note)
    assert vault.fields(text) == {"series": "Demo", "status": "idea", "slug": "03-mud", "number": "3"}   # none of the inbox's own fields
    assert "# 03 Mud\n" in text and "A claim from the web." in text and "my-inbox/notes/" + NAME in text
    animals = p.root / "assets" / "characters" / "animals"
    assert Image.open(animals / "cow_stand.png").width < 64
    assert (animals / "raw" / "cow_stand_raw.png").read_bytes() == (inbox / "art" / "mud" / "cow-1.png").read_bytes()
    scene = shorts.details(p, "03-mud").scene
    assert scene and [s.end_s for s in scene.shots] == [3.0, 7.0]

    assert files(inbox) == before and pull_inbox.new_notes(p, inbox) == []
    with pytest.raises(ProjectError, match="not a new note"):
        pull_inbox.add(p, inbox, NAME, ART)


@pytest.mark.parametrize("art", [{}, {"cow-1.png": "../cow.png"}, {"cow-1.png": "assets/Cow 1.png"}, {"cow-1.png": "assets/box.png"},
                                 {**ART, "other.png": "assets/other.png"}])
def test_bad_art_targets_write_nothing(setup, art):
    p, inbox = setup
    before = files(p.root)
    with pytest.raises(ProjectError):
        pull_inbox.add(p, inbox, NAME, art)
    assert files(p.root) == before


def test_add_skips_reserved_numbers_or_takes_the_one_given(setup):
    pytest.importorskip("proper_pixel_art")
    p, inbox = setup
    p.settings.setdefault("vault", {})["reserved"] = {"demo": "3-9"}
    assert "10 Mud.md" in pull_inbox.add(p, inbox, NAME, ART)[0]
    (inbox / "notes" / "2027-01-01-mud.md").write_text(IDEA.replace("# Mud", "# Mud two"), encoding="utf-8")
    other = {"cow-1.png": "assets/characters/animals/cow_two.png"}
    assert "20 Mud two.md" in pull_inbox.add(p, inbox, "2027-01-01-mud.md", other, number="20")[0]


def test_the_other_layout_hermes_writes_is_read_too(setup):
    p, inbox = setup
    (inbox / "notes" / "2027-01-02-41-jog.md").write_text("""---
series: Demo
number: 41
---
# 41 Jog

**Hook (first second):** They all jog.

## Script beats (7 s, vertical)
1. Day one (0-3.5 s): he joins.
2. Alone (3.5-7 s): he leads.

**The catch:** Everyone quit.

**On-screen text:** day one
""", encoding="utf-8")
    pull_inbox.add(p, inbox, "2027-01-02-41-jog.md", {}, number="41")
    d = shorts.details(p, "41-jog")
    assert d.short.title == "41 Jog" and d.brief["catch"] == "Everyone quit."
    assert d.scene and [(s.end_s, s.note) for s in d.scene.shots] == [(3.5, "Day one: he joins"), (7.0, "Alone: he leads")]


def test_a_missing_setting_is_told(project):
    with pytest.raises(ProjectError, match="inbox"):
        pull_inbox.inbox_dir(project)
