# clips

Turns a stream's recording into vertical shorts (1080x1920) and longer horizontal videos.

An AI coding agent working in this repo is the editor. It chooses the moments. This code gives it what it needs to choose, and renders what it chose.

Install the libraries once: `uv sync --extra clips`. ffmpeg and ffprobe must be on the PATH (`hub doctor` checks).

## The steps in order

Every command works on the latest session. Add `--session <id>` to pick another one.

| Step | Command | Writes |
|---|---|---|
| 1 | `hub clips transcribe` | `transcript.json` |
| 2 | `hub clips signals` | `signals.json` |
| 3 | `hub clips brief` | `clips-brief.md` |
| 4 | The agent editor reads the brief and writes the cut list. Without an agent: `hub clips propose --auto` | `cutlist.json` |
| 5 | `hub clips list` | Nothing. Shows the cut list and every rule it breaks. |
| 6 | `hub clips approve <id>...` or `--all`, `hub clips reject <id>...` | Statuses in `cutlist.json` |
| 7 | `hub clips render` or `hub clips render --all` (every approved clip), or `hub clips render <id>...` | `clips/<id>.mp4`, `clips/<id>.json` |

Run step 1 before step 2. The signals count words per second from the transcript.

## The file contract

All files sit in the session folder, `data/sessions/<id>/`.

### What must be there

| File | What it is |
|---|---|
| `program.mp4` | The full stream picture, 16:9, with the sound. Always needed. |
| `avatar.mp4` | The avatar alone, on the same timeline. Optional. |
| `screen.mp4` | The screen alone, on the same timeline. Optional. |
| `markers.jsonl`, `chat.jsonl`, `events.jsonl` | Written during the stream by `hub.session`. Optional. |

Other file names go in `session.json` under `files`, for example `"files": {"program": "full-stream.mkv"}`.

Markers, chat lines and events carry the time they were written (`at`). Their place in the recording is that time minus the session's `started_at`. So the recording is taken to start when the session starts. An event counts as a donation when its `type` is `donation`.

### What the steps write

| File | What it holds |
|---|---|
| `transcript.json` | `segments`, each with `start`, `end`, `text` and `words`. Each word has `start`, `end` and `word`. Times are seconds. Also the `language`, `model` and `device` used. |
| `signals.json` | `windows`: the stream in 10-second pieces, each with `markers`, `chat_per_second`, `donations`, `loudness_db`, `words_per_second` and `score`. `top`: the indexes of the best windows, best first. |
| `clips-brief.md` | The brief for the agent editor. |
| `cutlist.json` | The cut list: a JSON list of clips. See below. |
| `clips/<id>.mp4` | A rendered clip. H.264 video, AAC sound. |
| `clips/<id>.json` | What the posting step needs: `id`, `session`, `file`, `kind`, `layout`, `title`, `description`, `tags`, `duration`, `source` (`start` and `end` in the recording), `width`, `height`. |
| `clips/<id>.ass` | The captions of a short, kept for checking. |

### The cut list

```json
[
  {
    "id": "short-01",
    "kind": "short",
    "start": 754.2,
    "end": 791.6,
    "title": "The robot throws the coins across the room",
    "description": "First test of the coin sorter. The motor speed was set far too high.",
    "tags": ["robot", "fail"],
    "reason": "Marker 'funny' at 771 s, chat peak, the laugh lands at 785 s.",
    "layout": "stack",
    "status": "proposed"
  }
]
```

The rules. `hub clips list` checks all of them and names the clip and the values that break one.

- `id` is unique and uses only letters, digits, `-` and `_`. It becomes the file name.
- `kind` is `short` or `long`.
- `start` and `end` are seconds in the recording. The end comes after the start. Both lie inside the recording.
- A short is at most 180 seconds.
- A long is at least 180 seconds, unless the whole recording is shorter than that.
- `layout` is `stack` or `pad` for a short and `full` for a long. `stack` needs `avatar.mp4` and `screen.mp4`.
- `status` is `proposed`, `approved`, `rejected` or `rendered`.
- `title` is not empty. `description`, `tags` and `reason` may be left out.

## The scores

Each window gets five signals: markers, chat lines per second, donations, loudness and words per second. Each signal is divided by its largest value in the whole stream, so it runs from 0 to 1. Loudness is compared as amplitude, not as dB. The score is the sum of the five, each times its weight.

The default weights are markers 3, chat 2, donations 2, loudness 1, speech 1. A marker weighs most because it is the streamer's own judgement.

