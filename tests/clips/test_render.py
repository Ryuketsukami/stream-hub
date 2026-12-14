"""Real ffmpeg renders of the synthetic session, checked with ffprobe and by reading pixels."""
from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import pytest

import clips_synthetic as synthetic
from clips import media, render, settings, transcribe
from clips.cutlist import Clip
from clips_synthetic import BLUE, GREEN, MAGENTA, RED, Frame

pytestmark = [pytest.mark.slow, pytest.mark.timeout(180)]

WHITE = (255, 255, 255)
SHORT = dict(kind="short", start=6.0, end=14.0, title="First test", description="The first test.", tags=["robot"])
# Parts of a 1080x1920 frame as (left, top, right, bottom).
TOP_PANE, BOTTOM_PANE = (0, 0, 1, 0.45), (0, 0.55, 1, 1)
SEAM = (0.05, 0.47, 0.95, 0.53)
PICTURE = (0, 656 / 1920, 1, 1264 / 1920)
ABOVE_PICTURE = (0, 0.02, 1, 0.32)
BELOW_PICTURE = (0.05, 0.71, 0.95, 0.79)


def luma(colour: tuple[float, float, float]) -> float:
    red, green, blue = colour
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def spoken_moment(clip: Clip, transcript: dict) -> float:
    """A time in the clip, on a frame boundary of the fixture, when the word 'first' is being spoken."""
    words = transcribe.words(transcript)
    index = next(i for i, word in enumerate(words) if word["word"] == "first")
    start, until = words[index]["start"] - clip.start, words[index + 1]["start"] - clip.start
    moment = math.ceil(start * synthetic.FPS) / synthetic.FPS
    assert start <= moment < until, f"no frame falls inside the word: frame at {moment}, word from {start} to {until}"
    return moment


def check_file(path: Path, width: int, height: int, seconds: float) -> None:
    info = synthetic.probe(path)
    video = [s for s in info["streams"] if s["codec_type"] == "video"]
    audio = [s for s in info["streams"] if s["codec_type"] == "audio"]
    assert len(video) == 1 and len(audio) == 1, f"{path.name}: expected one video and one audio stream, got {[s['codec_type'] for s in info['streams']]}"
    assert (video[0]["width"], video[0]["height"]) == (width, height), f"{path.name}: expected {width}x{height}, got {video[0]['width']}x{video[0]['height']}"
    assert video[0]["codec_name"] == "h264", f"{path.name}: video codec is {video[0]['codec_name']}, expected h264"
    assert video[0]["pix_fmt"] == "yuv420p", f"{path.name}: pixel format is {video[0]['pix_fmt']}, players want yuv420p"
    assert audio[0]["codec_name"] == "aac", f"{path.name}: audio codec is {audio[0]['codec_name']}, expected aac"
    for name, value in (("file", info["format"]["duration"]), ("video", video[0]["duration"]), ("audio", audio[0]["duration"])):
        assert abs(float(value) - seconds) <= 0.2, f"{path.name}: {name} duration is {value}, expected {seconds} within 0.2"


def check_sidecar(path: Path, clip: Clip, session_id: str, width: int, height: int) -> None:
    sidecar = json.loads(path.with_suffix(".json").read_text())
    expected = {
        "id": clip.id, "session": session_id, "file": path.name, "kind": clip.kind, "layout": clip.layout,
        "title": clip.title, "description": clip.description, "tags": clip.tags,
        "source": {"start": clip.start, "end": clip.end}, "width": width, "height": height,
    }
    duration = sidecar.pop("duration", None)
    assert sidecar == expected, f"sidecar differs: got {sidecar}, expected {expected}"
    assert isinstance(duration, float) and abs(duration - clip.seconds) <= 0.2, f"sidecar duration {duration!r}, expected {clip.seconds} within 0.2"


