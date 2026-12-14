# avatar/lab

Compares avatar engines on one character. Every engine plays the same motion script, each is recorded, and the recordings are put side by side.

## The motion script

```
uv run python -m avatar.lab.timeline timeline.json
```

Writes 810 frames at 30 per second (27 seconds): rest with a blink, turn left and right, nod, tilt, eyes, talking, then smile, angry, surprised and sad. Values are neutral (-1 to 1, or 0 to 1) and seen from the viewer's side. Each engine needs a small adapter that scales them to its own parameters and plays them frame by frame, not in real time.

## A reel of every expression

```
uv run python -m avatar.lab.reel reel.json "怒り=angry" "むぅ=pout"
```

With `--gestures` the names are gestures instead (`hub avatar gestures`): each section holds a still face and fires one gesture, for the Keshin2D recorder run through `hub avatar serve`.

The motion script shows four expressions every engine has. A finished model has more, under the engine's own names. The reel holds each one for a few seconds while the head sways, with the caption you give it. The Keshin2D adapter plays it like any other timeline.

## The side-by-side video

```
uv run python -m avatar.lab.compose side.mp4 --timeline timeline.json \
    "Engine A=a.mp4" "Engine B=b.mp4"
```

Each input is a 720x960 recording of the whole script. The output is 1920 pixels wide, with each engine's name under its panel and the current section of the script as a caption.

## What was compared on 2026-12-13

One full-body picture of a character went through four routes on the streaming PC. Times are agent working time. Pictures are images generated on a paid plan.

| Route | Time | Pictures | Result |
|---|---|---|---|
| [Keshin2D-Unlimited](https://github.com/sa2kiryo/Keshin2D-Unlimited) | about 85 minutes | 36 | Full body, redrawn clean, 12 expressions, the largest head movement. Loses the lighting of the source picture. |
| [Mesh Avatar Studio](https://github.com/shinshin86/mesh-avatar-studio) | 26 minutes | 11 | Keeps the source pixels and lighting. Small head movement. Drawn eyes for expressions can break the style. |
| [See-through](https://github.com/shitagaki-lab/see-through) + [Catchlight](https://github.com/hyperlogue/catchlight) | 8 + 19 minutes | 3 | Layers split on the local graphics card. Head turns hold together. Expressions barely read. |
| See-through + [PSD2Live](https://github.com/tsunehimatoi/psd2live) | 8 + 18 minutes | 0 to 1 | A real Live2D model file. One mouth shape, weak expressions. |

See-through needs about 15 GB of graphics memory for a run and 28 GB of disk.

The streamer watched the four side by side and chose Keshin2D-Unlimited. The other engines' installs were removed from the streaming PC; their outputs and notes are still under `data/avatar-lab/` there.

## The Keshin2D adapter

`keshin2d_record.mjs` is the adapter for the chosen engine, and `keshin2d_expressions.json` maps the script's expression labels to the engine's expression names. It answers the engine's face tracker with values from the script, steps the page on a virtual clock and saves one screenshot per frame, so frame N of the recording shows frame N of the script.

```
node avatar/lab/keshin2d_record.mjs <engine folder> timeline.json frames --model <name> --map avatar/lab/keshin2d_expressions.json
ffmpeg -framerate 30 -i frames/f%05d.jpg -c:v libx264 -pix_fmt yuv420p -crf 18 out.mp4
```

With `--base-url http://127.0.0.1:8782` it records from a running `hub avatar serve` instead of starting the engine's own server. `--keep 30,90,150` saves only those frames, for a quick contact sheet.
