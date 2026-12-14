"""A synthetic stream session for the clips tests, and ways to look at rendered frames without extra libraries.

The pictures are built so a wrong layout cannot pass:
- program.mp4: ffmpeg's `testsrc2` pattern, 1920x1080, with the speech fixture as its sound.
- screen.mp4: blue, 1920x1080, a white square in the centre, red bands on the left and right 15 percent.
- avatar.mp4: green, 1080x1080, a white square in the centre, magenta bands on the top and bottom 40 pixels.
A centre crop for the stacked layout removes the bands. A stretch keeps them and deforms the squares.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hub import session as sessions
from hub.session import Session

SPEECH = Path(__file__).resolve().parent.parent / "fixtures" / "speech.flac"
SPEECH_TEXT = (
    "Welcome back to the stream everyone. Today we are building a small robot that sorts coins. "
    "Okay, here comes the first test. Three, two, one, go. Oh no, the coins are flying everywhere! "
    "That was not supposed to happen. Let me fix the motor speed and try again. This time it works perfectly. "
    "Thank you all for watching, see you tomorrow."
)
FPS = 5
BLUE, GREEN, RED, MAGENTA = (32, 64, 192), (32, 160, 64), (255, 0, 0), (255, 0, 255)
STARTED = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)

Colour = tuple[float, float, float]
Box = tuple[float, float, float, float]


def _run(args: list[str]) -> bytes:
    done = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, f"{args[0]} failed with exit code {done.returncode}: {done.stderr.decode()[-600:]}"
    return done.stdout


def ffmpeg(*args: str) -> bytes:
    return _run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args])


def probe(path: Path) -> dict:
    return json.loads(_run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)]))


def speech_seconds() -> float:
    return float(probe(SPEECH)["format"]["duration"])


def build_recordings(folder: Path) -> None:
    """Write program.mp4, screen.mp4 and avatar.mp4, each as long as the speech fixture."""
    folder.mkdir(parents=True, exist_ok=True)
    length = f"{speech_seconds():.3f}"
    fast = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-pix_fmt", "yuv420p", "-t", length]
    ffmpeg(
        "-f", "lavfi", "-i", f"testsrc2=s=1920x1080:r={FPS}", "-i", str(SPEECH),
        *fast, "-c:a", "aac", "-b:a", "96k", str(folder / "program.mp4"),
    )
    screen = (
        f"color=c=0x2040c0:s=1920x1080:r={FPS},"
        "drawbox=x=0:y=0:w=288:h=1080:c=red:t=fill,drawbox=x=1632:y=0:w=288:h=1080:c=red:t=fill,"
        "drawbox=x=810:y=390:w=300:h=300:c=white:t=fill"
    )
    ffmpeg("-f", "lavfi", "-i", screen, *fast, str(folder / "screen.mp4"))
    avatar = (
        f"color=c=0x20a040:s=1080x1080:r={FPS},"
        "drawbox=x=0:y=0:w=1080:h=40:c=magenta:t=fill,drawbox=x=0:y=1040:w=1080:h=40:c=magenta:t=fill,"
        "drawbox=x=390:y=390:w=300:h=300:c=white:t=fill"
    )
    ffmpeg("-f", "lavfi", "-i", avatar, *fast, str(folder / "avatar.mp4"))


def make_session(recordings: Path, sources: tuple[str, ...] = ("program", "screen", "avatar"), title: str = "Robot coin sorter") -> Session:
    """A session in the current data folder holding copies of the wanted recordings."""
    session = sessions.new(title, ["twitch"], when=STARTED)
    for name in sources:
        shutil.copyfile(recordings / f"{name}.mp4", session.folder / f"{name}.mp4")
    return session


def at(seconds: float) -> str:
    """The wall-clock time of a moment `seconds` into the synthetic stream, as session logs store it."""
    return (STARTED + timedelta(seconds=seconds)).isoformat()


def even_transcript(start: float = 1.0, end: float = 27.0) -> dict:
    """A hand-made transcript: the fixture's words spread evenly, one segment per sentence."""
    spoken = SPEECH_TEXT.split()
    step = (end - start) / len(spoken)
    words = [
        {"word": word, "start": round(start + index * step, 3), "end": round(start + (index + 0.8) * step, 3)}
        for index, word in enumerate(spoken)
    ]
    segments: list[dict] = []
    group: list[dict] = []
    for word in words:
        group.append(word)
        if word["word"][-1] in ".!?":
            segments.append({"start": group[0]["start"], "end": group[-1]["end"], "text": " ".join(w["word"] for w in group), "words": group})
            group = []
    return {"language": "en", "model": "hand-made", "device": "none", "segments": segments}


