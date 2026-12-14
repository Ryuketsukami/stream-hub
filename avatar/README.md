# avatar

Shows a character as a camera-driven avatar on a web page. OBS takes that page as a browser source with a transparent background.

Status, checked on 2026-12-13 on Windows and Linux: the launcher is built. On the streaming PC it fetched the engine, served a character from the data folder, and a headless browser recorded the character moving through it. Not proven yet: the webcam and the microphone inside an OBS browser source.

## The parts

- **The engine** is [Keshin2D-Unlimited](https://github.com/sa2kiryo/Keshin2D-Unlimited), MIT licence. It draws a layered model in the browser, tracks the face with MediaPipe and moves the mouth from the microphone. This repo does not copy it. `hub avatar install` clones it at a fixed commit into `data/cache/keshin2d`.
- **A character** is a built model in the data folder: `data/characters/<name>/model/` holds `model.json` and a `parts/` folder. An optional `data/characters/<name>/character.toml` names views.
- **The page server** hands out the engine's files and answers `/models/<name>/` from the character's folder. Personal models never sit inside the engine's clone, so the engine can be deleted and fetched again.

## Commands

```
uv run hub avatar install                      # fetch the engine at the fixed commit
uv run hub avatar add <name> <model folder>    # copy a built model (the folder with model.json) into the data folder
uv run hub avatar characters                   # list characters and their views
uv run hub avatar save <name> [--engine dir] [--work dir]              # gather a rig from the engine into the character's folder
uv run hub avatar restore <name> [--engine dir] [--work dir] [--replace]   # put a saved rig back into the engine
uv run hub avatar url [--character n] [--view v] [--mode camera|mouse|demo] [--background transparent|green|dark|white|room]
uv run hub avatar serve                        # serve the page until Ctrl+C or `hub avatar stop`
uv run hub avatar stop
```

`serve` prints the page address of every character when it starts. It refuses to start when its port is taken. To start it from an agent session with no window, see "Run a server from an agent session" in the skill.

## Settings

`[avatar]` in `data/config.toml`:

| Key | Default | Meaning |
|---|---|---|
| `port` | `8782` | Fixed, because the page keeps its saved tuning per port. |
| `character` | empty | Folder name under `data/characters`. Empty means the only character there is. |
| `view` | `default` | A view from the character's `character.toml`, or the view the model was built with. |
| `mode` | `camera` | `camera` (webcam and microphone), `mouse`, or `demo` (a scripted act). |
| `background` | `transparent` | `green` is for the fallback below. |
| `engine_dir` | empty | Another copy of the engine, for example one that also holds the build tools. |

`data/characters/<name>/character.toml`:

```toml
# Extra page options for every address of this character, in the engine's URL syntax.
page = "yawMax=25"

[views]
bust = "zoom=0.74&cy=930"            # head and shoulders
full = "zoom=0.24&cx=1500&cy=4000"   # whole body
```

`zoom`, `cx` and `cy` are the engine's view size and centre in model coordinates. They differ per model. The engine's README lists every URL option.

## In OBS

1. Start the page server: `uv run hub avatar serve`.
2. Add a browser source. URL: the output of `uv run hub avatar url --view bust`. Width 720, height 960 is a good start for a bust.
3. The webcam and the microphone. OBS's built-in browser cannot show a permission question, so it refuses both unless OBS is started with the option `--use-fake-ui-for-media-stream`. Add it to the OBS shortcut. This is the first thing to test with the streamer at the PC. The engine's author has not tested it either.
4. If the camera still does not work inside OBS: open the address from `hub avatar url --background green` in a normal browser window, capture that window in OBS and key out the green.

Tuning (how far the head turns, mouth size, sway) is done in the engine's own panel: open the address without `ui=0` in a normal browser, adjust, press the engine's "copy URL for OBS" button, and put the options it adds into `page` in `character.toml`.

## Build a character

A character is built from one front-facing picture with the engine's own tool chain. An agent runs it, and it costs generated pictures on a paid plan: 36 to 40 per character so far, about 85 minutes of agent time. `BUILD.md` is the recipe.

## Keep a rig in its own repository

This repo ignores its whole data folder, so no character is ever committed here. A rig still deserves a history: it cost two hours and about forty paid pictures, and a later fix needs the build files. Give each character its own git repository, rooted at the character's folder:

```
data/characters/<name>/            a git repository of its own, private
    model/                         the built model
    character.toml                 the views
    build/chars/                   build settings and prompts (the engine's partsgen/chars/<name>)
    build/work/                    the engine's work folder: every generated picture
```

The two repositories sit one inside the other and neither sees the other's files. This one can be public while the character stays private.

The engine keeps a rig in three places: `models/<name>`, `partsgen/chars/<name>`, and a work folder outside the engine (`%LOCALAPPDATA%\keshin2d_work\<name>` on Windows, `~/keshin2d_work/<name>` elsewhere, or under `KESHIN2D_WORK`). `hub avatar save <name>` copies all three into the character's folder and leaves out what the engine's commands write again (check pictures, the export's own copy, logs). It replaces `model/`, `build/chars/` and `build/work/` and touches nothing else in the folder. `hub avatar restore <name>` copies them back and refuses to overwrite unless you pass `--replace`. Both take the engine from `engine_dir` in the settings unless `--engine` names the copy the character was built in.

```
uv run hub avatar save mira --engine C:\path\to\Keshin2D-Unlimited
git -C data/characters/mira init          # the first time
git -C data/characters/mira add -A
git -C data/characters/mira commit -m "mira, as first built"
git -C data/characters/mira tag v1
```

Add a `.gitattributes` with the one line `* -text`, so git never rewrites line ends in the model's files. Commit before every change to a rig and tag each version the streamer accepts. A rig with its work folder is 200 to 300 MB.

## Record a character through a motion script

`lab/keshin2d_record.mjs` plays a neutral face timeline through the engine as if a webcam were tracking a face, frame by frame, and saves one screenshot per frame. It is how a new character is checked before a stream and how engines were compared. See `lab/README.md`.

```
node avatar/lab/keshin2d_record.mjs data/cache/keshin2d timeline.json frames --model <name> ^
    --map avatar/lab/keshin2d_expressions.json --query "zoom=0.74&cy=930" --base-url http://127.0.0.1:8782
```

It needs Node and Chrome, and it borrows the engine's own headless-Chrome settings (`partsgen/tools/chromeclose.mjs`). Tested on Windows only.

## Decisions

- Keshin2D-Unlimited won a comparison of four free routes on 2026-12-13 (`lab/README.md`). The streamer chose it after watching all four side by side.
- A rig comes from one picture cut into parts that move. Sprite sheets are finished frames and cannot be rigged. They can serve as reference for expressions.
- The engine is fetched, not vendored: it is someone else's project under active change, and a fixed commit keeps a built model and the page that draws it in step.
