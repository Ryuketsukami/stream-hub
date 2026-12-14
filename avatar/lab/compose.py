"""Put several recordings of the same motion script side by side, with names and a caption.

    python -m avatar.lab.compose out.mp4 --timeline timeline.json --title "..." \\
        "Engine A=a.mp4" "Engine B=b.mp4" ...

Every input must be a recording of the same timeline (same frame count and rate). The output is one
H.264 video 1920 wide and as tall as its content: one panel per input, the engine's name under it,
and the name of the section of the script being played under everything.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

WIDTH = 1920
PANEL_ASPECT = (3, 4)  # recordings are 720x960
BACKGROUND = "0x16181d"
FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)


def sections(timeline: dict) -> list[tuple[str, float, float]]:
    """(name, start, end) in seconds for each run of frames that share a section."""
    found: list[tuple[str, float, float]] = []
    fps = timeline["fps"]
    for index, frame in enumerate(timeline["frames"]):
        if found and found[-1][0] == frame["section"]:
            found[-1] = (frame["section"], found[-1][1], (index + 1) / fps)
        else:
            found.append((frame["section"], index / fps, (index + 1) / fps))
    return found


def _text(value: str) -> str:
    """Escape a string for ffmpeg's drawtext."""
    return value.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019").replace("%", "\\%")


def _font(path: str) -> str:
    # A Windows drive letter's colon would end the option, so it is escaped.
    return path.replace("\\", "/").replace(":", "\\:")


def layout(count: int) -> dict[str, int]:
    """Sizes in pixels for `count` panels in one row. Every size is even, as H.264 needs."""
    margin, gap, top = 32, 16, 100
    panel_width = (WIDTH - 2 * margin - gap * (count - 1)) // count
    panel_width -= panel_width % 2
    panel_height = panel_width * PANEL_ASPECT[1] // PANEL_ASPECT[0]
    panel_height -= panel_height % 2
    height = top + panel_height + 70 + 110
    return {"margin": margin, "gap": gap, "top": top, "panel_width": panel_width, "panel_height": panel_height,
            "height": height + height % 2}  # fmt: skip


def filter_graph(labels: list[str], timeline: dict, title: str, font: str) -> str:
    count = len(labels)
    sizes = layout(count)
    margin, gap, top = sizes["margin"], sizes["gap"], sizes["top"]
    panel_width, panel_height, HEIGHT = sizes["panel_width"], sizes["panel_height"], sizes["height"]
    font = _font(font)
    steps = [f"color=c={BACKGROUND}:s={WIDTH}x{HEIGHT}:r={timeline['fps']}[canvas]"]
    previous = "canvas"
    for index in range(count):
        x = margin + index * (panel_width + gap)
        steps.append(
            f"[{index}:v]scale={panel_width}:{panel_height}:force_original_aspect_ratio=decrease,"
            f"pad={panel_width}:{panel_height}:(ow-iw)/2:(oh-ih)/2:color={BACKGROUND},setsar=1[p{index}]"
        )
        steps.append(f"[{previous}][p{index}]overlay={x}:{top}:shortest=1[o{index}]")
        previous = f"o{index}"
    draws = [f"drawtext=fontfile='{font}':text='{_text(title)}':fontcolor=white:fontsize=40:x=(w-text_w)/2:y=30"]
    for index, label in enumerate(labels):
        centre = margin + index * (panel_width + gap) + panel_width // 2
        # A bold letter is about 0.62 of the font size wide. Shrink long names so they stay under their panel.
        size = min(30, int((panel_width - 8) / (0.62 * max(len(label), 1))))
        draws.append(
            f"drawtext=fontfile='{font}':text='{_text(label)}':fontcolor=0xffc174:fontsize={size}:"
            f"x={centre}-text_w/2:y={top + panel_height + 18}"
        )
    for name, start, end in sections(timeline):
        draws.append(
            f"drawtext=fontfile='{font}':text='{_text(name)}':fontcolor=white:fontsize=54:"
            f"x=(w-text_w)/2:y={HEIGHT - 96}:enable='between(t,{start:.3f},{end - 0.001:.3f})'"
        )
    steps.append(f"[{previous}]{','.join(draws)},format=yuv420p[out]")
    return ";".join(steps)


def compose(out: Path, inputs: list[tuple[str, Path]], timeline: dict, title: str, font: str | None = None) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is not on PATH")
    font = font or next((path for path in FONTS if Path(path).exists()), None)
    if font is None:
        raise RuntimeError("no bold font found; pass --font with the path of a .ttf file")
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    for _, path in inputs:
        if not path.exists():
            raise FileNotFoundError(f"no recording at {path}")
        command += ["-i", str(path)]
    graph = filter_graph([label for label, _ in inputs], timeline, title, font)
    command += ["-filter_complex", graph, "-map", "[out]", "-c:v", "libx264", "-crf", "20", "-preset", "medium",
                "-r", str(timeline["fps"]), "-movflags", "+faststart", str(out)]  # fmt: skip
    done = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          creationflags=0x08000000 if os.name == "nt" else 0)  # fmt: skip
    if done.returncode != 0:
        raise RuntimeError(f"ffmpeg failed with code {done.returncode}: {done.stderr.strip()[-800:]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m avatar.lab.compose", description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("inputs", nargs="+", metavar="NAME=VIDEO")
    parser.add_argument("--timeline", type=Path, required=True)
    parser.add_argument("--title", default="Same motion script, one engine per panel")
    parser.add_argument("--font")
    args = parser.parse_args(argv)
    pairs = []
    for item in args.inputs:
        name, separator, path = item.partition("=")
        if not separator or not name or not path:
            parser.error(f"{item!r} is not NAME=VIDEO")
        pairs.append((name, Path(path)))
    try:
        compose(args.out, pairs, json.loads(args.timeline.read_text(encoding="utf-8")), args.title, args.font)
    except (RuntimeError, FileNotFoundError) as problem:
        print(problem, file=sys.stderr)
        return 1
    print(f"{args.out}: {len(pairs)} panels")
    return 0


if __name__ == "__main__":
    sys.exit(main())
