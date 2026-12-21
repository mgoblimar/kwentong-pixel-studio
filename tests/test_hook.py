"""Hook check with a fake Haiku: verdicts, saved result, and what stops a render."""

import pytest

from kpstudio import hook, make, post
from kpstudio.config import Project, load_project

from test_phase3 import NOTE, add_note

RULES = "# Hook Rules\n\n## First second\n- Movement in frame 1.\n- Subject on screen.\n\n## Loop\n- Cuts cleanly.\n"
PASS = "1. pass - he struts\n2. pass - he is there\nRewrite: same"
FAIL = "Sure:\n**1.** FAIL - he stands still\n2. warn - small\nRewrite: He leaps at the camera."


@pytest.fixture
def ready(project, make_short, monkeypatch):
    """A short with a note, rules, mode block, and a fake Haiku whose reply the test sets."""
    folder = make_short()
    note = add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test"), "01 Test.md")
    (project.root / "vault" / "04 Hook Rules.md").write_text(RULES)
    calls = {"reply": PASS, "prompts": []}

    def fake(prompt, cfg, system=""):
        calls["prompts"].append(prompt)
        if isinstance(calls["reply"], Exception):
            raise calls["reply"]
        return calls["reply"]

    monkeypatch.setattr(post, "run_claude", fake)
    p = Project(project.root, {**load_project(project.root).settings, "hook": {"mode": "block"}})
    return p, folder, note, calls


def test_verdict_prompt_and_saved_result(ready):
    p, folder, note, calls = ready
    add_note(p.root, NOTE.replace("status: idea", "status: posted\r\nviews: 1,300")
             .replace("He struts through a mall.", "He sprints."), "03 Best.md")
    calls["reply"] = FAIL
    report = hook.check_hook(p, "01-test")
    assert not report.ok and "hook 01-test: fail" in report.text() and "He leaps at the camera." in report.text()
    prompt = calls["prompts"][0]
    assert "He struts" in prompt and "03 Best (1300 views): He sprints." in prompt and "Cuts cleanly" not in prompt

    hook.check_hook(p, "01-test")
    assert len(calls["prompts"]) == 1                         # same line: hook.json is reused
    note.write_bytes(note.read_bytes().replace(b"struts", b"leaps"))
    calls["reply"] = PASS
    assert hook.check_hook(p, "01-test").ok and len(calls["prompts"]) == 2


def test_make_blocks_and_frames_warns(ready):
    p, folder, note, calls = ready
    calls["reply"] = FAIL
    report = make.make(p, "01-test", commit=False)
    assert not report.ok and "nothing rendered" in report.text() and not (folder / "frames").exists()

    report = make.frames(p, "01-test")
    assert report.ok and "hook: fail" in report.text() and (folder / "render" / "contact.png").is_file()

    assert "hook:" not in make._frames(p, "01-test")[1].text()   # save_golden and --skip-hook
    (folder / "golden.json").write_text("{}")
    assert "hook:" not in make.frames(p, "01-test").text()       # approved shorts are left alone


def test_haiku_problems_never_block(ready):
    p, folder, note, calls = ready
    for reply in (RuntimeError("claude CLI not found on PATH"), "no format here"):
        calls["reply"] = reply
        verdict = hook.judge(p, note, folder)
        assert verdict.level == "unchecked"
    report = make.Report()
    from kpstudio.schema import load_scene
    assert hook.gate(p, load_scene(folder / "scene.json"), report, block=True)
    assert "hook: unchecked" in report.text() and not (folder / "hook.json").exists()
