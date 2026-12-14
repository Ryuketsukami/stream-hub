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
