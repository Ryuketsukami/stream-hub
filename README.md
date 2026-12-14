# stream-hub

One place to run a stream from character art to posted clips: a camera-driven avatar, one stream sent to Twitch, Kick and YouTube, donation alerts, clips cut from the recording, and posting.

It is five projects in one repo. They share one command, `hub`, one personal data folder, and one record per stream.

## Status

As of 2026-12-12.

| Project | Does | State |
|---|---|---|
| [`live/`](live/README.md) | Sends one stream from OBS to every platform | The relay works and is tested on Windows and Linux with stand-in platforms. OBS control, titles and chat are not built. |
| [`alerts/`](alerts/README.md) | Shows donations on stream and reads them aloud | Rules, overlay, speech and a dev panel work as a playground. Platform connections are not built. |
| [`clips/`](clips/README.md) | Cuts a recording into shorts and long videos | Transcript, moment signals, cut list, approval and renders work. Tested on a short synthetic recording only. |
| [`avatar/`](avatar/README.md) | Turns a picture into a camera-driven avatar | The page server for OBS works. Building a character is a written recipe for an agent. |
| [`publish/`](publish/README.md) | Posts approved clips | Not built. Needs the accounts in [docs/accounts.md](docs/accounts.md). |

## The pipeline

```
character art
     |
  avatar/    a picture in, a tracked avatar out, as a web page OBS can show
     |
  live/      OBS composes screen + avatar + alerts and sends one stream to the relay;
     |       the relay passes it on to Twitch, Kick and YouTube
     |
  alerts/    donations from the platforms become on-screen alerts and speech
     |
  session    one folder per stream: recordings, markers, donations, chat, transcript
     |
  clips/     moments picked from the session, rendered as shorts and long videos
     |
  publish/   each approved clip posted to the platforms it fits
```

Everything after the stream reads one thing, the session folder.

## Start

Needs Python 3.12, [uv](https://docs.astral.sh/uv/), and ffmpeg on PATH.

```
uv sync --all-extras          # without an NVIDIA card: uv sync --extra alerts --extra clips
uv run hub data init
uv run hub doctor
```

Try the donations playground:

```
uv run hub alerts serve
```

and open <http://127.0.0.1:8781/dev>.

Prove the relay on your machine without touching a real platform:

```
uv run hub live relay install
uv run python tests/live/smoke_relay.py
```

## Your data

Everything personal lives in `data/`, which git ignores: settings, secrets, characters, recordings, login tokens. Nothing personal lives anywhere else. To move to a new PC or make a backup, copy that one folder. To keep it on another disk, set `STREAMHUB_DATA` to its path. [data.example/README.md](data.example/README.md) describes what is in it.

Anyone can clone this repo and run their own stream with it. They bring their own `data/`.

## The records

| Record | What it is |
|---|---|
| Character | The source picture, the build settings, and the model built from them |
| Session | One stream: title, platforms, start and end, recording files, markers, donations, chat, transcript |
| Moment | A time range inside a session and the reason it was picked |
| Clip | A moment rendered in one format, with its captions, title and description |
| Post | One clip on one platform, with its state: waiting for approval, scheduled, posted, failed |

## Decisions

Made with the owner on 2026-12-12.

- **What goes on stream.** Anything: a game, code, or the whole desktop. The monitor is 21:9 and every platform wants 16:9. So there are two scenes. In the desktop scene the whole screen is fitted across the picture and the band left below it holds the avatar, the chat and the alerts. In the window scene one app or game fills the picture and the avatar sits in a corner.
- **Avatar.** Keshin2D-Unlimited stays as the engine. A rig is built from one front-facing picture. Sprite sheets cannot be rigged.
- **Language.** English.
- **Relay.** It runs on the streaming PC. Measured upload was about 110 Mbps, and three streams need about 20. Moving it to a server is one setting.
- **One stream for all three platforms.** Kick takes at most 1080p at 60 frames in H.264, so that is what everyone gets. This gives up Twitch's higher resolutions.
- **Clips.** An agent proposes about five shorts and one longer video per stream. The owner approves them for the first three streams. After that they count as approved.
- **Posting.** YouTube and Instagram through their official interfaces. TikTok as a draft in the phone app.
- **Chat.** One combined view for the streamer only, and saved in the session. Not shown on the stream.
- **Replicable.** The owner on a new PC, and other people. Hence the single data folder.

## For agents

Agents working here start with [AGENTS.md](AGENTS.md), which points to the manual at `.claude/skills/stream-hub/SKILL.md`.

Sources for the choices above are in [docs/references.md](docs/references.md).

## Licence

MIT, see [LICENSE](LICENSE). The avatar engine, MediaMTX and ffmpeg are other people's projects under their own licences. This repo fetches them and does not copy them.