def write_transcript(session: Session, transcript: dict) -> None:
    (session.folder / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")


class Frame:
    """One video frame as RGB pixels, shrunk so plain Python can average it."""

    def __init__(self, video: Path, seconds: float, width: int = 216, height: int = 384, crop: str = "") -> None:
        """`crop` is an ffmpeg crop filter applied before shrinking, for example `crop=1080:608:0:656`."""
        self.width, self.height = width, height
        self.pixels = ffmpeg(
            "-ss", f"{seconds:.3f}", "-i", str(video), "-frames:v", "1",
            "-vf", f"{crop + ',' if crop else ''}scale={width}:{height}:flags=area", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        )
        assert len(self.pixels) == width * height * 3, (
            f"expected one {width}x{height} frame at {seconds} s of {video.name}, got {len(self.pixels)} bytes"
        )

    def pixel(self, x: int, y: int) -> tuple[int, int, int]:
        offset = (y * self.width + x) * 3
        return self.pixels[offset], self.pixels[offset + 1], self.pixels[offset + 2]

    def _span(self, box: Box) -> tuple[range, range]:
        """A box given as parts of the frame (left, top, right, bottom) in pixel columns and rows."""
        left, top, right, bottom = box
        return range(round(left * self.width), round(right * self.width)), range(round(top * self.height), round(bottom * self.height))

    def mean(self, box: Box = (0, 0, 1, 1)) -> Colour:
        columns, rows = self._span(box)
        totals = [0, 0, 0]
        for y in rows:
            for x in columns:
                for channel, value in enumerate(self.pixel(x, y)):
                    totals[channel] += value
        count = len(columns) * len(rows)
        return totals[0] / count, totals[1] / count, totals[2] / count

    def difference(self, other: "Frame", box: Box = (0, 0, 1, 1)) -> float:
        """The mean absolute difference per colour channel between two frames inside a box, 0 to 255."""
        columns, rows = self._span(box)
        total = 0
        for y in rows:
            for x in columns:
                total += sum(abs(a - b) for a, b in zip(self.pixel(x, y), other.pixel(x, y)))
        return total / (len(columns) * len(rows) * 3)

    def sharpest_edge(self, box: Box = (0, 0, 1, 1)) -> float:
        """The largest step between two neighbouring pixels in a row inside a box, 0 to 255. A blurred picture has no large step."""
        columns, rows = self._span(box)
        return max(
            sum(abs(a - b) for a, b in zip(self.pixel(x, y), self.pixel(x + 1, y))) / 3
            for y in rows for x in columns[:-1]
        )

    def share(self, colour: tuple[int, int, int], box: Box = (0, 0, 1, 1), tolerance: int = 60) -> float:
        """The part of a box whose pixels are close to a colour, 0 to 1."""
        columns, rows = self._span(box)
        close = sum(
            all(abs(a - b) <= tolerance for a, b in zip(self.pixel(x, y), colour))
            for y in rows for x in columns
        )
        return close / (len(columns) * len(rows))

    def extent(self, colour: tuple[int, int, int], box: Box, tolerance: int = 60) -> tuple[int, int]:
        """The width and height in pixels of the area close to a colour inside a box."""
        columns, rows = self._span(box)
        hits = [(x, y) for y in rows for x in columns if all(abs(a - b) <= tolerance for a, b in zip(self.pixel(x, y), colour))]
        if not hits:
            return 0, 0
        xs, ys = [x for x, _ in hits], [y for _, y in hits]
        return max(xs) - min(xs) + 1, max(ys) - min(ys) + 1


def distance(a: Colour, b: Colour) -> float:
    return max(abs(x - y) for x, y in zip(a, b))


# Frames the render tests keep for a person to look at.
FRAMES = Path.home() / ".cache" / "stream-hub-tests" / "frames"


def save_png(video: Path, seconds: float, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg("-ss", f"{seconds:.3f}", "-i", str(video), "-frames:v", "1", str(target))
    return target
