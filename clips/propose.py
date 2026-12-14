"""The automatic proposer: a cut list from the top windows, for when no agent editor is at hand."""
from __future__ import annotations

import math
from typing import Any

from hub.session import Session

from . import cutlist, media, transcribe
from .cutlist import Clip
from .transcribe import Sentence

# Kept before the first word and after the last one, so the cut does not clip a syllable.
EDGE_SECONDS = 0.2
TITLE_CHARS = 60
DESCRIPTION_CHARS = 200


def grow(start: float, end: float, found: list[Sentence]) -> tuple[float, float]:
    """Widen a range so it does not cut a sentence in two."""
    touching = [s for s in found if s.end > start and s.start < end]
    if not touching:
        return start, end
    return min(start, touching[0].start), max(end, touching[-1].end)


def _padded(start: float, end: float, duration: float) -> tuple[float, float]:
    return round(max(0.0, start - EDGE_SECONDS), 2), round(min(duration, end + EDGE_SECONDS), 2)


def shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 3]
    if text[limit - 3] != " ":
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:") + "..."


def clock(seconds: float) -> str:
    whole = int(seconds)
    hours, minutes = whole // 3600, whole % 3600 // 60
    return f"{hours}:{minutes:02d}:{whole % 60:02d}" if hours else f"{minutes}:{whole % 60:02d}"


def short_ranges(signals: dict[str, Any], found: list[Sentence], settings: dict[str, Any]) -> list[tuple[float, float, int]]:
    """Ranges for the shorts in stream order, each with the index of its best window."""
    duration, wanted = signals["duration"], settings["shorts_per_stream"]
    ranges: list[tuple[float, float, int]] = []
    for index in signals["top"]:
        window = signals["windows"][index]
        if window["score"] <= 0:
            continue
        loose = (max(0.0, window["start"] - settings["lead_seconds"]), window["end"])
        start, end = grow(*loose, found)
        if end - start > cutlist.SHORT_MAX_SECONDS:
            start, end = loose
        start, end = _padded(start, end, duration)
        overlapping = [r for r in ranges if r[0] < end and start < r[1]]
        start = min([start, *(r[0] for r in overlapping)])
        end = max([end, *(r[1] for r in overlapping)])
        if end - start > cutlist.SHORT_MAX_SECONDS or (not overlapping and len(ranges) >= wanted):
            continue
        # Windows come best first, so a range already in the list holds a better window than this one.
        best = min((r[2] for r in overlapping), key=signals["top"].index, default=index)
        ranges = [r for r in ranges if r not in overlapping] + [(start, end, best)]
    return sorted(ranges)


def long_ranges(signals: dict[str, Any], found: list[Sentence], settings: dict[str, Any]) -> list[tuple[float, float]]:
    """The stretches with the highest summed score, `long_seconds` each, or the whole recording when it is short."""
    duration, wanted = signals["duration"], settings["long_per_stream"]
    length = max(settings["long_seconds"], cutlist.LONG_MIN_SECONDS)
    if wanted < 1:
        return []
    if duration <= length:
        return [(0.0, duration)]
    step = signals["window_seconds"]
    span = math.ceil(length / step)
    scores = [window["score"] for window in signals["windows"]]
    starts = sorted(range(len(scores) - span + 1), key=lambda first: (-sum(scores[first : first + span]), first))
    chosen: list[int] = []
    for first in starts:
        if len(chosen) < wanted and all(abs(first - other) >= span for other in chosen):
            chosen.append(first)
    ranges = []
    for first in sorted(chosen):
        start, end = grow(first * step, min(duration, (first + span) * step), found)
        ranges.append(_padded(start, end, duration))
    return ranges


def _spoken(start: float, end: float, found: list[Sentence]) -> str:
    return " ".join(s.text for s in found if s.start >= start - EDGE_SECONDS and s.end <= end + EDGE_SECONDS)


def _title(window: dict[str, Any], found: list[Sentence]) -> str:
    """The sentence that shares the most time with the window, as it was said."""
    def shared(sentence: Sentence) -> float:
        return min(sentence.end, window["end"]) - max(sentence.start, window["start"])

    touching = [s for s in found if shared(s) > 0]
    if not touching:
        return f"Moment at {clock(window['start'])}"
    return shorten(max(touching, key=shared).text.rstrip(".").strip(), TITLE_CHARS)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _reason(window: dict[str, Any]) -> str:
    parts = []
    if window["markers"]:
        notes = ", ".join(marker["note"] for marker in window["markers"] if marker["note"])
        parts.append(_count(len(window["markers"]), "marker") + (f" ({notes})" if notes else ""))
    if window["chat_per_second"]:
        parts.append(f"{window['chat_per_second']} chat lines per second")
    if window["donations"]:
        parts.append(_count(window["donations"], "donation"))
    if window["loudness_db"] is not None:
        parts.append(f"loudness {window['loudness_db']} dB")
    parts.append(f"{window['words_per_second']} words per second")
    return f"Picked automatically. Window {clock(window['start'])} to {clock(window['end'])} scored {window['score']}: " + ", ".join(parts) + "."


def propose(session: Session, signals: dict[str, Any], transcript: dict[str, Any] | None, settings: dict[str, Any]) -> list[Clip]:
    found = transcribe.sentences(transcribe.words(transcript))
    layout = "stack" if media.can_stack(session) else "pad"
    clips: list[Clip] = []
    for number, (start, end, best) in enumerate(short_ranges(signals, found, settings), 1):
        window = signals["windows"][best]
        clips.append(Clip(
            id=f"short-{number:02d}", kind="short", start=start, end=end, layout=layout,
            title=_title(window, found),
            description=shorten(_spoken(start, end, found), DESCRIPTION_CHARS),
            reason=_reason(window),
        ))
    ranges = long_ranges(signals, found, settings)
    for number, (start, end) in enumerate(ranges, 1):
        part = f", part {number}" if len(ranges) > 1 else ""
        clips.append(Clip(
            id=f"long-{number:02d}", kind="long", start=start, end=end, layout="full",
            title=f"{session.title}{part}",
            description=shorten(_spoken(start, end, found), DESCRIPTION_CHARS),
            reason=(
                "Picked automatically. The whole recording, because it is shorter than a long video."
                if end - start >= signals["duration"]
                else f"Picked automatically. The {clock(end - start)} stretch with the highest summed window score."
            ),
        ))
    return clips
