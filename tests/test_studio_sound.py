"""The studio-sound copy with real ffmpeg, which copy each platform gets, and the read-only upload status."""

import asyncio
import shutil

import pytest

from kpstudio import audio, cli, encode, mcp_server, shorts, vault
from kpstudio.upload import UploadError, facebook, sound, youtube

import test_facebook
import test_upload
from conftest import scene_dict
from test_upload import REF

studio_copy = sound.studio_copy                            # test_upload's short replaces it
google, ready_for_google = test_upload.google, test_upload.ready
meta, ready = test_facebook.meta, test_facebook.ready
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def export(project, voice: str = "sine=f=300:r=44100:d=2,volume=0.05") -> shorts.Details:
    """A real 2 s MP4 as the short's export. voice: a lavfi source, "" for no sound track."""
    movie = shorts.details(project, REF).files["mp4"]
    extra = ["-f", "lavfi", "-i", voice, "-c:a", "aac"] if voice else []
    encode.ffmpeg("-f", "lavfi", "-i", "testsrc=s=64x112:r=30:d=2", *extra, "-pix_fmt", "yuv420p", str(movie))
    return shorts.details(project, REF)


def picture(movie, tmp_path) -> bytes:
    out = tmp_path / f"{movie.stem}.h264"
    encode.ffmpeg("-i", str(movie), "-map", "0:v", "-c", "copy", str(out))
    return out.read_bytes()


@needs_ffmpeg
def test_the_copy_is_level_and_the_export_stays(ready, tmp_path):
    d = export(ready)
    source = d.files["mp4"]
    before, quiet = source.read_bytes(), audio.level(source)
    out, line = studio_copy(ready, d)
    level = audio.level(out)
    assert quiet is not None and quiet < -30 and level is not None and abs(level + 14) <= 0.5 and "LUFS" in line
    assert out == source.with_name("01-test_studio.mp4") and source.read_bytes() == before and picture(out, tmp_path) == picture(source, tmp_path)
    assert not list((d.short.folder / "render").glob("*studio*.wav"))

    made = out.stat().st_mtime_ns
    assert studio_copy(ready, d)[0].stat().st_mtime_ns == made                   # kept
    export(ready, "sine=f=500:r=44100:d=2")
    assert studio_copy(ready, d)[0].stat().st_mtime_ns != made                   # the export changed


@needs_ffmpeg
@pytest.mark.parametrize("voice", ["", "anullsrc=r=44100:cl=mono:d=2"])
def test_a_silent_export_gets_the_mix_of_the_scene(ready, make_short, voice):
    make_short(scene_dict(audio={"music": {"preset": "chase"}, "sfx": [{"name": "coin", "at_s": 0.5}]}))
    out = studio_copy(ready, export(ready, voice))[0]
    level, made = audio.level(out), out.stat().st_mtime_ns
    assert level is not None and abs(level + 14) <= 0.5
    make_short(scene_dict(audio={"music": {"preset": "chase", "seed": 2}}))
    assert studio_copy(ready, shorts.details(ready, REF))[0].stat().st_mtime_ns != made      # the mix changed
    make_short(scene_dict(audio={}))
    with pytest.raises(UploadError, match="no music or sound effects"):
        studio_copy(ready, shorts.details(ready, REF))


def test_a_dance_has_no_studio_sound(ready):
    d = shorts.details(ready, REF)
    (d.short.folder / "dance.json").write_text("{}")
    with pytest.raises(UploadError, match="needs a song"):
        studio_copy(ready, d)
    assert not (d.short.folder / "render").exists()


def test_each_platform_gets_the_copy_only_with_studio_sound(ready, google, meta, monkeypatch):
    test_facebook.sign_in(ready)
    test_upload.sign_in(ready)
    asked = []
    monkeypatch.setattr(sound, "studio_copy", lambda project, d: asked.append(d.short.ref) or (d.files["mp4"], "studio sound: x"))
    monkeypatch.setattr(encode, "without_sound", lambda movie, out: movie)
    for choice, times in (("silent", 0), ("studio", 1)):
        asked.clear()
        first = youtube.upload(ready, REF, answers=youtube.Answers(kids=False, ai=False, sound=choice))
        second = facebook.upload(ready, REF, lambda text: None, facebook.Answers(ai=False, sound=choice))
        assert first.ok and second.ok and asked == [REF] * times * 2
        assert ("studio sound: x" in first.text()) == ("studio sound: x" in second.text()) == bool(times)
        vault.set_fields(shorts.resolve(ready, REF).note, {"youtube_id": "", "facebook_id": ""})


def test_upload_status_reads_the_note_and_changes_nothing(ready, monkeypatch, capsys):
    monkeypatch.setenv("KP_PROJECT", str(ready.root))
    note = shorts.resolve(ready, REF).note
    assert mcp_server.upload_status("01-test").count("not sent") == 3
    vault.set_fields(note, {"youtube_id": "abc", "youtube_status": "scheduled", "uploaded_at": '"2026-12-26 16:00"', "upload_sound": "studio"})
    before = note.read_bytes()
    text = mcp_server.upload_status("01-test")
    assert "YouTube: scheduled, id abc, uploaded 2026-12-26 16:00" in text and "upload_sound studio" in text and "Facebook: not sent" in text
    assert cli.main(["--project", str(ready.root), "upload-status", "01-test"]) == 0 and text in capsys.readouterr().out
    assert note.read_bytes() == before and mcp_server.upload_status("nope").startswith("error:")


def test_mcp_has_no_upload_tool():
    names = {t.name for t in asyncio.run(mcp_server.server.list_tools())}
    assert {n for n in names if "upload" in n or "connect" in n or "tiktok" in n} == {"upload_status"}
