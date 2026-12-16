# stream-hub: instructions for agents

This repo runs a solo streamer's whole pipeline: a camera-driven avatar, one stream sent to Twitch, Kick and YouTube, donation alerts, clips cut from the recording, and posting. It is five projects in one repo, tied together by one command, `hub`, and one record per stream, the session folder.

## Read the skill first

Before you run, change or answer anything about this repo, read `.claude/skills/stream-hub/SKILL.md`. It is the operator's manual: what is built and what is not, the exact commands, the rules, and the procedures. Claude Code loads it as the `stream-hub` skill. Codex, Grok and other agents: open the file and read it.

Read it when the task touches any of these, even in passing:

- going live, the relay, stream keys, OBS, scenes, bitrate, platforms
- donations, alerts, text to speech, the overlay, the dev panel
- clips, shorts, captions, transcripts, cut lists, rendering
- uploads and posting
- the avatar, characters, face tracking
- setting the repo up on a machine, the data folder, settings, secrets
- any `hub` command, any test in `tests/`

Do not guess a command or a file layout from memory. Half of this system is not built yet, and the skill says which half.

## Rules that always hold

1. **Personal data stays in the data folder.** Settings, secrets, characters, recordings and tokens live in `data/` (or the folder `STREAMHUB_DATA` names), which git ignores. Never write them anywhere else and never commit them to this repo. A character keeps its history in its own private repository inside the data folder (`avatar/README.md`).
2. **Secrets are named, never shown.** Read them with `hub.config.Secrets`. Never print, log, paste or commit a stream key, token or app secret, and redact any address that contains one.
3. **No visible windows.** On Windows, start every child process with `creationflags=0x08000000`, and start long-running Python hidden: `Start-Process -WindowStyle Hidden .venv\Scripts\python.exe`, or the base interpreter's `pythonw.exe`. Not `.venv\Scripts\pythonw.exe`: in a uv environment it is a launcher that starts `python.exe`, and that one opens a console window. OBS is the only window, and the streamer opens it.
4. **Nothing goes public without the streamer's yes** for the first three streams. Tests never contact a real platform.
5. **Keep the manual true.** When you change a project, update its `README.md` and the status table in the skill in the same change.

## Where things are

| Path | What |
|---|---|
| `hub/` | Shared: data folder, settings, secrets, sessions, the `hub` command |
| `avatar/` | Character art to a camera-driven avatar |
| `live/` | The relay to Twitch, Kick and YouTube; OBS control comes next |
| `alerts/` | Donations: rules, overlay, speech, dev panel |
| `clips/` | Transcript, moment signals, cut list, renders |
| `publish/` | Posting approved clips |
| `data.example/` | Template of the personal data folder |
| `docs/` | Accounts the streamer has to create, and reference repos |
| `tests/` | One folder per project |
