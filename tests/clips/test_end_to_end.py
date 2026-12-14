"""The steps in order through the `hub` command line, on the synthetic session."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

import clips_synthetic as synthetic
from clips import cutlist
from clips.cutlist import Clip
from hub import cli
from hub import session as sessions

pytestmark = [pytest.mark.slow, pytest.mark.timeout(600)]

SIDECAR_FIELDS = {"id", "session", "file", "kind", "layout", "title", "description", "tags", "duration", "source", "width", "height"}


def hub(*args: str) -> int:
    return cli.main(["clips", *args])


def lively_session(recordings):
    session = synthetic.make_session(recordings)
    session.append("markers", {"note": "coins fly", "at": synthetic.at(16.0)})
    for index in range(8):
        session.append("chat", {"text": "LOL", "at": synthetic.at(13.0 + index * 0.5)})
    session.append("events", {"type": "donation", "amount": 5, "at": synthetic.at(17.0)})
    return session


def test_from_recording_to_rendered_clips(recordings, tiny_whisper, capsys):
    session = lively_session(recordings)
    folder = session.folder

    for step in (["transcribe"], ["signals", "--session", session.id], ["brief"], ["propose", "--auto"]):
        code = hub(*step)
        output = capsys.readouterr()
        assert code == 0, f"`hub clips {' '.join(step)}` returned {code}: {output.err or output.out}"
    for name in ("transcript.json", "signals.json", "clips-brief.md", "cutlist.json"):
        assert (folder / name).exists(), f"{name} was not written to the session folder: {sorted(p.name for p in folder.iterdir())}"

    signals = json.loads((folder / "signals.json").read_text())
    assert signals["top"][0] == 1, f"the window with the marker, chat and donation (10 to 20 s) must rank first: {signals['top']}"
    assert signals["has_transcript"] and signals["windows"][1]["words_per_second"] > 1, f"words per second must come from the transcript: {signals['windows'][1]}"

    proposed = cutlist.load(session)
    kinds = sorted(clip.kind for clip in proposed)
    assert kinds == ["long", "short"], f"a 28 second stream gives one short and one long, got {[(c.id, c.kind, c.start, c.end) for c in proposed]}"
    assert all(clip.status == "proposed" for clip in proposed), f"statuses after propose: {[c.status for c in proposed]}"
    short = next(clip for clip in proposed if clip.kind == "short")
    assert short.layout == "stack", f"with avatar.mp4 and screen.mp4 the short must stack, got {short.layout!r}"
    assert short.start <= 10 and short.end >= 20, f"the short must hold the best window 10 to 20 s, got {short.start} to {short.end}"

    code = hub("render", "--all")
    output = capsys.readouterr()
    assert code == 1 and "approve" in output.err, f"a first stream must not render before approval: code {code}, {output.err!r}"
    assert not list((folder / "clips").glob("*.mp4")), "clips were rendered before approval"

    assert hub("approve", "--all") == 0, f"approve --all failed: {capsys.readouterr().err}"
    code = hub("render", "--all")
    output = capsys.readouterr()
    assert code == 0, f"`hub clips render --all` returned {code}: {output.err or output.out}"

    rendered = cutlist.load(session)
    assert [clip.status for clip in rendered] == ["rendered"] * len(rendered), f"statuses after render: {[(c.id, c.status) for c in rendered]}"
    for clip in rendered:
        video, sidecar_path = folder / "clips" / f"{clip.id}.mp4", folder / "clips" / f"{clip.id}.json"
        assert video.exists() and video.stat().st_size > 10_000, f"{video} is missing or empty"
        assert sidecar_path.exists(), f"{sidecar_path} is missing"
        sidecar = json.loads(sidecar_path.read_text())
        assert set(sidecar) == SIDECAR_FIELDS, f"{clip.id}.json fields differ: {sorted(set(sidecar) ^ SIDECAR_FIELDS)}"
        assert sidecar["title"].strip() and isinstance(sidecar["description"], str) and isinstance(sidecar["tags"], list), f"{clip.id}.json: {sidecar}"
        assert (sidecar["kind"], sidecar["layout"], sidecar["file"]) == (clip.kind, clip.layout, video.name), f"{clip.id}.json: {sidecar}"
        assert sidecar["source"] == {"start": clip.start, "end": clip.end}, f"{clip.id}.json source {sidecar['source']}, the cut list says {clip.start} to {clip.end}"
        assert abs(sidecar["duration"] - clip.seconds) <= 0.2, f"{clip.id}.json duration {sidecar['duration']}, the range is {clip.seconds}"
        size = (1080, 1920) if clip.kind == "short" else (1920, 1080)
        assert (sidecar["width"], sidecar["height"]) == size, f"{clip.id}.json size {sidecar['width']}x{sidecar['height']}, expected {size}"
        streams = {s["codec_type"]: s["codec_name"] for s in synthetic.probe(video)["streams"]}
        assert streams == {"video": "h264", "audio": "aac"}, f"{video.name} streams: {streams}"

    # The captions of the short come from the real transcript: something is on the seam while "coins" is said.
    transcript = json.loads((folder / "transcript.json").read_text())
    said = next(w for s in transcript["segments"] for w in s["words"] if "coins" in w["word"].lower())
    ass = (folder / "clips" / f"{short.id}.ass").read_text()
    assert "coins" in ass.lower(), "the caption file of the short does not hold the word 'coins'"
    assert short.start <= said["start"] <= short.end, f"'coins' at {said['start']} s is outside the short {short.start} to {short.end}"

    assert hub("list") == 0, f"list failed after render: {capsys.readouterr().err}"
    listing = capsys.readouterr().out
    assert listing.count("  rendered  ") == len(rendered), f"list must show every clip as rendered:\n{listing}"
    assert hub("render") == 0, "a second render with nothing left must succeed quietly"


def write_cutlist(session, *clips: Clip) -> None:
    cutlist.save(session, list(clips))


def a_long(**changes) -> Clip:
    return Clip(**{**dict(id="long-01", kind="long", layout="full", start=2.0, end=7.0, title="Five seconds"), **changes})


def test_the_fourth_stream_renders_without_approval(recordings, capsys):
    for day in (1, 2, 3):
        sessions.new(f"Earlier {day}", when=datetime(2026, 11, day, 18, 0, tzinfo=timezone.utc))
    session = synthetic.make_session(recordings, sources=("program",))
    write_cutlist(session, a_long(), a_long(id="no", status="rejected"))
    code = hub("render")
    output = capsys.readouterr()
    assert code == 0, f"render returned {code}: {output.err}"
    assert {c.id: c.status for c in cutlist.load(session)} == {"long-01": "rendered", "no": "rejected"}, f"got {[(c.id, c.status) for c in cutlist.load(session)]}"
    assert not (session.folder / "clips" / "no.mp4").exists(), "a rejected clip was rendered"


def test_the_third_stream_still_waits_for_approval(recordings, capsys):
    for day in (1, 2):
        sessions.new(f"Earlier {day}", when=datetime(2026, 11, day, 18, 0, tzinfo=timezone.utc))
    session = synthetic.make_session(recordings, sources=("program",))
    write_cutlist(session, a_long())
    assert hub("render") == 1, "the third stream must wait for approval"
    assert "long-01 wait for `hub clips approve`" in capsys.readouterr().err
    assert hub("render", "long-01") == 1, "naming a clip must not get around approval"
    assert "long-01 is proposed" in capsys.readouterr().err
    assert cutlist.load(session)[0].status == "proposed", "a refused render must not change the status"
    assert hub("approve", "long-01") == 0 and hub("render", "long-01") == 0, f"approve then render failed: {capsys.readouterr().err}"
    assert cutlist.load(session)[0].status == "rendered"


def test_a_broken_cut_list_is_reported_and_nothing_is_approved_or_rendered(recordings, capsys):
    session = synthetic.make_session(recordings, sources=("program",))
    write_cutlist(session, a_long(end=99.0), a_long(id="short-01", kind="short", layout="stack"))
    for step in (["list"], ["approve", "--all"], ["render"]):
        code = hub(*step)
        err = capsys.readouterr().err
        assert code == 1, f"`hub clips {' '.join(step)}` must fail on a broken cut list, returned {code}"
        assert "2.0 to 99.0 is outside the recording" in err, f"`{step[0]}` did not report the range error: {err!r}"
        assert "needs avatar.mp4 and screen.mp4" in err, f"`{step[0]}` did not report the layout error: {err!r}"
    assert [c.status for c in cutlist.load(session)] == ["proposed", "proposed"], "a broken cut list must not be approved"


def test_command_line_mistakes_get_a_hint(recordings, capsys):
    assert hub("list") == 1 and "hub session new" in capsys.readouterr().err, "without a session the hint must name `hub session new`"
    session = synthetic.make_session(recordings, sources=("program",))
    assert hub("list", "--session", "nope") == 1 and "no session 'nope'" in capsys.readouterr().err
    assert hub("propose") == 1 and "--auto" in capsys.readouterr().err, "propose without --auto must say what to do"
    assert hub("propose", "--auto") == 1 and "hub clips transcribe" in capsys.readouterr().err, "propose needs the transcript first"
    assert hub("brief") == 1 and "hub clips transcribe" in capsys.readouterr().err, "brief needs the transcript first"
    write_cutlist(session, a_long())
    assert hub("approve") == 1 and "--all" in capsys.readouterr().err, "approve without ids or --all must say so"
    assert hub("approve", "nope") == 1 and "no clip 'nope'" in capsys.readouterr().err
    assert hub("reject", "long-01") == 0 and cutlist.load(session)[0].status == "rejected"
    capsys.readouterr()
    assert hub("render", "long-01") == 1 and "long-01 is rejected" in capsys.readouterr().err


def test_propose_does_not_overwrite_a_cut_list_unless_told(recordings, capsys):
    session = synthetic.make_session(recordings, sources=("program",))
    synthetic.write_transcript(session, synthetic.even_transcript())
    assert hub("signals") == 0, capsys.readouterr().err
    write_cutlist(session, a_long(status="approved"))
    assert hub("propose", "--auto") == 1 and "--replace" in capsys.readouterr().err, "an existing cut list must be kept"
    assert cutlist.load(session)[0].id == "long-01" and cutlist.load(session)[0].status == "approved", "the cut list was changed"
    assert hub("propose", "--auto", "--replace") == 0, capsys.readouterr().err
    replaced = cutlist.load(session)
    assert all(c.status == "proposed" for c in replaced) and any(c.kind == "short" and c.layout == "pad" for c in replaced), (
        f"--replace must write a fresh proposal with a pad short, got {[(c.id, c.kind, c.layout, c.status) for c in replaced]}"
    )
