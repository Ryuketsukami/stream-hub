"""The motion script every avatar engine plays in a comparison.

    python -m avatar.lab.timeline out.json

One list of frames at 30 per second. Values are neutral, from the viewer's side, and each engine's
adapter scales them to that engine's own range:

    yaw      -1..1   face turns to the viewer's left (-) or right (+)
    pitch    -1..1   looks down (-) or up (+)
    roll     -1..1   head tilts to the viewer's left (-) or right (+)
    gaze_x   -1..1   eyes to the viewer's left (-) or right (+)
    gaze_y   -1..1   eyes down (-) or up (+)
    eye_open  0..1   1 is open, 0 is shut
    mouth     0..1   how far the mouth is open
    expression       neutral, smile, angry, surprised or sad
    section          what this part of the script shows, for the caption
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

FPS = 30
EXPRESSIONS = ("smile", "angry", "surprised", "sad")
# (section, seconds). The order is the order on screen.
SECTIONS = (
    ("rest", 2.0),
    ("turn left and right", 4.0),
    ("nod", 3.0),
    ("tilt", 3.0),
    ("eyes", 3.0),
    ("talking", 4.0),
    *((name, 2.0) for name in EXPRESSIONS),
)
BLINK_SECONDS = 0.2


def _sweep(t: float) -> float:
    """0 to +1 to -1 and back to 0 over t in 0..1, eased."""
    return math.sin(2 * math.pi * t)


def _blink(seconds_into_section: float, at: float) -> float:
    """Eye opening around a blink that starts `at` seconds into the section."""
    phase = (seconds_into_section - at) / BLINK_SECONDS
    return 1.0 if not 0 <= phase <= 1 else abs(math.cos(math.pi * phase))


def frames() -> list[dict]:
    result = []
    for section, seconds in SECTIONS:
        count = round(seconds * FPS)
        for index in range(count):
            t = index / count
            into = index / FPS
            frame = {"yaw": 0.0, "pitch": 0.0, "roll": 0.0, "gaze_x": 0.0, "gaze_y": 0.0,
                     "eye_open": 1.0, "mouth": 0.0, "expression": "neutral", "section": section}  # fmt: skip
            if section == "rest":
                frame["eye_open"] = _blink(into, 1.0)
            elif section == "turn left and right":
                frame["yaw"] = _sweep(t)
            elif section == "nod":
                frame["pitch"] = _sweep(t)
            elif section == "tilt":
                frame["roll"] = _sweep(t)
            elif section == "eyes":
                frame["gaze_x"] = math.sin(2 * math.pi * t)
                frame["gaze_y"] = math.sin(4 * math.pi * t) * 0.8
                frame["eye_open"] = _blink(into, 1.5)
            elif section == "talking":
                # Syllables at about five per second, louder in the middle, with a little head movement.
                syllable = abs(math.sin(math.pi * 5 * into))
                frame["mouth"] = syllable * (0.35 + 0.65 * math.sin(math.pi * t))
                frame["yaw"] = 0.2 * math.sin(2 * math.pi * t)
                frame["pitch"] = 0.1 * math.sin(4 * math.pi * t)
                frame["eye_open"] = _blink(into, 2.2)
            else:
                # Ease into the expression over the first quarter second and hold it.
                frame["expression"] = section
                frame["mouth"] = {"surprised": 0.7, "smile": 0.25}.get(section, 0.0) * min(1.0, into / 0.25)
            result.append({key: round(value, 4) if isinstance(value, float) else value for key, value in frame.items()})
    return result


def timeline() -> dict:
    made = frames()
    return {"fps": FPS, "seconds": len(made) / FPS, "expressions": list(EXPRESSIONS), "frames": made}


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m avatar.lab.timeline <out.json>", file=sys.stderr)
        return 2
    made = timeline()
    Path(argv[0]).write_text(json.dumps(made) + "\n", encoding="utf-8")
    print(f"{argv[0]}: {len(made['frames'])} frames, {made['seconds']:.2f} s at {FPS} per second")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
