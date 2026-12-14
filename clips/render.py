"""Render the clips of a cut list with ffmpeg: `clips/<id>.mp4` and `clips/<id>.json` in the session folder."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from hub.session import Session

from . import captions, media, transcribe
from .cutlist import Clip

OUT_FOLDER = "clips"
AUDIO = ["-c:a", "aac", "-b:a", "160k"]
# The blurred background of the pad layout is made at a quarter of the size, which is much faster and looks the same.
BLUR_SHRINK = 4
BLUR_SIGMA = 12
# The background is darkened to this part of its brightness, so the picture and the captions stand out.
BACKGROUND_LIGHT = 0.6
# In the pad layout the captions sit this far below the picture, as a part of the frame height.
PAD_CAPTION_GAP_SHARE = 0.09


def _even(value: float) -> int:
    return int(round(value / 2)) * 2


def _fill(width: int, height: int) -> str:
    """Scale a picture until it covers the box, then crop it from its centre."""
    return f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1"


def stack_heights(settings: dict[str, Any]) -> tuple[int, int]:
    """The heights of the screen (top) and the avatar (bottom) in a stacked short."""
    top = _even(settings["short_height"] * settings["stack_screen_share"])
    return top, settings["short_height"] - top


def pad_picture_height(settings: dict[str, Any], recording: Path) -> int:
    width, height = media.picture_size(recording)
    return _even(settings["short_width"] * height / width)


def caption_centre(session: Session, clip: Clip, settings: dict[str, Any]) -> int:
    """Where the middle of the caption line sits: on the seam of a stack, below the picture of a pad."""
    if clip.layout == "stack":
        return stack_heights(settings)[0]
    height = settings["short_height"]
    picture = pad_picture_height(settings, media.program(session))
    return (height + picture) // 2 + round(height * PAD_CAPTION_GAP_SHARE)


def _inputs(clip: Clip, *recordings: Path) -> list[str]:
    args: list[str] = []
    for recording in recordings:
        args += ["-ss", f"{clip.start:.3f}", "-t", f"{clip.seconds:.3f}", "-i", str(recording)]
    return args


def _stack(session: Session, clip: Clip, settings: dict[str, Any], burn: str) -> list[str]:
    screen, avatar = media.source(session, "screen"), media.source(session, "avatar")
    if screen is None or avatar is None:
        raise media.MediaError(f"clip {clip.id!r}: layout 'stack' needs avatar.mp4 and screen.mp4 in {session.folder}; use pad")
    width = settings["short_width"]
    top, bottom = stack_heights(settings)
    graph = f"[0:v]{_fill(width, top)}[top];[1:v]{_fill(width, bottom)}[bottom];[top][bottom]vstack{burn}[v]"
    return [*_inputs(clip, screen, avatar, media.program(session)), "-filter_complex", graph, "-map", "[v]", "-map", "2:a:0"]


def _pad(session: Session, clip: Clip, settings: dict[str, Any], burn: str) -> list[str]:
    width, height = settings["short_width"], settings["short_height"]
    small = _fill(_even(width / BLUR_SHRINK), _even(height / BLUR_SHRINK))
    graph = (
        f"[0:v]split[back][front];"
        f"[back]{small},gblur=sigma={BLUR_SIGMA},lutyuv=y=16+(val-16)*{BACKGROUND_LIGHT},scale={width}:{height}[blurred];"
        f"[front]scale={width}:-2,setsar=1[picture];"
        f"[blurred][picture]overlay=0:(H-h)/2{burn}[v]"
    )
    return [*_inputs(clip, media.program(session)), "-filter_complex", graph, "-map", "[v]", "-map", "0:a:0"]


def _full(session: Session, clip: Clip) -> list[str]:
    return [*_inputs(clip, media.program(session)), "-map", "0:v:0", "-map", "0:a:0"]


def render(session: Session, clip: Clip, settings: dict[str, Any], with_captions: bool = True) -> Path:
    """Render one clip and write its sidecar file. Returns the video's path."""
    folder = session.folder / OUT_FOLDER
    folder.mkdir(exist_ok=True)
    burn = ""
    if clip.kind == "short" and with_captions:
        transcript = transcribe.load(session)
        if transcript is None:
            raise media.MediaError(f"clip {clip.id!r}: captions need the transcript; run `hub clips transcribe` first")
        words = captions.clip_words(transcribe.words(transcript), clip.start, clip.end)
        captions.write(
            folder / f"{clip.id}.ass", words, settings["short_width"], settings["short_height"],
            caption_centre(session, clip, settings), settings["caption_font"], clip.seconds,
        )
        # ffmpeg runs inside the output folder, so the caption file is named without a path that needs escaping.
        burn = f",ass={clip.id}.ass"
    if clip.layout == "stack":
        picture = _stack(session, clip, settings, burn)
    elif clip.layout == "pad":
        picture = _pad(session, clip, settings, burn)
    else:
        picture = _full(session, clip)
    final = folder / f"{clip.id}.mp4"
    unfinished = folder / f"{clip.id}.part.mp4"
    media.ffmpeg(
        [*picture, *media.video_encoder(), "-pix_fmt", "yuv420p", *AUDIO, "-movflags", "+faststart", str(unfinished)],
        cwd=folder,
    )
    os.replace(unfinished, final)
    width, height = media.picture_size(final)
    sidecar = {
        "id": clip.id,
        "session": session.id,
        "file": final.name,
        "kind": clip.kind,
        "layout": clip.layout,
        "title": clip.title,
        "description": clip.description,
        "tags": clip.tags,
        "duration": round(media.duration(final), 3),
        "source": {"start": clip.start, "end": clip.end},
        "width": width,
        "height": height,
    }
    (folder / f"{clip.id}.json").write_text(json.dumps(sidecar, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return final
