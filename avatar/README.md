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
uv run hub avatar gestures [--character n]     # list the gestures the character can play
uv run hub avatar gesture <name>               # play one on every open avatar page
uv run hub avatar keys                         # list the keys that play gestures while the server runs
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
| `language` | `en` | The engine writes its panel and messages in Japanese. With `en` the page server adds a script that shows them in English (`addon/english.json`); `ja` leaves the page as it is. |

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

A character adds English for its own texts (its expressions, the labels of its swinging parts) under `[english]` in its `character.toml`, as `"日本語" = "English"`. The script only changes the text a person reads; the names the engine works with stay as they are.

Tuning (how far the head turns, mouth size, sway) is done in the engine's own panel: open the address without `ui=0` in a normal browser, adjust, press the engine's "copy URL for OBS" button, and put the options it adds into `page` in `character.toml`.

## Build a character

A character is built from one front-facing picture with the engine's own tool chain. An agent runs it, and it costs generated pictures on a paid plan: 36 to 40 per character so far, about 85 minutes of agent time. `BUILD.md` is the recipe.

## Gestures

The engine tracks a face: head, eyes, brows and mouth. The body follows the head. It has no hand tracking, and its arms hang and swing. A gesture is a short scripted move played on top of the tracking, fired by a command while the stream runs:

```
uv run hub avatar gestures        # nod, shake, tilt, bounce, sway, laugh, and the character's own
uv run hub avatar gesture nod
```

`gesture` sends the name to the running page server, and every open avatar page plays it within a fifth of a second. A button that can only open an address can use `http://127.0.0.1:8782/hub/gesture?name=nod`. The server refuses that address when a web page on another site asks for it.

### Keys

An OBS browser source gets no key presses, so the keys cannot live in the avatar page. On Windows the page server takes them as global hotkeys: they work while OBS, a game or an editor has the focus. Name them in `data/config.toml`:

```toml
[avatar.keys]
"ctrl+alt+w" = "wave"
"ctrl+numpad1" = "nod"
"ctrl+numpad2" = "laugh"
```

A key is zero or more of `ctrl`, `alt`, `shift`, `win`, then a letter, a digit, `f1` to `f24`, `numpad0` to `numpad9`, or `numpadadd`, `numpadsubtract`, `numpadmultiply`, `numpaddivide`, `numpaddecimal`. `hub avatar serve` prints the keys it took and names any that another program already holds. `hub avatar keys` lists the bindings without starting anything. A wrong key name stops the server from starting.

Two things to know. A key with no modifier, such as a bare `numpad1`, works, but Windows then keeps that key from every other program for as long as the server runs: it plays the gesture and types nothing. And hotkeys belong to the desktop session of the process that takes them, so start the server in the session you sit in. A server started by a scheduled task in another session, or over SSH, takes the keys and never hears them.

### What a gesture is made of

Six gestures come built in and need nothing from the model: `nod`, `shake`, `tilt`, `bounce`, `sway`, `laugh`. A character adds its own in `character.toml`. A gesture is a length in seconds and a list of moves that run together. `start` and `end` (seconds) limit a move to a part of the gesture.

| Move | Options | What it does |
|---|---|---|
| `nod` | `degrees`, `times` | The head dips and comes back. The body follows as it does for a real nod. |
| `shake` | `degrees`, `times` | The head turns left and right. |
| `tilt` | `degrees`, `times` | The head tilts and returns. With `times` it tilts to one side, then the other. |
| `look` | `yaw`, `pitch` | The head turns to a direction, holds, and returns. |
| `still` | `yaw`, `pitch`, `roll` | The head goes to that one pose and stays there for the move's span, whatever the camera sees. For a pose that must sit on the head, such as a hand on the face. |
| `brows` | `amount` | How much the brows show through the hair, 0 to 1, eased in and out. The engine draws the brows a second time above every layer, so a hand in front of the face needs `amount = 0`. |
| `lean` | `amount`, `times` | The body leans to one side, then the other. |
| `bounce` | `pixels`, `times` | The whole body sinks and comes back. In a whole-body model the knees bend. |
| `shrug` | `pixels`, `times` | The shoulders lift. |
| `show` | `layers` | Layers of the model that are hidden otherwise are drawn, with a short cross-fade. |
| `hide` | `layers` | Layers are not drawn, with the same cross-fade. |
| `swing` | `part`, `degrees`, `times`, `offset` | A swinging part of the model (its `id` in `model.json`) turns back and forth around `offset`. |
| `face` | `expression` | The engine's expression of that name is on for the move's span, then the earlier one comes back. The name is the engine's own, as the expression buttons show it. |

`show`, `hide` and `swing` make an arm gesture as a pose swap: a second drawing of an arm, raised, is in the model as layers with `"hidden": true`. The gesture shows it, hides the hanging arm, and turns the hand at the wrist:

```toml
[gestures.wave]
about = "a small wave"
seconds = 2.6
moves = [
    { move = "show", layers = ["raised arm", "raised hand"] },
    { move = "hide", layers = ["upper arm", "forearm"] },
    { move = "swing", part = "waveHand", degrees = 14, times = 4, start = 0.3, end = 2.3 },
]
```

It is a fixed pose that plays, not the streamer's real hand. Each pose is one more drawing in the rig.

How it reaches the engine: the page server adds `addon/gestures.js` to the engine's page and changes four lines of the engine's scripts as it serves them (`gestures.py`, `PATCHES`), so the engine calls the add-on once per frame. Nothing in the engine's folder is changed. The lines belong to the engine's fixed commit. `hub avatar gestures` ends with how many of the four it found; a line that is missing is left alone, and the gestures that need it do nothing.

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

A timeline frame with `"gesture": "<name>"` fires that gesture as the frame starts. That needs `--base-url` with `hub avatar serve` running, because the gestures belong to the page server. `python -m avatar.lab.reel out.json --gestures nod wave` writes a timeline that plays one gesture after the other on a still face.

## Decisions

- Keshin2D-Unlimited won a comparison of four free routes on 2026-12-13 (`lab/README.md`). The streamer chose it after watching all four side by side.
- A rig comes from one picture cut into parts that move. Sprite sheets are finished frames and cannot be rigged. They can serve as reference for expressions.
- The engine is fetched, not vendored: it is someone else's project under active change, and a fixed commit keeps a built model and the page that draws it in step.
