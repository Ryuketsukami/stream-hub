import pytest

from avatar.lab import timeline

pytestmark = pytest.mark.timeout(10)


def test_the_script_is_27_seconds_and_every_value_stays_in_range():
    made = timeline.timeline()
    frames = made["frames"]
    assert len(frames) == 810 and made["seconds"] == 27.0, f"expected 810 frames (27 s), got {len(frames)}"
    for number, frame in enumerate(frames):
        for name in ("yaw", "pitch", "roll", "gaze_x", "gaze_y"):
            assert -1 <= frame[name] <= 1, f"frame {number}: {name} is {frame[name]}, outside -1..1"
        for name in ("eye_open", "mouth"):
            assert 0 <= frame[name] <= 1, f"frame {number}: {name} is {frame[name]}, outside 0..1"


def test_each_section_moves_what_it_names_and_nothing_else():
    by_section = {}
    for frame in timeline.timeline()["frames"]:
        by_section.setdefault(frame["section"], []).append(frame)
    turn = by_section["turn left and right"]
    assert max(f["yaw"] for f in turn) > 0.99 and min(f["yaw"] for f in turn) < -0.99, "the turn must reach both ends"
    assert all(f["pitch"] == 0 and f["roll"] == 0 for f in turn), "the turn must not nod or tilt"
    assert min(f["eye_open"] for f in by_section["rest"]) < 0.05, "the rest section must hold one full blink"
    assert max(f["mouth"] for f in by_section["talking"]) > 0.9, "talking must open the mouth wide at its loudest"
    for name in timeline.EXPRESSIONS:
        assert {f["expression"] for f in by_section[name]} == {name}, f"the {name} section must hold that expression"
    assert {f["expression"] for f in by_section["talking"]} == {"neutral"}


def test_the_script_starts_and_ends_at_rest_so_clips_cut_cleanly():
    frames = timeline.timeline()["frames"]
    first = frames[0]
    assert (first["yaw"], first["pitch"], first["roll"], first["mouth"], first["eye_open"]) == (0, 0, 0, 0, 1), first
    assert frames[-1]["yaw"] == 0 and frames[-1]["roll"] == 0, frames[-1]
