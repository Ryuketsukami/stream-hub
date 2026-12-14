"""Burned-in captions for shorts: a few words on screen at a time, the spoken word highlighted, as an ASS file."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pysubs2

MAX_WORDS = 3
# What fits across the frame at this font size, counted in ordinary letters (see `_width`).
# A single word wider than this is narrowed to fit.
MAX_WIDTH = 16
# A pause this long starts a new group of words.
PAUSE_SECONDS = 0.7
# The last word of a group stays at least this long, when the next group leaves room.
SHOWN_SECONDS = 0.3
# Font size and outline as parts of the frame height: 111 and 7 pixels on a 1920 high short.
SIZE_SHARE = 0.058
OUTLINE_SHARE = 0.0036
HIGHLIGHT = "&H00E6FF&"  # yellow, written blue-green-red as ASS wants it
PLAIN = "&HFFFFFF&"


def clip_words(words: list[dict[str, Any]], start: float, end: float) -> list[dict[str, Any]]:
    """The words spoken inside a clip, with times counted from the clip's start."""
    return [
        {"word": word["word"], "start": max(word["start"], start) - start, "end": min(word["end"], end) - start}
        for word in words
        if word["end"] > start and word["start"] < end
    ]


def _width(text: str) -> float:
    """A rough width in ordinary letters. Capitals, m and w are about half as wide again."""
    return sum(1.5 if char.isupper() or char in "mw" else 1.0 for char in text)


def groups(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split the words into groups that are on screen together."""
    found: list[list[dict[str, Any]]] = []
    for word in words:
        group = found[-1] if found else None
        if (
            group is None
            or len(group) >= MAX_WORDS
            or _width(" ".join([*(w["word"] for w in group), word["word"]])) > MAX_WIDTH
            or group[-1]["word"].rstrip("\"')").endswith((".", "?", "!"))
            or word["start"] - group[-1]["end"] > PAUSE_SECONDS
        ):
            found.append([word])
        else:
            group.append(word)
    return found


def _plain(word: str) -> str:
    """ASS reads braces and backslashes as commands."""
    return word.replace("{", "(").replace("}", ")").replace("\\", "/")


def build(words: list[dict[str, Any]], width: int, height: int, centre_y: int, font: str, length: float) -> pysubs2.SSAFile:
    """The caption file for clip words (see `clip_words`), centred on `centre_y`, for a clip `length` seconds long."""
    subs = pysubs2.SSAFile()
    subs.info.update({"PlayResX": str(width), "PlayResY": str(height), "WrapStyle": "2"})
    subs.styles["Default"] = pysubs2.SSAStyle(
        fontname=font,
        fontsize=round(height * SIZE_SHARE),
        bold=True,
        primarycolor=pysubs2.Color(255, 255, 255),
        outlinecolor=pysubs2.Color(0, 0, 0),
        backcolor=pysubs2.Color(0, 0, 0, 128),
        outline=round(height * OUTLINE_SHARE),
        shadow=2,
        alignment=pysubs2.Alignment.MIDDLE_CENTER,
    )
    found = groups(words)
    for number, group in enumerate(found):
        wide = _width(" ".join(w["word"] for w in group))
        fit = f"\\fscx{round(100 * MAX_WIDTH / wide)}" if wide > MAX_WIDTH else ""
        next_start = found[number + 1][0]["start"] if number + 1 < len(found) else length
        for position, word in enumerate(group):
            if position + 1 < len(group):
                end = group[position + 1]["start"]
            else:
                end = min(max(word["end"], word["start"] + SHOWN_SECONDS), next_start, length)
            if end <= word["start"]:
                continue
            text = " ".join(
                f"{{\\c{HIGHLIGHT}}}{_plain(w['word'])}{{\\c{PLAIN}}}" if w is word else _plain(w["word"])
                for w in group
            )
            subs.events.append(pysubs2.SSAEvent(
                start=round(word["start"] * 1000),
                end=round(end * 1000),
                text=f"{{\\pos({width // 2},{centre_y}){fit}}}{text}",
            ))
    return subs


def write(path: Path, words: list[dict[str, Any]], width: int, height: int, centre_y: int, font: str, length: float) -> None:
    build(words, width, height, centre_y, font, length).save(str(path), format_="ass")
