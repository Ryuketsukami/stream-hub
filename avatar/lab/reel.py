"""A reel of every expression a model offers, as a timeline the recorders can play.

    python -m avatar.lab.reel out.json "engine name=caption" ["engine name=caption" ...] [--seconds 2.5]
    python -m avatar.lab.reel out.json --gestures "gesture=caption" ["gesture=caption" ...] [--seconds 3.5]

The comparison script in `timeline.py` shows four neutral expression labels, which is what every
engine has. A finished model has more, under the engine's own names. Here each one is held for a
few seconds while the head sways a little, so the eyes, brows and mouth of the expression can be
judged in motion. The engine name goes into `expression` as it is (the Keshin2D recorder passes a
name it does not know straight to the engine); the caption is the section name shown under the video.

With `--gestures` the names are gestures (`hub avatar gestures`). Each section holds a still, neutral
face and fires its gesture a little after the section starts, so the gesture is the only thing that moves.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from .timeline import FPS

EASE_SECONDS = 0.25
GESTURE_AT = 0.4


def reel(expressions: list[tuple[str, str]], seconds: float = 2.5) -> dict:
    """One section per (engine name, caption): the expression held, the head swaying once left and right."""
    if not expressions:
        raise ValueError("a reel needs at least one expression")
    count = round(seconds * FPS)
    frames = []
    for name, caption in expressions:
        for index in range(count):
            t = index / count
            frames.append({
                "yaw": round(0.3 * math.sin(2 * math.pi * t), 4), "pitch": round(0.1 * math.sin(4 * math.pi * t), 4), "roll": 0.0,
                "gaze_x": 0.0, "gaze_y": 0.0, "eye_open": 1.0, "mouth": 0.0, "expression": name, "section": caption,
            })  # fmt: skip
    return {"fps": FPS, "seconds": len(frames) / FPS, "expressions": [name for name, _ in expressions], "frames": frames}


def gesture_reel(gestures: list[tuple[str, str]], seconds: float = 3.5) -> dict:
    """One section per (gesture, caption): a still neutral face, the gesture fired after `GESTURE_AT` seconds."""
    if not gestures:
        raise ValueError("a reel needs at least one gesture")
    count, fire_at = round(seconds * FPS), round(GESTURE_AT * FPS)
    if fire_at >= count:
        raise ValueError(f"a section of {seconds} s is too short to fire a gesture at {GESTURE_AT} s")
    frames = []
    for name, caption in gestures:
        for index in range(count):
            frame = {"yaw": 0.0, "pitch": 0.0, "roll": 0.0, "gaze_x": 0.0, "gaze_y": 0.0, "eye_open": 1.0, "mouth": 0.0, "expression": "neutral", "section": caption}  # fmt: skip
            if index == fire_at:
                frame["gesture"] = name
            frames.append(frame)
    return {"fps": FPS, "seconds": len(frames) / FPS, "expressions": ["neutral"], "gestures": [name for name, _ in gestures], "frames": frames}


def parse(pairs: list[str]) -> list[tuple[str, str]]:
    """`name=caption` strings; a bare name is its own caption."""
    parsed = []
    for pair in pairs:
        name, _, caption = pair.partition("=")
        if not name.strip():
            raise ValueError(f"expected `engine name=caption`, got {pair!r}")
        parsed.append((name.strip(), caption.strip() or name.strip()))
    return parsed


def main(argv: list[str]) -> int:
    as_gestures = "--gestures" in argv
    argv = [argument for argument in argv if argument != "--gestures"]
    seconds = 3.5 if as_gestures else 2.5
    if "--seconds" in argv:
        at = argv.index("--seconds")
        seconds = float(argv[at + 1])
        argv = argv[:at] + argv[at + 2:]
    if len(argv) < 2:
        print('usage: python -m avatar.lab.reel <out.json> [--gestures] "name=caption" ... [--seconds 2.5]', file=sys.stderr)
        return 2
    try:
        made = gesture_reel(parse(argv[1:]), seconds) if as_gestures else reel(parse(argv[1:]), seconds)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    Path(argv[0]).write_text(json.dumps(made, ensure_ascii=False) + "\n", encoding="utf-8")
    what = f"{len(made['gestures'])} gestures" if as_gestures else f"{len(made['expressions'])} expressions"
    print(f"{argv[0]}: {what}, {len(made['frames'])} frames, {made['seconds']:.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