def test_stack_short(recordings):
    session = synthetic.make_session(recordings)
    transcript = synthetic.even_transcript()
    synthetic.write_transcript(session, transcript)
    config = settings.load()
    clip = Clip(id="stack", layout="stack", **SHORT)
    moment = spoken_moment(clip, transcript)

    bare_path = render.render(session, clip, config, with_captions=False)
    bare = Frame(bare_path, moment)
    path = render.render(session, clip, config)
    frame = Frame(path, moment)
    synthetic.save_png(path, moment, synthetic.FRAMES / "stack.png")

    check_file(path, 1080, 1920, 8.0)
    check_sidecar(path, clip, session.id, 1080, 1920)

    # The screen on top, the avatar below.
    top, bottom = frame.mean((0.05, 0.05, 0.3, 0.4)), frame.mean((0.05, 0.6, 0.3, 0.95))
    assert synthetic.distance(top, BLUE) < 20, f"the top part must show the blue screen recording {BLUE}, its colour is {top}"
    assert synthetic.distance(bottom, GREEN) < 20, f"the bottom part must show the green avatar recording {GREEN}, its colour is {bottom}"

    # Cropped from the centre: the bands at the edges of both recordings are gone.
    assert Frame(recordings / "screen.mp4", 1.0).share(RED) > 0.25, "fixture check: screen.mp4 must have red bands"
    assert Frame(recordings / "avatar.mp4", 1.0).share(MAGENTA) > 0.05, "fixture check: avatar.mp4 must have magenta bands"
    assert frame.share(RED, TOP_PANE) < 0.005, f"the screen's red side bands show in {frame.share(RED, TOP_PANE):.1%} of the top part: it was not cropped from the centre"
    assert frame.share(MAGENTA, BOTTOM_PANE) < 0.005, f"the avatar's magenta bands show in {frame.share(MAGENTA, BOTTOM_PANE):.1%} of the bottom part: it was not cropped from the centre"

    # Not stretched: the squares are still square and have the size a fill-and-crop gives them (frame shrunk 5 times).
    screen_square = frame.extent(WHITE, (0.1, 0.05, 0.9, 0.42))
    avatar_square = frame.extent(WHITE, (0.1, 0.58, 0.9, 0.98))
    assert all(abs(side - 53) <= 2 for side in screen_square), f"the screen's square should be 53x53 here, it is {screen_square}: the picture is stretched or scaled wrong"
    assert all(abs(side - 60) <= 2 for side in avatar_square), f"the avatar's square should be 60x60 here, it is {avatar_square}: the picture is stretched or scaled wrong"

    # Captions across the seam, and nowhere else.
    assert frame.difference(bare, SEAM) > 6, f"no captions on the seam at {moment} s: the frames with and without differ by {frame.difference(bare, SEAM):.2f}"
    for name, box in (("top", (0, 0, 1, 0.42)), ("bottom", (0, 0.58, 1, 1))):
        assert frame.difference(bare, box) < 1.5, f"captions reach into the {name} part: difference {frame.difference(bare, box):.2f}"
    assert (path.parent / "stack.ass").exists(), "the caption file should stay beside the clip"


def test_pad_short_needs_only_the_program_recording(recordings):
    session = synthetic.make_session(recordings, sources=("program",))
    transcript = synthetic.even_transcript()
    synthetic.write_transcript(session, transcript)
    config = settings.load()
    clip = Clip(id="pad", layout="pad", **SHORT)
    moment = spoken_moment(clip, transcript)

    bare_path = render.render(session, clip, config, with_captions=False)
    bare = Frame(bare_path, moment)
    path = render.render(session, clip, config)
    frame = Frame(path, moment)
    synthetic.save_png(path, moment, synthetic.FRAMES / "pad.png")

    check_file(path, 1080, 1920, 8.0)
    check_sidecar(path, clip, session.id, 1080, 1920)

    # The whole 16:9 picture, fitted to the width, in the middle.
    middle = Frame(path, moment, 192, 108, crop="crop=1080:608:0:656")
    source = Frame(recordings / "program.mp4", clip.start + moment, 192, 108)
    assert middle.difference(source) < 6, f"the middle band must be the full program picture; it differs by {middle.difference(source):.2f}"
    later = Frame(recordings / "program.mp4", clip.start + moment + 2.0, 192, 108)
    assert middle.difference(source) < middle.difference(later), (
        f"the middle band matches the program 2 s later ({middle.difference(later):.2f}) better than at its own time ({middle.difference(source):.2f}): the cut is not accurate"
    )

    # A blurred, enlarged, darkened copy behind it, filling the frame: the centre of the program picture, 1080 high made 1920 high.
    enlarged = Frame(recordings / "program.mp4", clip.start + moment, crop="crop=608:1080")
    for name, box in (("above", ABOVE_PICTURE), ("below", (0, 0.82, 1, 0.98))):
        assert max(bare.mean(box)) > 25, f"the background {name} the picture is black: {bare.mean(box)}"
        light = luma(bare.mean(box)) / luma(enlarged.mean(box))
        assert 0.45 < light < 0.75, (
            f"the background {name} the picture should be the enlarged picture at about 0.6 of its brightness, it is at {light:.2f}: "
            f"{bare.mean(box)} against {enlarged.mean(box)}"
        )
        assert bare.sharpest_edge(box) < 40, (
            f"the background {name} the picture is not blurred: it has an edge of {bare.sharpest_edge(box):.0f}, the picture has {bare.sharpest_edge(PICTURE):.0f}"
        )

    # Captions below the picture, not on it.
    assert frame.difference(bare, BELOW_PICTURE) > 6, f"no captions below the picture at {moment} s: difference {frame.difference(bare, BELOW_PICTURE):.2f}"
    assert frame.difference(bare, PICTURE) < 1.5, f"captions cover the picture: difference {frame.difference(bare, PICTURE):.2f}"
    assert frame.difference(bare, ABOVE_PICTURE) < 1.5, f"captions above the picture: difference {frame.difference(bare, ABOVE_PICTURE):.2f}"