## The layouts

| Layout | For | Size | Needs | Picture |
|---|---|---|---|---|
| `stack` | short | 1080x1920 | `screen.mp4`, `avatar.mp4`, `program.mp4` | The screen fills the top 1080x960. The avatar fills the bottom 1080x960. Each is scaled until it covers its part and cropped from its centre. The captions sit across the seam, centred at 960 pixels from the top. The sound comes from `program.mp4`. |
| `pad` | short | 1080x1920 | `program.mp4` | The full 16:9 picture, 1080x608, in the middle. Behind it is a blurred, enlarged and darkened copy of the same picture that fills the frame. The captions sit below the picture, centred at 1437 pixels from the top. |
| `full` | long | as recorded, 1920x1080 | `program.mp4` | The picture cut to the range. No re-framing, no captions. |

With `stack`, a 16:9 screen loses about 18 percent of its width on each side. Keep what matters near the centre of the screen, or change `stack_screen_share`.

Captions are burned into shorts. Two or three words show at a time, in a bold white font with a black outline, 111 pixels high. The word being spoken is yellow. They are made from the word times in the transcript.

Rendering uses the NVIDIA encoder (`h264_nvenc`) when ffmpeg has it and a small test encode works on this machine. Otherwise it uses `libx264`. A clip keeps the frame rate of the recording.

## How the agent editor works

1. Run steps 1 to 3.
2. Open `clips-brief.md` in the session folder. It says how many shorts and longs to make, shows the cut list format, lists the best windows with their signals, and gives the transcript as one timestamped sentence per line.
3. Choose the moments. The windows show where to look. The transcript decides where a clip starts and ends. For exact word times read `transcript.json`.
4. Write `cutlist.json` in the session folder with every clip as `proposed`.
5. Run `hub clips list`. Fix what it reports until it prints no errors.

`hub clips propose --auto` does the same job without judgement. It takes the best windows, starts each one `lead_seconds` earlier, widens it so no sentence is cut, merges ranges that overlap, and uses the spoken sentence as the title. It never overwrites an existing cut list unless you add `--replace`.

## The approval rule

For the streamer's first streams, nothing is rendered or posted before he says yes. `approve_first_streams` sets how many streams that is. The default is 3.

- A session is counted by its place among all sessions, in the order of their ids. The first three need approval. The fourth does not.
- When approval is needed, `hub clips render` renders only clips with the status `approved`.
- When it is not needed, clips with the status `proposed` count as approved and are rendered too.
- A rejected clip is never rendered.
- After rendering, a clip's status is `rendered`. The posting step may post every rendered clip.

## Settings

These go under `[clips]` in `data/config.toml`. The language comes from `[stream] language`.

| Setting | Default | Meaning |
|---|---|---|
| `shorts_per_stream` | 5 | How many shorts the brief asks for and the automatic proposer makes at most. |
| `long_per_stream` | 1 | The same for longs. |
| `approve_first_streams` | 3 | How many first streams need approval. |
| `short_width`, `short_height` | 1080, 1920 | The size of a short. |
| `whisper_model` | empty | Empty picks by device: `large-v3-turbo` on a graphics card, `small.en` on a processor (`small` when the language is not English). |
| `whisper_device` | `auto` | `auto`, `cuda` or `cpu`. `auto` uses the graphics card when CUDA works and falls back to the processor. |
| `[clips.weights]` | see above | `markers`, `chat`, `donations`, `loudness`, `speech`. |
| `top_windows` | 12 | How many of the best windows the brief shows and the automatic proposer looks at. |
| `lead_seconds` | 10 | How long before its window an automatic short starts. A marker is pressed after the moment. |
| `long_seconds` | 600 | The length of an automatic long. |
| `stack_screen_share` | 0.5 | The part of a stacked short's height that the screen takes. |
| `caption_font` | `Arial` | The caption font. A machine without it uses its closest font. |

The defaults of `shorts_per_stream`, `long_per_stream`, `approve_first_streams`, `short_width` and `short_height` are in `hub/defaults.toml`. The rest are in `clips/settings.py`.

Whisper models are downloaded once to `data/cache/whisper/`.

## Not built yet

- Recording the avatar and the screen separately in OBS. Until then only `program.mp4` exists and shorts use the `pad` layout.
- Chat capture. `chat.jsonl` stays empty, so the chat signal is 0.
- Posting. Nothing reads `clips/<id>.json` yet.
