"""Where the stream was lively: the recording cut into windows, each with its signals and a score.

Markers, chat and events carry the wall-clock time they were written (`at`). Their place in the recording
is that time minus the session's `started_at`, so the recording is taken to start when the session starts.
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any

from hub.session import Session

from . import media, transcribe

SIGNALS = "signals.json"
WINDOW_SECONDS = 10
SAMPLE_RATE = 16000
LOUDNESS_KEY = "lavfi.astats.Overall.RMS_level="


def offsets(session: Session, log: str) -> list[tuple[float, dict[str, Any]]]:
    """Each record of a session log with its place in the recording, in seconds."""
    started = datetime.fromisoformat(session.started_at)
    return [((datetime.fromisoformat(record["at"]) - started).total_seconds(), record) for record in session.read(log)]


def is_donation(event: dict[str, Any]) -> bool:
    return event.get("type") == "donation"


def loudness(recording: Path, window: int = WINDOW_SECONDS) -> list[float | None]:
    """The loudness of each window in dB (RMS, 0 is full scale). None means digital silence."""
    chain = (
        f"aresample={SAMPLE_RATE},aformat=channel_layouts=mono,asetnsamples=n={SAMPLE_RATE * window}:p=0,"
        f"astats=metadata=1:reset=1,ametadata=mode=print:key={LOUDNESS_KEY[:-1]}:file=-"
    )
    out = media.ffmpeg(["-i", str(recording), "-vn", "-af", chain, "-f", "null", "-"]).decode()
    levels = [float(line.removeprefix(LOUDNESS_KEY)) for line in out.splitlines() if line.startswith(LOUDNESS_KEY)]
    return [round(level, 2) if math.isfinite(level) else None for level in levels]


def windows(
    session: Session,
    duration: float,
    levels: list[float | None],
    words: list[dict[str, Any]],
    window: int = WINDOW_SECONDS,
) -> list[dict[str, Any]]:
    """The windows with their raw signals, before scoring."""
    count = max(1, math.ceil(duration / window))
    result: list[dict[str, Any]] = [
        {
            "index": index,
            "start": index * window,
            "end": round(min(duration, (index + 1) * window), 3),
            "markers": [],
            "chat_lines": 0,
            "donations": 0,
            "loudness_db": levels[index] if index < len(levels) else None,
            "words": 0,
        }
        for index in range(count)
    ]

    def at(seconds: float) -> dict[str, Any] | None:
        return result[int(seconds // window)] if 0 <= seconds < duration else None

    for seconds, marker in offsets(session, "markers"):
        if (home := at(seconds)) is not None:
            home["markers"].append({"t": round(seconds, 1), "note": marker.get("note", "")})
    for seconds, _ in offsets(session, "chat"):
        if (home := at(seconds)) is not None:
            home["chat_lines"] += 1
    for seconds, event in offsets(session, "events"):
        if is_donation(event) and (home := at(seconds)) is not None:
            home["donations"] += 1
    for word in words:
        if (home := at(word["start"])) is not None:
            home["words"] += 1

    for entry in result:
        length = max(entry["end"] - entry["start"], 1e-6)
        entry["chat_per_second"] = round(entry.pop("chat_lines") / length, 3)
        entry["words_per_second"] = round(entry.pop("words") / length, 3)
    return result


def _amplitude(level: float | None) -> float:
    return 0.0 if level is None else 10 ** (level / 20)


def score(entries: list[dict[str, Any]], weights: dict[str, float], top: int) -> list[int]:
    """Give every window a score and return the indexes of the best ones, best first.

    Each signal is divided by its largest value in the stream, so it runs from 0 to 1, then the signals
    are summed with their weights. Loudness is scaled as amplitude, not as dB.
    """
    raw = {
        "markers": [float(len(entry["markers"])) for entry in entries],
        "chat": [entry["chat_per_second"] for entry in entries],
        "donations": [float(entry["donations"]) for entry in entries],
        "loudness": [_amplitude(entry["loudness_db"]) for entry in entries],
        "speech": [entry["words_per_second"] for entry in entries],
    }
    unknown = sorted(set(weights) - set(raw))
    if unknown:
        raise ValueError(f"[clips.weights] has unknown signals {unknown}; expected {sorted(raw)}")
    for index, entry in enumerate(entries):
        total = 0.0
        for name, values in raw.items():
            largest = max(values)
            if largest > 0:
                total += weights.get(name, 0.0) * values[index] / largest
        entry["score"] = round(total, 3)
    ranked = sorted(entries, key=lambda entry: (-entry["score"], entry["index"]))
    return [entry["index"] for entry in ranked[:top]]


def build(session: Session, settings: dict[str, Any]) -> dict[str, Any]:
    recording = media.program(session)
    duration = media.duration(recording)
    transcript = transcribe.load(session)
    entries = windows(session, duration, loudness(recording), transcribe.words(transcript))
    top = score(entries, settings["weights"], settings["top_windows"])
    signals = {
        "window_seconds": WINDOW_SECONDS,
        "duration": round(duration, 3),
        "has_transcript": transcript is not None,
        "weights": settings["weights"],
        "windows": entries,
        "top": top,
    }
    (session.folder / SIGNALS).write_text(json.dumps(signals, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return signals


def load(session: Session) -> dict[str, Any] | None:
    path = session.folder / SIGNALS
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