def test_full_long_is_the_program_picture_cut_to_the_range(recordings):
    session = synthetic.make_session(recordings, sources=("program",))
    clip = Clip(id="long", kind="long", layout="full", start=4.0, end=20.0, title="The whole test", tags=["robot", "coins"])
    path = render.render(session, clip, settings.load())

    check_file(path, 1920, 1080, 16.0)
    check_sidecar(path, clip, session.id, 1920, 1080)
    assert not (path.parent / "long.ass").exists(), "a long video has no captions"

    for moment in (0.0, 3.0, 15.8):
        got = Frame(path, moment, 192, 108)
        same = Frame(recordings / "program.mp4", clip.start + moment, 192, 108)
        other = Frame(recordings / "program.mp4", clip.start + moment + (1.0 if moment < 10 else -1.0), 192, 108)
        assert got.difference(same) < 4, f"at {moment} s the long differs from the program at {clip.start + moment} s by {got.difference(same):.2f}: re-framed or cut wrong"
        assert got.difference(same) < got.difference(other), f"at {moment} s the long matches the program a second away better than its own time: the cut is not accurate"


def test_a_stack_without_the_separate_recordings_is_refused(recordings):
    session = synthetic.make_session(recordings, sources=("program", "screen"))
    synthetic.write_transcript(session, synthetic.even_transcript())
    with pytest.raises(media.MediaError, match="layout 'stack' needs avatar.mp4 and screen.mp4"):
        render.render(session, Clip(id="stack", layout="stack", **SHORT), settings.load())
    assert not list((session.folder / "clips").glob("*.mp4")), "a refused render must not leave a video behind"


def test_a_short_without_a_transcript_is_refused(recordings):
    session = synthetic.make_session(recordings, sources=("program",))
    with pytest.raises(media.MediaError, match="hub clips transcribe"):
        render.render(session, Clip(id="pad", layout="pad", **SHORT), settings.load())


def test_a_failed_encode_reports_ffmpeg_and_leaves_no_video(recordings):
    session = synthetic.make_session(recordings, sources=("program",))
    (session.folder / "program.mp4").write_bytes(b"not a video")
    with pytest.raises(media.MediaError, match="ffmpeg failed with exit code"):
        render.render(session, Clip(id="long", kind="long", layout="full", start=0.0, end=5.0, title="Broken"), settings.load())
    assert not (session.folder / "clips" / "long.mp4").exists(), "a failed render must not leave long.mp4"


def test_the_names_in_session_json_are_used(recordings):
    session = synthetic.make_session(recordings, sources=("program",))
    (session.folder / "program.mp4").rename(session.folder / "full-stream.mp4")
    session.files["program"] = "full-stream.mp4"
    session.save()
    path = render.render(session, Clip(id="long", kind="long", layout="full", start=0.0, end=3.0, title="Renamed"), settings.load())
    check_file(path, 1920, 1080, 3.0)


def test_the_encoder_is_libx264_where_the_nvidia_encoder_does_not_work():
    args = media.video_encoder()
    listed = b"h264_nvenc" in synthetic._run(["ffmpeg", "-hide_banner", "-encoders"])
    works = listed and subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "quiet", "-f", "lavfi", "-i", "color=s=256x256:d=0.2", "-c:v", "h264_nvenc", "-f", "null", "-"],
    ).returncode == 0
    expected = "h264_nvenc" if works else "libx264"
    assert args[1] == expected, f"h264_nvenc listed: {listed}, works: {works}, so expected {expected}, got {args}"
