---
name: stream-hub
description: Operator's manual for the stream-hub repo. What is built and what is not across its five projects (avatar, live, alerts, clips, publish), the `hub` commands, where personal data and secrets live, and the step-by-step procedures for setting up a machine, running the relay to Twitch, Kick and YouTube, testing donation alerts and speech, and cutting a stream into shorts and long videos. Use at the start of ANY task in this repo, including questions about going live, OBS, stream keys, donations, text to speech, overlays, clips, captions, uploads, the avatar, settings, secrets or tests. Read it before running or changing anything here.
---

# stream-hub

One streamer, one PC, one command (`hub`). Five projects share a personal data folder and one record per stream, the session folder. Each project has a `README.md` with the detail. This file is the map and the procedures.

## Status

Checked on 2026-12-13. "Proven" means it ran for real, on Linux and on Windows.

| Project | Built and proven | Not built yet |
|---|---|---|
| `hub` | Data folder, settings, secrets, sessions, markers, `hub doctor` | Export of the data folder |
| `live` | The relay: one stream in, one copy out per platform, each watched and restarted alone. Stop command. | OBS scenes from files, starting and stopping OBS, title and category on each platform, saving chat. Never sent to a real platform yet. |
| `alerts` | Donation record, rules and tiers, queue, overlay with four effects, speech with the Windows voice, dev panel | Connections to Twitch, YouTube and Kick. Everything so far is fired by hand. Never shown inside OBS yet. |
| `clips` | Transcript with word times, moment signals, brief for the agent editor, cut list, approval, renders (`stack`, `pad`, `full`) with captions | Recording avatar and screen separately in OBS. Only tested on a 28-second recording. |
| `avatar` | Fetching the engine at a fixed commit, characters in the data folder, the page server for OBS with a stop command, a frame-exact recorder for checking a character, `save` and `restore` to keep a rig with its build files in its own repository, gestures fired by a command or a global hotkey (six built in, a character's own as pose swaps and faces), the engine's page in English | The build recipe as commands (it is a written recipe for an agent, `avatar/BUILD.md`). Webcam and microphone inside an OBS browser source are untested. |
| `publish` | Nothing | Everything |

If a command you want is not in this file or in a project README, it does not exist. Say so. Do not invent it.

## Rules

1. **Personal data lives in the data folder only**: `data/`, or the folder `STREAMHUB_DATA` names. Git ignores it. Shipped defaults live in the code (`hub/defaults.toml`, `alerts/default_rules.toml`); the person's overrides live in the data folder.
2. **Secrets by name.** `hub.config.Secrets().get("TWITCH_STREAM_KEY")`. Never print, log or commit a value. `hub doctor` and `hub live targets` report names only, and so must you.
3. **No visible windows on Windows.** Child processes get `creationflags=0x08000000`. To start a server from an agent session use `Start-Process -WindowStyle Hidden .venv\Scripts\python.exe -m hub.cli ...`. OBS is a window the streamer opens. Never `.venv\Scripts\pythonw.exe`: in a uv environment it is a launcher that starts `python.exe`, which opens a console window.
4. **Bind to 127.0.0.1.** The relay has no password and the alerts server trusts its caller. Neither may listen on a public address.
5. **Nothing public without approval** while the session is one of the first three (`[clips] approve_first_streams`).
6. **Tests never contact a real platform.** Stand-ins only.
7. **Donation text is untrusted.** It reaches the overlay as text, never as HTML.
8. **Docs in plain words**: short sentences, sentence-case headings, no em dashes.

## Set up a machine

Needs: Python 3.12 (uv fetches it), [uv](https://docs.astral.sh/uv/), ffmpeg and ffprobe on PATH.

```
uv sync --all-extras          # on a machine without an NVIDIA card: uv sync --extra alerts --extra clips
uv run hub data init          # creates data/ from data.example, never overwrites
uv run hub doctor             # one line per check; exit 1 only when something every project needs is missing
uv run hub live relay install # downloads MediaMTX into data/cache/bin, checks its SHA-256
uv run hub avatar install     # clones the avatar engine at a fixed commit into data/cache/keshin2d
```

Then fill `data/secrets.env`. `docs/accounts.md` lists every account and key and where each comes from.

## Settings

`data/config.toml` overrides `hub/defaults.toml`. The defaults that matter:

- `[stream]`: 1920x1080, 60 frames, 6000 kbps video, platforms `twitch`, `kick`, `youtube`, language `en`. Kick caps the shared picture at 1080p60 H.264.
- `[relay]`: `127.0.0.1:1935`, path `live`.
- `[alerts]`: `127.0.0.1:8781`.
- `[avatar]`: `127.0.0.1:8782`, mode `camera`, transparent background, the only character in `data/characters` unless `character` names one.
- `[clips]`: 5 shorts and 1 long video per stream, shorts 1080x1920, approval for the first 3 streams.

## Procedures

### Run a server from an agent session

`hub alerts serve`, `hub avatar serve` and `hub live relay up` run until stopped. From an agent session start them in the background and stop them with their own commands. Never end them by process name.

```
# Linux and macOS
nohup uv run hub alerts serve > /dev/null 2>&1 &

# Windows (PowerShell), no window
Start-Process -WindowStyle Hidden .venv\Scripts\python.exe -ArgumentList '-m','hub.cli','alerts','serve'
```

The relay starts the same way with `'-m','hub.cli','live','relay','up'` and the avatar page with `'-m','hub.cli','avatar','serve'`. Watch the relay with `uv run hub live relay status`. Stop with `uv run hub alerts stop`, `uv run hub avatar stop` and `uv run hub live relay down`.

### Go live today, by hand

OBS control is not built, so the streamer drives OBS and the agent drives the rest. This sequence has never run against a real platform: the first stream is the test. For a first try, set `platforms = ["youtube"]` under `[stream]` in `data/config.toml` and make the YouTube broadcast private.

1. Once: stream keys in `data/secrets.env` (see `docs/accounts.md`). `uv run hub live targets` must say `configured` for each platform wanted.
2. Agent: `uv run hub session new "<title>"`, then start the relay and the alerts server in the background.
3. Streamer, in OBS: Stream settings as in "The relay" below; a Browser source for the alerts overlay; set the title and category on each platform's own page; then Start Recording and Start Streaming.
4. During the stream: `uv run hub session mark "<what happened>"` when the streamer calls a moment; `uv run hub live relay status` to see each platform.
5. After: the streamer stops streaming and recording in OBS. Agent: `uv run hub live relay down`, `uv run hub alerts stop`, copy the recording into the session folder as `program.mp4`, then the clips procedure.

### Sessions and markers

```
uv run hub session new "Title of the stream"   # prints the session id, creates data/sessions/<id>/
uv run hub session mark "funny bit"            # adds a marker to the latest session
uv run hub session list
```

Clips place a marker in the recording by its time minus the session's start, so start the session when the recording starts.

### The relay

```
uv run hub live targets        # which platforms are enabled and have a key
uv run hub live relay up       # runs until Ctrl+C; prints one line per state change
uv run hub live relay status   # table: platform, state, since, restarts, last error
uv run hub live relay down     # from another terminal: stops it cleanly
```

In OBS: Settings, Stream, Service "Custom", Server `rtmp://127.0.0.1:1935`, Stream Key `live`. Output: H.264, 6000 kbps CBR, keyframe every 2 seconds.

States: `waiting` (no stream from OBS), `up`, `retrying` (that platform dropped; only its forwarder restarts, after 1, 2, 5, 10, then 30 seconds), `stopped`. A platform without a key is skipped, not an error.

Prove it on this machine without touching a real platform:

```
uv run python tests/live/smoke_relay.py
```

It feeds three stand-in platforms, drops one, brings it back, and stops everything. Expect `PASSED` in about a minute.

### Donations playground

```
uv run hub alerts serve        # overlay and dev panel on 127.0.0.1:8781, runs until stopped
uv run hub alerts test --usd 5 --user sam --message "hi"   # needs the server running
uv run hub alerts rules        # the rules in effect
uv run hub alerts stop         # from another terminal: stops the server
```

`hub alerts test` prints the decision, for example `speech: read aloud`. That is what the rules decided. Sound is only heard when a speech engine made the audio and an overlay page is open to play it. `GET /api/state` shows both (`audio`, `overlays`).

- Dev panel: `http://127.0.0.1:8781/dev`. Fire test donations, one click per tier, skip, clear, pause, live preview.
- Overlay for OBS: Browser source, URL `http://127.0.0.1:8781/overlay`, 1920x1080.
- Rules: copy is at `data/alerts/rules.toml`. Tiers by dollar value choose the effect (`banner`, `confetti`, `shake`, `spotlight`). Speech has a minimum value, a length limit, blocked words and a per-person cooldown. A saved change applies to the next donation.
- Speech engine `auto`: the Windows built-in voice on Windows, `espeak-ng` where installed, else the browser's own voice in the overlay.
- When a session exists, every donation is added to its `events.jsonl`, and clips counts it as a signal.

### The avatar

```
uv run hub avatar install                    # once per machine
uv run hub avatar add mira path/to/models/mira   # a built model: the folder that holds model.json
uv run hub avatar characters
uv run hub avatar save mira --engine path/to/engine   # model, build settings and work folder into data/characters/mira
uv run hub avatar serve                      # page server on 127.0.0.1:8782, runs until stopped
uv run hub avatar url --view bust            # the address for an OBS browser source
uv run hub avatar gestures                   # what the character can play: nod, shake, tilt, bounce, sway, laugh, and its own
uv run hub avatar gesture nod                # play it on every open avatar page (the server must be running)
uv run hub avatar keys                       # the keys that play gestures: [avatar.keys] in data/config.toml, Windows only
uv run hub avatar stop
```

- A character lives in `data/characters/<name>/`: `model/` (the built model) and an optional `character.toml` with named views (`[views] bust = "zoom=0.74&cy=930"`) and extra page options (`page = "..."`).
- A character's folder can be a git repository of its own, private, with the model and the build files (`build/chars/`, `build/work/`). This repo ignores `data/`, so the two never mix. `hub avatar save` fills it from the engine, `hub avatar restore` puts it back for a fix. Commit there before you change a rig, and tag what the streamer accepts. Never copy a character's pictures, parts or prompts into this repo, not even as a test file or an example.
- In OBS: browser source with the address from `hub avatar url`. For the webcam and microphone inside that source, OBS must be started with `--use-fake-ui-for-media-stream`. That is untested. The fallback is `--background green` in a normal browser window, captured and keyed.
- Building a character from a picture is a long agent job that spends generated pictures on a paid plan (36 to 40 so far). Follow `avatar/BUILD.md`. Ask the streamer before you start one. Settle the design with him first, then run one build, not several at once.
- How far the head turns, nods and tilts is a number (`tune` in `model.json`, or `&downMax=14` in the page address to try one). Try the number before you redraw anything.
- The engine tracks the face only: head, eyes, brows, mouth. The body follows the head, and arms hang and swing. Arms and hands cannot be tracked. A gesture is a short scripted move fired by `hub avatar gesture <name>` (or the address `/hub/gesture?name=<name>` on the page server), because OBS passes no key presses to the page. On Windows `hub avatar serve` also takes the keys under `[avatar.keys]` as global hotkeys; they only work when the server runs in the streamer's own desktop session, so an agent over SSH cannot test a real key press. An arm gesture is a pose swap: a second arm drawing in the model as hidden layers, described under `[gestures.<name>]` in the character's `character.toml` (`avatar/README.md`, "Gestures"). The page server patches four lines of the engine as it serves them; never edit the engine's folder for this. A character shown whole needs the full-body steps in `avatar/BUILD.md`, or its hands and feet stand still while the shoulders move.
- To see a character move without a camera: `avatar/lab/keshin2d_record.mjs` (see `avatar/README.md`).

### After a stream: clips

The session folder must hold `program.mp4` (the full 16:9 picture with sound). `avatar.mp4` and `screen.mp4`, recorded separately on the same timeline, are optional and make the better short.

```
uv run hub clips transcribe    # transcript.json; graphics card when it works, else processor
uv run hub clips signals       # signals.json; run after transcribe
uv run hub clips brief         # clips-brief.md for the editor
```

You are the editor. Read `data/sessions/<id>/clips-brief.md`: it holds the format, the top windows with their signals, and the transcript with times. Write `cutlist.json` in the same folder. Choose moments that stand alone, start on a sentence, and end on the payoff. Then:

```
uv run hub clips list                      # shows the cut list and every rule it breaks; fix until clean
uv run hub clips approve <id>... | --all   # only after the streamer said yes, while approval is required
uv run hub clips render                    # clips/<id>.mp4 and clips/<id>.json per approved clip
```

Without an editor: `uv run hub clips propose --auto` writes a cut list from the signals alone. It is a fallback, not a substitute for judgment.

Layouts: `stack` (screen on top, avatar below; needs both separate recordings), `pad` (the 16:9 picture over a blurred copy of itself), `full` (16:9, for long videos). A short is at most 180 seconds. A long is at least 180 seconds.

Show the streamer the rendered files and wait for a yes before anything is posted. Posting is not built.

## Tests

```
uv run pytest -m "not slow and not integration and not e2e"   # fast, about 20 seconds
uv run pytest -m slow            # real transcription and renders
uv run pytest -m integration     # the real relay; Linux only
uv run pytest -m e2e             # the overlay and dev panel in a headless browser; first run: uv run playwright install chromium
uv run python tests/live/smoke_relay.py   # the real relay on Windows or Linux
```

Write tests to find bugs. One message per kind of failure, with the actual values. Every test has a timeout.

## Decisions already made

- The avatar engine is [Keshin2D-Unlimited](https://github.com/sa2kiryo/Keshin2D-Unlimited). A rig is built from one front-facing picture, not from sprite sheets.
- OBS composes and encodes. This repo controls it and never replaces it.
- Two scenes are planned: the whole desktop fitted across the 16:9 picture with the avatar, chat and alerts in the band below it; and one app or game filling the picture with the avatar in a corner.
- The relay runs on the streaming PC. Moving it to another machine is one setting, `[relay] host`.
- TikTok gets drafts in the phone app, not automatic posts. YouTube and Instagram can post through their official interfaces.
- English only for transcripts and captions.

The reasons and sources are in `README.md` and `docs/references.md`.

## When you change something

1. Change the code and its tests in the same commit.
2. Update the project's `README.md` and the status table above.
3. Run the fast suite, plus the slow, integration or e2e suite your change touches.
4. If you added a secret, add its name to `data.example/secrets.env.example`, `hub/doctor.py` and `docs/accounts.md`.
