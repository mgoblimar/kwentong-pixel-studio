import copy

from kpstudio.schema import load_scene
from kpstudio.validate import validate_scene

from conftest import scene_dict


def run(project, folder):
    scene = load_scene(folder / "scene.json")
    return [str(i) for i in validate_scene(scene, project.root, project.canvas) if i.level == "error"]


def test_valid_scene_has_no_errors(project, make_short):
    assert run(project, make_short()) == []


def test_gap_between_shots_is_an_error(project, make_short):
    data = scene_dict()
    data["shots"][1]["start_s"] = 1.2
    assert any("gap at 1s" in e for e in run(project, make_short(data)))


def test_shots_must_reach_length(project, make_short):
    assert any("length_s" in e for e in run(project, make_short(scene_dict(length_s=3.0))))


def test_canvas_override_must_scale_to_output(project, make_short):
    data = scene_dict()
    data["shots"][1]["canvas"] = {"w": 100, "h": 160, "scale": 12, "fps": 30}
    assert any("not (1080, 1920)" in e for e in run(project, make_short(data)))


def test_good_canvas_override_passes(project, make_short):
    data = scene_dict()
    data["shots"][1].update(canvas={"w": 90, "h": 160, "scale": 12, "fps": 30}, note="close-up on purpose")
    assert run(project, make_short(data)) == []


def test_missing_sprite_is_reported(project, make_short):
    data = scene_dict()
    data["shots"][0]["actors"][0]["sprite"] = "assets/nope.png"
    assert any("missing image" in e for e in run(project, make_short(data)))


def test_out_of_frame_unless_offscreen_ok(project, make_short):
    data = scene_dict()
    data["shots"][0]["actors"][0]["path"] = [[0, -30, 100], [1, 60, 100]]
    assert any("out of frame" in e for e in run(project, make_short(data)))
    data["shots"][0]["actors"][0]["offscreen_ok"] = True
    assert run(project, make_short(data)) == []


def test_character_overlap_unless_overlap_ok(project, make_short):
    data = scene_dict()
    other = copy.deepcopy(data["shots"][0]["actors"][0]) | {"id": "lola"}
    data["shots"][0]["actors"].append(other)
    assert any("hero overlaps lola" in e for e in run(project, make_short(data)))
    data["shots"][0]["actors"][1]["overlap_ok"] = True
    assert run(project, make_short(data)) == []


def test_unknown_effect_and_effect_checks(project, make_short):
    data = scene_dict()
    data["shots"][1]["actors"] = [{"effect": "glow"}]
    assert any("'glow' is not in effects.py" in e for e in run(project, make_short(data)))
    folder = make_short(data, effects="def glow(ctx, c, t, a):\n    pass\n\ndef checks(ctx):\n    return ['too dark']\n")
    assert run(project, folder) == ["ERROR effects.checks: too dark"]
