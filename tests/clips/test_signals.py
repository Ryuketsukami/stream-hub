from __future__ import annotations

import pytest

import clips_synthetic as synthetic
from clips import settings, signals
from hub import session as sessions

WEIGHTS = {"markers": 3.0, "chat": 2.0, "donations": 2.0, "loudness": 1.0, "speech": 1.0}


def words_at(*seconds: float) -> list[dict]:
    return [{"word": "w", "start": second, "end": second + 0.2} for second in seconds]


@pytest.fixture
def stream():
    """40 seconds. Window 1 (10 to 20 s) has a marker and a chat burst. Window 3 has a donation."""
    session = sessions.new("Signals", when=synthetic.STARTED)
    session.append("markers", {"note": "funny", "at": synthetic.at(17.0)})
    for index in range(6):
        session.append("chat", {"text": "lol", "at": synthetic.at(15.0 + index * 0.5)})
    for second in (22.0, 25.0, 28.0):
        session.append("chat", {"text": "hm", "at": synthetic.at(second)})
    session.append("events", {"type": "donation", "amount": 5, "at": synthetic.at(33.0)})
    session.append("events", {"type": "follow", "at": synthetic.at(5.0)})
    return session


LEVELS = [-20.0, -20.0, -23.0, None]
WORDS = words_at(*[i * 1.0 for i in range(10)], *[10 + i * 0.5 for i in range(20)], *[30 + i * 2.0 for i in range(5)])


def test_each_record_lands_in_its_window(stream):
    found = signals.windows(stream, 40.0, LEVELS, WORDS)
    assert [(w["start"], w["end"]) for w in found] == [(0, 10), (10, 20), (20, 30), (30, 40)], f"windows: {[(w['start'], w['end']) for w in found]}"
    assert [w["markers"] for w in found] == [[], [{"t": 17.0, "note": "funny"}], [], []], f"markers: {[w['markers'] for w in found]}"
    assert [w["chat_per_second"] for w in found] == [0.0, 0.6, 0.3, 0.0], f"chat lines per second: {[w['chat_per_second'] for w in found]}"
    assert [w["donations"] for w in found] == [0, 0, 0, 1], f"donations (a follow is not one): {[w['donations'] for w in found]}"
    assert [w["words_per_second"] for w in found] == [1.0, 2.0, 0.0, 0.5], f"words per second: {[w['words_per_second'] for w in found]}"
    assert [w["loudness_db"] for w in found] == LEVELS, f"loudness: {[w['loudness_db'] for w in found]}"


def test_the_window_with_a_marker_and_a_chat_burst_ranks_first(stream):
    found = signals.windows(stream, 40.0, LEVELS, WORDS)
    top = signals.score(found, WEIGHTS, top=10)
    scores = [w["score"] for w in found]
    assert top[0] == 1, f"window 1 has the marker and the chat burst but the order is {top} with scores {scores}"
    # Scaled against the stream's largest value, then weighted:
    # 0: loudness 1 + speech 0.5. 1: every signal at its largest but donations. 2: chat 0.5*2 + loudness 0.708. 3: donations 2 + speech 0.25.
    assert scores == pytest.approx([1.5, 7.0, 1.708, 2.25], abs=0.001), f"scores: {scores}"
    assert top == [1, 3, 2, 0], f"order by score, best first: {top}"


def test_top_keeps_only_the_wanted_number_and_ties_go_to_the_earlier_window(stream):
    found = signals.windows(stream, 40.0, [-20.0] * 4, [])
    stream_only_loudness = signals.score(found, {"loudness": 1.0}, top=2)
    assert stream_only_loudness == [0, 1], f"four equal windows, top 2: {stream_only_loudness}"


def test_a_weight_can_switch_a_signal_off(stream):
    found = signals.windows(stream, 40.0, LEVELS, WORDS)
    top = signals.score(found, {**WEIGHTS, "markers": 0.0, "chat": 0.0, "donations": 5.0}, top=1)
    assert top == [3], f"with markers and chat switched off the donation window must win, got {top}"


