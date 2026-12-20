"""Sprite index, synth and sfx names, captions, safe zone, camera edge, vault, git, make."""

import json
import subprocess

import numpy as np
from PIL import Image

from kpstudio import gitops, make, sprites, synth, text, vault
from kpstudio.audio import AudioError, expand_tracks, mix
from kpstudio.render import apply_camera
from kpstudio.schema import load_scene
from kpstudio.validate import validate_scene

from conftest import scene_dict


def add_sprites(root):
    folder = root / "assets" / "characters" / "hero"
    folder.mkdir(parents=True)
    for i in range(3):
        Image.new("RGBA", (8, 12), (10 * i, 200, 50, 255)).save(folder / f"hero_run_{i}.png")
    ref = root / "assets" / "reference" / "old"
    ref.mkdir(parents=True)
    Image.new("RGBA", (8, 12), (0, 200, 50, 255)).save(ref / "hero_run_0.png")      # identical copy
    Image.new("RGBA", (8, 12), (9, 9, 9, 255)).save(ref / "hero_run_1.png")         # differs: gets a prefix


def test_index_names_groups_dedupe_and_refresh(project):
    add_sprites(project.root)
    idx = sprites.load(project.root, project.settings)
    assert idx.ref("hero_run_0") == "assets/characters/hero/hero_run_0.png"
    assert "old/hero_run_1" in idx.sprites and "old/hero_run_0" not in idx.sprites
    assert idx.anims["hero_run"] == ["hero_run_0", "hero_run_1", "hero_run_2"]
    assert idx.suggest("hero_rn_0")[0] == "hero_run_0"
    Image.new("RGBA", (8, 12), (1, 1, 1, 255)).save(project.root / "assets" / "characters" / "hero" / "hero_run_3.png")
    assert len(sprites.load(project.root, project.settings).anims["hero_run"]) == 4


def test_scene_uses_sprite_names_and_anim_groups(project, make_short):
    add_sprites(project.root)
    data = scene_dict()
    data["shots"][0]["actors"][0].pop("sprite")
    data["shots"][0]["actors"][0]["anim"] = {"sprite": "hero_run", "fps": 8}
    data["shots"][1]["actors"][0]["sprite"] = "hero_rn_2"
    issues = [str(i) for i in validate_scene(load_scene(make_short(data) / "scene.json"), project)]
    assert any("hero_rn_2 (did you mean hero_run_2" in i for i in issues)
    assert not any("shot a actor hero" in i and "missing" in i for i in issues)


def test_synth_is_deterministic_and_cached(project):
    a = synth.music_file(project.root, "calm", "warm", None, 4.0, seed=3)
    b = synth.music_file(project.root, "calm", "warm", None, 4.0, seed=3)
    assert a == b and a.with_suffix(".txt").is_file()
    assert np.array_equal(synth.music("comic", "major", 120, 1, 5), synth.music("comic", "major", 120, 1, 5))
    for name in synth.SFX_NAMES:
        assert np.max(np.abs(synth.sfx(name))) > 0


def test_audio_music_preset_and_sfx_names(project, make_short):
    data = scene_dict(audio={"music": {"preset": "chase", "end_s": 1.5}, "sfx": [{"name": "coin", "at_s": 0.5}]})
    scene = load_scene(make_short(data) / "scene.json")
    tracks = expand_tracks(scene, project.root)
    assert tracks[0]["loop"] and tracks[0]["end_s"] == 1.5 and "generated" in tracks[0]["file"]
    assert tracks[1]["start_s"] == 0.5
    assert mix(scene, project, project.root / "m.wav").is_file()
    bad = scene_dict(audio={"sfx": [{"name": "kazoo"}]})
    try:
        expand_tracks(load_scene(make_short(bad) / "scene.json"), project.root)
        raise AssertionError("expected AudioError")
    except AudioError as exc:
        assert "kazoo" in str(exc)


def test_caption_wraps_centres_and_draws():
    lines = text.wrap("Bawal ang sabit dito, kuya!", text.max_chars(80, 1))
    assert all(len(l) <= text.max_chars(80, 1) for l in lines) and lines[0].startswith("BAWAL")
    im = Image.new("RGBA", (135, 240), (0, 0, 0, 255))
    text.draw_caption(im, "HI", 0.0, (6, 24, 115, 192))
    assert (255, 255, 255, 255) in [im.getpixel((x, y)) for x in range(135) for y in range(20, 40)]
    assert text.unknown_chars("Hi ~") == {"~"}


def test_text_and_safe_zone_warnings(project, make_short):
    data = scene_dict()
    data["shots"][0]["text"] = {"text": "Bottom caption", "y": 230}
    data["shots"][1]["actors"][0]["y"] = 225
    data["shots"][1]["actors"][0]["role"] = "character"
    warnings = [str(i) for i in validate_scene(load_scene(make_short(data) / "scene.json"), project) if i.level == "warning"]
    assert any("text" in w and "safe area" in w for w in warnings)
    assert any("platform UI zone" in w for w in warnings)


def test_shake_repeats_the_edge_by_default():
    world = Image.new("RGBA", (10, 10), (50, 60, 70, 255))
    for frame in range(20):
        out = apply_camera(world, {"shake": 1}, frame)
        assert all(out.getpixel((x, y)) == (50, 60, 70, 255) for x in (0, 9) for y in (0, 9))


def test_vault_note_fields_and_log_keep_format(project, make_short):
    folder = make_short()
    note = project.root / "vault" / "Demo Series" / "Shorts" / "01 Test.md"
    note.parent.mkdir(parents=True)
    note.write_bytes(b"---\r\nseries: Demo\r\nstatus: idea\r\n---\r\n# 01 Test\r\n\r\nBody\r\n")
    scene = load_scene(folder / "scene.json")
    assert vault.find_note(project, scene) == note
    assert vault.set_fields(note, {"status": "scripted", "slug": "01-test"}) == ["status", "slug"]
    for k in range(15):
        vault.add_log(note, f"entry {k}")
    raw = note.read_bytes().decode()
    assert raw.startswith("---\r\nseries: Demo\r\nstatus: scripted\r\nslug: 01-test\r\n---\r\n# 01 Test")
    assert "\n" not in raw.replace("\r\n", "")
    assert "entry 2\r\n" not in raw and "- entry 14\r\n" in raw and raw.count("- entry") == vault.LOG_KEEP
    assert vault.find_note(project, scene) == note                      # now found by slug
    try:
        vault.set_fields(note, {"title": "x"})
        raise AssertionError("expected VaultError")
    except vault.VaultError:
        pass


def test_commit_only_named_paths(tmp_path):
    def git(*a):
        return subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True, text=True)
    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (tmp_path / "keep.txt").write_text("a")
    (tmp_path / "other.txt").write_text("b")
    assert gitops.commit_paths(tmp_path, [tmp_path / "keep.txt"], "test: one").startswith("git: ")
    assert git("status", "--porcelain").stdout.strip() == "?? other.txt"
    assert gitops.commit_paths(tmp_path, [tmp_path / "keep.txt"], "again") == "git: no changes to commit"


def test_make_end_to_end_without_commit(project, make_short):
    make_short()
    report = make.make(project, "01-test", commit=False)
    assert report.ok, report.text()
    assert (project.root / "exports" / "demo" / "01-test" / "01-test.mp4").is_file()
    assert "LUFS" in report.text() and "vault:" in report.text()      # no note in the temp vault
