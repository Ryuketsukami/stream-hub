from __future__ import annotations

import json
import re

import clips_synthetic as synthetic
from clips import brief, cutlist, settings, signals, transcribe
from hub import session as sessions


def make() -> tuple[str, dict, dict]:
    """The brief of a 40 second stream whose best window is 10 to 20 seconds."""
    session = sessions.new("Robot coin sorter", when=synthetic.STARTED)
    session.append("markers", {"note": "funny", "at": synthetic.at(17.0)})
    transcript = synthetic.even_transcript()
    windows = signals.windows(session, 40.0, [-20.0, -21.5, -30.0, None], transcribe.words(transcript))
    config = settings.load()
    top = signals.score(windows, config["weights"], 4)
    found = {"window_seconds": 10, "duration": 40.0, "has_transcript": True, "windows": windows, "top": top}
    return brief.text(session, found, transcript, config), found, transcript


def test_the_brief_says_how_many_clips_to_make():
    text, _, _ = make()
    assert "- 5 shorts:" in text, "the number of shorts from the settings is missing"
    assert "- 1 long:" in text, "the number of longs from the settings is missing"
    assert "`cutlist.json`" in text, "the brief must name the file the editor writes"


def test_the_example_in_the_brief_is_a_valid_cut_list():
    text, _, _ = make()
    block = re.search(r"```json\n(.*?)\n```", text, re.S)
    assert block, "the brief has no JSON example"
    clips = cutlist.parse(json.loads(block.group(1)))
    assert len(clips) == 1, f"one example is wanted, got {len(clips)}"
    errors = cutlist.validate(clips, duration=3600.0)
    assert errors == [], f"the example breaks the rules it teaches: {errors}"
    fields = set(json.loads(block.group(1))[0])
    assert fields == set(cutlist.Clip.__dataclass_fields__), f"the example must show every field: {sorted(fields ^ set(cutlist.Clip.__dataclass_fields__))}"


def test_the_top_windows_are_listed_best_first_with_their_signals():
    text, found, _ = make()
    rows = [line for line in text.splitlines() if re.match(r"\| \d", line)]
    assert len(rows) == 4, f"four top windows wanted, got {len(rows)}: {rows}"
    order = [int(row.split("|")[1].split("-")[0]) // 10 for row in rows]
    assert order == found["top"], f"rows are in order {order}, the ranking is {found['top']}"
    assert rows[0].startswith("| 10-20 |") and "funny" in rows[0], f"the marker window must come first with its note: {rows[0]!r}"
    assert "-21.5 dB" in rows[0], f"the loudness is missing: {rows[0]!r}"
    assert any("silent" in row for row in rows), f"a window without sound must say so: {rows}"


def test_the_transcript_is_given_as_timestamped_sentences():
    text, _, transcript = make()
    lines = re.findall(r"^\[(\d+\.\d) - (\d+\.\d)\] (.+)$", text, re.M)
    assert len(lines) == 9, f"the fixture has 9 sentences, the brief has {len(lines)} lines"
    assert " ".join(line[2] for line in lines) == synthetic.SPEECH_TEXT, "the transcript lines do not spell the speech"
    starts = [float(line[0]) for line in lines]
    assert starts == sorted(starts) and starts[0] == 1.0, f"line starts must rise from the first word at 1.0 s: {starts}"
    first = transcript["segments"][0]
    assert (float(lines[0][0]), float(lines[0][1])) == (round(first["start"], 1), round(first["end"], 1)), f"first line times {lines[0][:2]} differ from the transcript {first['start']}, {first['end']}"


def test_the_brief_offers_only_the_layouts_this_session_can_render():
    text, _, _ = make()
    assert "`pad` only" in text, "a session without avatar.mp4 and screen.mp4 must not be offered `stack`"
