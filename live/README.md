# live

This folder holds the relay. OBS sends one stream to it, and it passes that stream on to Twitch, Kick and YouTube. Your PC uploads once.

## How it works

```
OBS  --one stream-->  MediaMTX  --ffmpeg-->  Twitch
                      (the relay) --ffmpeg-->  Kick
                                  --ffmpeg-->  YouTube
```

- [MediaMTX](https://github.com/bluenviron/mediamtx) (MIT licence) takes the stream in over RTMP at `rtmp://<host>:<rtmp_port>/<path>`. Only RTMP is switched on, and only that one path can be published to.
- For each platform, one `ffmpeg` process reads the stream from the relay and sends it on with `-c copy -f flv`. Nothing is re-encoded, so every platform gets exactly what OBS made.
- Each `ffmpeg` is watched on its own. When one platform drops, only its process is started again. The wait before each new try is 1, 2, 5, 10, then 30 seconds. The other platforms keep going. A process that delivered for 30 seconds starts the waits at 1 again the next time it fails.
- While OBS is not streaming, each forwarder looks for the stream every 2 seconds. That state is called `waiting` and does not count as a failure.

## Set up

1. Put the stream keys in `data/secrets.env`: `TWITCH_STREAM_KEY`, `KICK_STREAM_URL`, `KICK_STREAM_KEY`, `YOUTUBE_STREAM_KEY`. Kick shows its address next to the key in the Creator Dashboard. Copy both as they are shown.
2. `hub live targets` lists each enabled platform and says if it is configured. It shows names only. A platform with no key is skipped, and the others still work.
3. `hub live relay install` downloads MediaMTX 1.22.1 into `data/cache/bin/`. The download is checked against a SHA-256 value written in `live/mediamtx.py`. Builds are pinned for Linux and Windows on 64-bit Intel or AMD processors. On any other machine, install MediaMTX yourself and put it on PATH.
4. `hub live relay up` runs the relay in the foreground. Stop it with Ctrl+C, or with `hub live relay down` from a second terminal.

`ffmpeg` must be on PATH. `hub doctor` checks that.

## Point OBS at it

In OBS, open Settings, then Stream:

| Field | Value |
|---|---|
| Service | Custom |
| Server | `rtmp://127.0.0.1:1935` |
| Stream key | `live` |

Start `hub live relay up` first, then press "Start Streaming" in OBS. You can stop and start the stream in OBS as often as you like while the relay runs.

## The picture is capped by Kick

All three platforms get the same stream, so it has to fit the strictest one. Kick takes H.264 only, at most 1080p at 60 frames, at 1,000 to 8,000 kbps. Set OBS to H.264 and stay inside those limits. The defaults in `hub/defaults.toml` are 1920x1080, 60 frames and 6,000 kbps.

## Commands

| Command | What it does |
|---|---|
| `hub live targets` | Which platforms are enabled and configured. Names only. |
| `hub live relay install` | Download and check MediaMTX. |
| `hub live relay up` | Run MediaMTX and the forwarders until Ctrl+C. Prints one line each time a platform changes state. |
| `hub live relay status` | Print the status file as a table. Run it in a second terminal. |
| `hub live relay down` | Stop a running relay cleanly from a second terminal. |

What `hub live relay up` prints when YouTube drops and comes back:

```
relay takes the stream at rtmp://127.0.0.1:1935/live and sends it to: twitch, kick, youtube
20:55:18 twitch up
20:55:18 kick up
20:55:18 youtube up
20:55:19 youtube retrying: Error closing file: Broken pipe
20:55:34 youtube up
```

## The status file

`data/cache/relay-status.json` is written again after every change. For each platform it holds:

| Field | Meaning |
|---|---|
| `state` | `waiting` (no stream from OBS yet), `up` (data is going out), `retrying` (the platform dropped and is being tried again), `stopped` |
| `since` | When it entered that state, in UTC |
| `restarts` | How many times its `ffmpeg` was started again after a failure |
| `last_error` | The last line `ffmpeg` gave before it failed. It stays there after the platform is back. |

Stream keys never go into this file or onto the screen. An address is shown as its host followed by `/***`.

## Move the relay to another machine

The relay does not have to run on the streaming PC. To run it on a server:

1. Copy the data folder to the server, or at least `config.toml` and `secrets.env`.
2. On the server, set `[relay] host` in `data/config.toml` to the address the server should listen on, then run `hub live relay install` and `hub live relay up` there.
3. In OBS, change the server to `rtmp://<that address>:1935`. The stream key stays `live`.

The relay has no password. Anyone who can reach that address and port can send a stream to your channels. Use an address that only your own machines can reach, such as a Tailscale address. Do not use a public one.

## Things to know

- Each `ffmpeg` gets the platform address, with the key in it, as an argument. Other users logged in to the same machine can see arguments of running programs.
- The address for a platform is the ingest address, a slash, then the key. OBS joins its "Server" and "Stream key" fields the same way.
- MediaMTX writes warnings and errors to `data/cache/mediamtx.log`. The file starts empty on every `hub live relay up`.
- If MediaMTX stops, the command stops everything and prints what MediaMTX said.
- On Windows, MediaMTX and the `ffmpeg` processes end when the command ends, however it ends, including Task Manager. On Linux a `kill -9` leaves them running with the status file at its last state. End them by hand; the next `hub live relay up` refuses to start while the port is still taken.

## What has been checked

- On Linux, a test runs the real MediaMTX and `ffmpeg` with two more MediaMTX instances standing in for the platforms. It covers a platform dropping and coming back, OBS stopping, and a clean shutdown. Run it with `uv run pytest -m integration`.
- On Windows and Linux, `uv run python tests/live/smoke_relay.py` runs the same real programs: three stand-in platforms get the stream, one drops and comes back without disturbing the others, `hub live relay down` stops everything, and on Windows a killed command takes its children with it. It passed on both on 2026-12-12.
- Nothing has been sent to Twitch, Kick or YouTube yet. The first real stream is the test of the three addresses.

## Not built yet

- OBS scenes from files
- Starting and stopping OBS from the command
- Setting title and category on each platform
- Saving chat
