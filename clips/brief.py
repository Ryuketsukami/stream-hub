"""The brief for the agent editor: `clips-brief.md` says what to produce and gives the signals and the transcript."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from hub.session import Session

from . import cutlist, media, transcribe

BRIEF = "clips-brief.md"

EXAMPLE = {
    "id": "short-01",
    "kind": "short",
    "start": 754.2,
    "end": 791.6,
    "title": "The robot throws the coins across the room",
    "description": "First test of the coin sorter. The motor speed was set far too high.",
    "tags": ["robot", "fail"],
    "reason": "Marker 'funny' at 771 s, chat peak, the laugh lands at 785 s.",
    "layout": "stack",
    "status": "proposed",
}


def _window_row(window: dict[str, Any]) -> str:
    notes = ", ".join(marker["note"] or "marker" for marker in window["markers"]) or "-"
    loud = "silent" if window["loudness_db"] is None else f"{window['loudness_db']} dB"
    return (
        f"| {window['start']}-{window['end']} | {window['score']} | {notes} | {window['chat_per_second']} "
        f"| {window['donations']} | {loud} | {window['words_per_second']} |"
    )


def text(session: Session, signals: dict[str, Any], transcript: dict[str, Any], settings: dict[str, Any]) -> str:
    stack = media.can_stack(session)
    layouts = (
        "`stack` (screen on top, avatar below) or `pad` (the full picture over a blurred copy). Prefer `stack`."
        if stack
        else "`pad` only. This session has no separate avatar and screen recordings, so `stack` is not possible."
    )
    lines = [
        f"# Clips brief: {session.title}",
        "",
        f"Session `{session.id}`. The recording is {signals['duration']} seconds long. All times below are seconds from its start.",
        "",
        "## What to produce",
        "",
        f"You are the editor. Choose the best moments of this stream and write them to `{cutlist.CUTLIST}` in this folder.",
        "",
        f"- {settings['shorts_per_stream']} shorts: vertical, 15 to 60 seconds is best, {cutlist.SHORT_MAX_SECONDS} at most. "
        "Each one must make sense alone: start where the setup starts and end right after the payoff.",
        f"- {settings['long_per_stream']} long: horizontal, at least {cutlist.LONG_MIN_SECONDS} seconds, unless the whole recording is shorter. "
        "A stretch that holds together as one video.",
        "- Start and end on sentence boundaries. Use the word times in `transcript.json` when a line below is too coarse.",
        "- Fewer good clips beat the full number of weak ones.",
        "",
        "## Cut list format",
        "",
        f"`{cutlist.CUTLIST}` is a JSON list. One clip looks like this:",
        "",
        "```json",
        json.dumps([EXAMPLE], indent=2),
        "```",
        "",
        "- `id`: unique, letters, digits, `-` and `_`. It becomes the file name.",
        "- `kind`: `short` or `long`.",
        "- `start`, `end`: seconds in the recording.",
        "- `title`, `description`, `tags`: what viewers see when the clip is posted. Say what happens. Do not oversell.",
        "- `reason`: why this moment, for the streamer who approves it.",
        f"- `layout`: a long uses `full`. A short uses {layouts}",
        "- `status`: always `proposed`. The streamer approves or rejects.",
        "",
        "Check your work with `hub clips list`. It prints every rule the cut list breaks.",
        "",
        "## Top windows",
        "",
        f"The stream is cut into {signals['window_seconds']}-second windows. These scored highest, best first. "
        "A marker is a moment the streamer flagged, usually just after it happened. "
        "The signals point at where to look. The transcript decides where a clip starts and ends.",
        "",
        "| Window (s) | Score | Markers | Chat lines per second | Donations | Loudness | Words per second |",
        "|---|---|---|---|---|---|---|",
        *(_window_row(signals["windows"][index]) for index in signals["top"]),
        "",
        "## Transcript",
        "",
        "One sentence per line, with its start and end.",
        "",
        "```text",
        *(f"[{s.start:.1f} - {s.end:.1f}] {s.text}" for s in transcribe.sentences(transcribe.words(transcript))),
        "```",
        "",
    ]
    return "\n".join(lines)


def write(session: Session, signals: dict[str, Any], transcript: dict[str, Any], settings: dict[str, Any]) -> Path:
    path = session.folder / BRIEF
    path.write_text(text(session, signals, transcript, settings), encoding="utf-8")
    return path
