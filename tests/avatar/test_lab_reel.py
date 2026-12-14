import json

import pytest

from avatar.lab import compose, reel

pytestmark = pytest.mark.timeout(10)


def test_each_expression_gets_its_own_held_section_under_its_caption():
    made = reel.reel([("怒り", "angry"), ("むぅ", "pout")], seconds=2.0)
    assert made["seconds"] == 4.0 and len(made["frames"]) == 120, f"two expressions of 2 s at 30 per second, got {len(made['frames'])} frames"
    assert made["expressions"] == ["怒り", "むぅ"]
    first, second = made["frames"][:60], made["frames"][60:]
    assert {f["expression"] for f in first} == {"怒り"} and {f["section"] for f in first} == {"angry"}
    assert {f["expression"] for f in second} == {"むぅ"} and {f["section"] for f in second} == {"pout"}
    assert max(f["yaw"] for f in first) > 0.29 and min(f["yaw"] for f in first) < -0.29, "the head should sway both ways once"
    assert all(f["eye_open"] == 1.0 and f["mouth"] == 0.0 for f in made["frames"]), "the expression alone should shape eyes and mouth"
    assert [name for name, _, _ in compose.sections(made)] == ["angry", "pout"], "the compositor should caption each expression"


def test_pairs_parse_and_a_bare_name_is_its_own_caption():
    assert reel.parse(["怒り=angry", "smile"]) == [("怒り", "angry"), ("smile", "smile")]
    with pytest.raises(ValueError, match="engine name=caption"):
        reel.parse(["=angry"])
    with pytest.raises(ValueError, match="at least one"):
        reel.reel([])


def test_the_command_writes_names_as_they_are(tmp_path, capsys):
    out = tmp_path / "reel.json"
    assert reel.main([str(out), "ぽかん=blank", "--seconds", "1"]) == 0
    assert "1 expressions, 30 frames" in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8"))["frames"][0]["expression"] == "ぽかん"
    assert reel.main([str(out)]) == 2


def test_a_gesture_reel_fires_each_gesture_once_on_a_still_face(tmp_path, capsys):
    made = reel.gesture_reel([("nod", "nod"), ("wave", "a wave")], seconds=3.0)
    assert len(made["frames"]) == 180 and made["gestures"] == ["nod", "wave"]
    fired = [(index, frame["gesture"]) for index, frame in enumerate(made["frames"]) if "gesture" in frame]
    assert fired == [(12, "nod"), (102, "wave")], f"each gesture should fire once, 0.4 s into its section, got {fired}"
    assert all(frame["yaw"] == 0 and frame["pitch"] == 0 and frame["expression"] == "neutral" for frame in made["frames"]), "only the gesture should move"
    assert [name for name, _, _ in compose.sections(made)] == ["nod", "a wave"]
    with pytest.raises(ValueError, match="too short"):
        reel.gesture_reel([("nod", "nod")], seconds=0.3)
    out = tmp_path / "gestures.json"
    assert reel.main([str(out), "--gestures", "bounce", "--seconds", "2"]) == 0
    assert "1 gestures, 60 frames" in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8"))["frames"][12]["gesture"] == "bounce"
