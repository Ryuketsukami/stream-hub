"""ffmpeg and ffprobe as child processes, and the recording files of a session."""
from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
from pathlib import Path

from hub.session import Session

# On Windows a child process must not open a console window.
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# Constant quality with a ceiling of 12 Mbit/s, so a three minute short stays under Instagram's 300 MB.
CEILING = ["-maxrate", "12M", "-bufsize", "24M"]
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", *CEILING]
NVENC = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0", *CEILING]


class MediaError(RuntimeError):
    pass


def tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise MediaError(f"{name} is not on PATH; install ffmpeg and run `hub doctor`")
    return path


def run(args: list[str], cwd: Path | None = None) -> bytes:
    """Run ffmpeg or ffprobe and return what it printed. A failure raises with the end of its error text."""
    done = subprocess.run(args, capture_output=True, cwd=cwd, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if done.returncode != 0:
        tail = "\n".join(done.stderr.decode("utf-8", "replace").strip().splitlines()[-6:])
        raise MediaError(f"{Path(args[0]).stem} failed with exit code {done.returncode}:\n{tail}")
    return done.stdout


def ffmpeg(args: list[str], cwd: Path | None = None) -> bytes:
    return run([tool("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args], cwd)


def probe(path: Path) -> dict:
    """ffprobe's view of a file: `format` and `streams`."""
    out = run([tool("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])
    return json.loads(out)


def duration(path: Path) -> float:
    return float(probe(path)["format"]["duration"])


def picture_size(path: Path) -> tuple[int, int]:
    video = next(s for s in probe(path)["streams"] if s["codec_type"] == "video")
    return int(video["width"]), int(video["height"])


def source(session: Session, name: str) -> Path | None:
    """A recording of the session (`program`, `avatar` or `screen`), or None when it is not there."""
    path = session.folder / session.files.get(name, f"{name}.mp4")
    return path if path.exists() else None


def program(session: Session) -> Path:
    path = source(session, "program")
    if path is None:
        expected = session.folder / session.files.get("program", "program.mp4")
        raise MediaError(f"the recording is missing: {expected}")
    return path


def can_stack(session: Session) -> bool:
    return source(session, "avatar") is not None and source(session, "screen") is not None


@functools.cache
def video_encoder() -> tuple[str, ...]:
    """The H.264 encoder arguments: the NVIDIA encoder when a tiny test encode works here, else libx264."""
    try:
        listed = b"h264_nvenc" in run([tool("ffmpeg"), "-hide_banner", "-encoders"])
        if listed:
            ffmpeg(["-f", "lavfi", "-i", "color=c=black:s=256x256:r=30:d=0.2", "-c:v", "h264_nvenc", "-f", "null", "-"])
            return tuple(NVENC)
    except MediaError:
        pass
    return tuple(X264)