def test_an_unknown_weight_is_an_error(stream):
    found = signals.windows(stream, 40.0, LEVELS, WORDS)
    with pytest.raises(ValueError, match=r"unknown signals \['laughs'\]"):
        signals.score(found, {"laughs": 1.0}, top=3)


def test_records_outside_the_recording_are_ignored():
    session = sessions.new("Edges", when=synthetic.STARTED)
    for second in (-5.0, 35.0, 60.0):
        session.append("markers", {"note": f"at {second}", "at": synthetic.at(second)})
        session.append("chat", {"text": "x", "at": synthetic.at(second)})
    found = signals.windows(session, 35.0, [], words_at(34.9, 35.0, 99.0))
    assert sum(len(w["markers"]) for w in found) == 0, f"markers outside 0 to 35 s were counted: {[w['markers'] for w in found]}"
    assert sum(w["chat_per_second"] for w in found) == 0, "chat outside the recording was counted"
    assert found[-1]["words_per_second"] == 0.2, f"one word in the 5 second last window is 0.2 per second, got {found[-1]['words_per_second']}"


def test_the_last_window_is_shorter_and_rates_use_its_real_length():
    session = sessions.new("Short tail", when=synthetic.STARTED)
    for index in range(4):
        session.append("chat", {"text": "x", "at": synthetic.at(31.0 + index)})
    found = signals.windows(session, 35.0, [-20.0, -20.0, -20.0, -20.0], [])
    assert (found[-1]["start"], found[-1]["end"]) == (30, 35.0), f"last window: {found[-1]['start']} to {found[-1]['end']}"
    assert found[-1]["chat_per_second"] == 0.8, f"4 lines in 5 seconds is 0.8 per second, got {found[-1]['chat_per_second']}"


def test_a_stream_with_no_signals_scores_zero_everywhere():
    session = sessions.new("Nothing", when=synthetic.STARTED)
    found = signals.windows(session, 25.0, [None, None, None], [])
    top = signals.score(found, WEIGHTS, top=5)
    assert [w["score"] for w in found] == [0.0, 0.0, 0.0], f"scores: {[w['score'] for w in found]}"
    assert top == [0, 1, 2], f"order: {top}"


def test_a_marker_without_a_note_still_counts():
    session = sessions.new("Bare marker", when=synthetic.STARTED)
    session.append("markers", {"source": "hotkey", "at": synthetic.at(12.0)})
    found = signals.windows(session, 20.0, [], [])
    assert found[1]["markers"] == [{"t": 12.0, "note": ""}], f"got {found[1]['markers']}"


def test_loudness_of_the_speech_fixture_has_one_level_per_window():
    levels = signals.loudness(synthetic.SPEECH)
    assert len(levels) == 3, f"28 seconds make 3 windows, got {len(levels)}: {levels}"
    assert all(level is not None and -45 < level < -5 for level in levels), f"speech should sit between -45 and -5 dB, got {levels}"


def test_digital_silence_has_no_level(tmp_path):
    silent = tmp_path / "silent.flac"
    synthetic.ffmpeg("-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "12", str(silent))
    levels = signals.loudness(silent)
    assert levels == [None, None], f"12 seconds of silence make two windows without a level, got {levels}"


def test_the_default_weights_put_markers_first():
    weights = settings.load()["weights"]
    assert set(weights) == {"markers", "chat", "donations", "loudness", "speech"}, f"weights: {weights}"
    assert weights["markers"] == max(weights.values()), f"a marker is the streamer's own judgement and must weigh most: {weights}"


def test_personal_weights_lie_over_the_defaults(data_folder):
    (data_folder / "config.toml").write_text("[clips]\ntop_windows = 4\n[clips.weights]\nchat = 9.5\n")
    loaded = settings.load()
    assert loaded["weights"]["chat"] == 9.5 and loaded["weights"]["markers"] == 3.0, f"weights: {loaded['weights']}"
    assert loaded["top_windows"] == 4 and loaded["shorts_per_stream"] == 5, f"got top_windows {loaded['top_windows']}, shorts {loaded['shorts_per_stream']}"
    assert loaded["language"] == "en", f"language comes from [stream], got {loaded['language']!r}"
