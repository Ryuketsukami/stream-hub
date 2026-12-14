from __future__ import annotations

import pytest

from clips import cutlist, propose, settings, transcribe
from clips.propose import EDGE_SECONDS
from hub import session as sessions

# (start, end, text) of each sentence. B and C cross the edges of window 1 (10 to 20 s). Nothing is said from 38 to 52 s.
SPOKEN = [
    (0.5, 4.0, "Welcome back everyone."),
    (4.5, 12.0, "Today we are building a robot that sorts coins."),
    (12.5, 23.0, "Oh no, the coins are flying everywhere!"),
    (24.0, 27.0, "That was not supposed to happen."),
    (31.0, 38.0, "Let me fix the motor speed."),
    (52.0, 58.0, "This time it works perfectly."),
]


def transcript_of(spoken=SPOKEN) -> dict:
    segments = []
    for start, end, text in spoken:
        parts = text.split()
        step = (end - start) / len(parts)
        words = [{"word": w, "start": round(start + i * step, 3), "end": round(start + (i + 1) * step, 3)} for i, w in enumerate(parts)]
        words[-1]["end"] = end
        segments.append({"start": start, "end": end, "text": text, "words": words})
    return {"segments": segments}


def signals_of(scores: list[float], duration: float | None = None, markers: dict[int, str] | None = None) -> dict:
    """Signals with the given score per 10-second window, ranked as the real scorer ranks them."""
    duration = duration if duration is not None else len(scores) * 10.0
    windows = [
        {
            "index": i, "start": i * 10, "end": min(duration, (i + 1) * 10.0),
            "markers": [{"t": i * 10 + 5.0, "note": markers[i]}] if markers and i in markers else [],
            "chat_per_second": 0.0, "donations": 0, "loudness_db": -20.0, "words_per_second": 1.0, "score": score,
        }
        for i, score in enumerate(scores)
    ]
    top = [w["index"] for w in sorted(windows, key=lambda w: (-w["score"], w["index"]))]
    return {"window_seconds": 10, "duration": duration, "has_transcript": True, "windows": windows, "top": top}


def config(**changes) -> dict:
    return {**settings.load(), "lead_seconds": 0, "shorts_per_stream": 5, "long_per_stream": 0, **changes}


def sentences():
    return transcribe.sentences(transcribe.words(transcript_of()))


def test_words_are_grouped_into_sentences_at_full_stops():
    found = sentences()
    got = [(s.start, s.end, s.text) for s in found]
    assert got == SPOKEN, f"sentences differ:\n{got}\nexpected\n{SPOKEN}"


def test_words_without_a_final_full_stop_still_end_a_sentence():
    words = [{"word": "no", "start": 1.0, "end": 1.2}, {"word": "stop", "start": 1.3, "end": 1.6}]
    found = transcribe.sentences(words)
    assert [(s.start, s.end, s.text) for s in found] == [(1.0, 1.6, "no stop")], f"got {found}"


def test_grow_reaches_the_start_and_end_of_cut_sentences():
    assert propose.grow(10.0, 20.0, sentences()) == (4.5, 23.0), f"window 10 to 20 cuts sentences B and C, got {propose.grow(10.0, 20.0, sentences())}"


def test_grow_never_shrinks_a_range():
    assert propose.grow(28.0, 45.0, sentences()) == (28.0, 45.0), f"sentence 31 to 38 lies inside, the range must stay, got {propose.grow(28.0, 45.0, sentences())}"


def test_grow_leaves_a_range_without_speech_alone():
    assert propose.grow(40.0, 50.0, sentences()) == (40.0, 50.0), f"nothing is said from 40 to 50, got {propose.grow(40.0, 50.0, sentences())}"


def test_grow_ignores_a_sentence_that_only_touches_the_edge():
    assert propose.grow(23.0, 24.0, sentences()) == (23.0, 24.0), f"sentences end at 23.0 and start at 24.0, got {propose.grow(23.0, 24.0, sentences())}"


def test_a_top_window_snaps_to_sentence_boundaries():
    ranges = propose.short_ranges(signals_of([0, 5, 0, 0, 0, 0]), sentences(), config())
    assert ranges == [(4.3, 23.2, 1)], f"expected sentence B's start to sentence C's end with {EDGE_SECONDS} s of air, got {ranges}"


def test_overlapping_windows_merge_into_one_clip_that_keeps_the_best_window():
    # Window 1 grows to 4.5-23.0 and window 2 to 12.5-30.0: they overlap. Window 2 scores higher.
    ranges = propose.short_ranges(signals_of([0, 5, 7, 0, 0, 0]), sentences(), config())
    assert ranges == [(4.3, 30.2, 2)], f"expected one merged range 4.3 to 30.2 around window 2, got {ranges}"


def test_a_window_that_joins_two_ranges_keeps_the_best_window_of_all():
    # Best first: window 0, then 3, then 1 (joins 0), then 2 (joins both). Nothing is said, so each range is its window.
    ranges = propose.short_ranges(signals_of([9, 5, 4, 7]), [], config())
    assert ranges == [(0.0, 40.0, 0)], f"expected one range 0 to 40 around window 0, the best of the four; got {ranges}"


def test_separate_windows_stay_separate_and_come_out_in_stream_order():
    ranges = propose.short_ranges(signals_of([0, 5, 0, 0, 3, 9]), sentences(), config())
    assert ranges == [(4.3, 23.2, 1), (39.8, 60.0, 5)], (
        f"windows 4 and 5 touch once each has {EDGE_SECONDS} s of air, so they merge around window 5; got {ranges}"
    )


def test_ranges_never_overlap_each_other():
    ranges = propose.short_ranges(signals_of([4, 5, 7, 6, 3, 9]), sentences(), config(shorts_per_stream=6))
    for (_, end, _), (start, _, _) in zip(ranges, ranges[1:]):
        assert end <= start, f"ranges overlap: {ranges}"


def test_the_number_of_shorts_is_capped_and_the_best_windows_win():
    ranges = propose.short_ranges(signals_of([0, 5, 0, 0, 0, 9]), sentences(), config(shorts_per_stream=1))
    assert ranges == [(49.8, 60.0, 5)], f"with one short wanted the best window (5) must win, got {ranges}"


def test_windows_that_score_zero_are_not_proposed():
    ranges = propose.short_ranges(signals_of([0, 0, 0, 0, 0, 0]), sentences(), config())
    assert ranges == [], f"a stream with no signal must give no shorts, got {ranges}"


def test_the_lead_starts_a_short_before_its_window():
    ranges = propose.short_ranges(signals_of([0, 0, 0, 0, 0, 9]), sentences(), config(lead_seconds=10))
    assert ranges == [(39.8, 60.0, 5)], f"window 5 with 10 s of lead starts at 40 minus the air, got {ranges}"


def test_only_the_top_windows_are_looked_at():
    found = signals_of([0, 5, 0, 0, 0, 9])
    found["top"] = found["top"][:1]
    ranges = propose.short_ranges(found, sentences(), config())
    assert [r[2] for r in ranges] == [5], f"only window 5 is in the top list, got windows {[r[2] for r in ranges]}"


def test_a_merge_that_would_pass_180_seconds_is_refused():
    # 20 windows in a row all score, with one long sentence per window that crosses into the next.
    spoken = [(i * 10 + 1.0, i * 10 + 10.5, f"Sentence number {i} runs on.") for i in range(20)]
    found = transcribe.sentences(transcribe.words(transcript_of(spoken)))
    ranges = propose.short_ranges(signals_of([20 - i for i in range(20)]), found, config(shorts_per_stream=20))
    lengths = [round(end - start, 1) for start, end, _ in ranges]
    assert ranges and max(lengths) <= cutlist.SHORT_MAX_SECONDS, f"a short passed 180 seconds: lengths {lengths}"


def test_a_short_recording_gives_one_long_of_the_whole_recording():
    ranges = propose.long_ranges(signals_of([1, 2, 3], duration=28.13), sentences(), config(long_per_stream=1))
    assert ranges == [(0.0, 28.13)], f"a 28 second recording has one possible long, got {ranges}"


def test_the_long_is_the_stretch_with_the_highest_summed_score():
    scores = [1.0] * 100
    scores[60:80] = [5.0] * 20
    ranges = propose.long_ranges(signals_of(scores), [], config(long_per_stream=1, long_seconds=200))
    assert ranges == [(599.8, 800.2)], f"windows 60 to 79 score highest, got {ranges}"


def test_two_longs_do_not_overlap():
    scores = [1.0] * 100
    scores[60:80] = [5.0] * 20
    ranges = propose.long_ranges(signals_of(scores), [], config(long_per_stream=2, long_seconds=200))
    assert len(ranges) == 2, f"two longs wanted, got {ranges}"
    assert ranges[0][1] <= ranges[1][0] + 2 * EDGE_SECONDS, f"the two longs overlap: {ranges}"


def test_a_long_setting_under_180_seconds_still_gives_a_valid_long():
    ranges = propose.long_ranges(signals_of([1.0] * 100), [], config(long_per_stream=1, long_seconds=30))
    [(start, end)] = ranges
    assert end - start >= cutlist.LONG_MIN_SECONDS, f"long_seconds 30 must be lifted to 180, got a long of {end - start}"


def test_no_long_when_none_is_wanted():
    assert propose.long_ranges(signals_of([1.0] * 100), [], config(long_per_stream=0)) == []


def test_the_proposed_cut_list_is_valid_plain_and_proposed():
    session = sessions.new("Robot coin sorter")
    found = signals_of([0, 5, 0, 0, 3, 9], markers={1: "funny"})
    clips = propose.propose(session, found, transcript_of(), config(long_per_stream=1))
    errors = cutlist.validate(clips, duration=60.0, can_stack=False)
    assert errors == [], f"the proposer wrote a cut list that breaks the rules: {errors}"
    assert [(c.id, c.kind, c.layout, c.status) for c in clips] == [
        ("short-01", "short", "pad", "proposed"),
        ("short-02", "short", "pad", "proposed"),
        ("long-01", "long", "full", "proposed"),
    ], f"got {[(c.id, c.kind, c.layout, c.status) for c in clips]}"
    first, second, long = clips
    assert first.title == "Oh no, the coins are flying everywhere!", f"the title is the sentence that fills most of window 1, got {first.title!r}"
    assert second.title == "This time it works perfectly", f"got {second.title!r}"
    assert "1 marker (funny)" in first.reason and "0:10 to 0:20" in first.reason, f"the reason must name the window and its marker: {first.reason!r}"
    assert first.description == "Today we are building a robot that sorts coins. Oh no, the coins are flying everywhere!", f"got {first.description!r}"
    assert first.tags == [], f"the proposer must not invent tags, got {first.tags}"
    assert (long.start, long.end, long.title) == (0.0, 60.0, "Robot coin sorter"), f"got {(long.start, long.end, long.title)}"


def test_a_window_without_speech_gets_a_plain_title():
    session = sessions.new("Quiet")
    [clip] = propose.propose(session, signals_of([0, 0, 0, 0, 4, 0]), transcript_of(), config())
    assert clip.title == "Moment at 0:40", f"got {clip.title!r}"
    assert clip.description == "", f"nothing is said from 40 to 50 s, got {clip.description!r}"


def test_proposing_without_a_transcript_keeps_the_windows():
    session = sessions.new("No transcript")
    [clip] = propose.propose(session, signals_of([0, 5, 0]), None, config())
    assert (clip.start, clip.end) == (9.8, 20.2), f"got {(clip.start, clip.end)}"


@pytest.mark.parametrize("text, limit, expected", [
    ("short enough", 20, "short enough"),
    ("this title is far too long to fit", 20, "this title is far..."),
    ("  spaces   are   squeezed  ", 30, "spaces are squeezed"),
])
def test_shorten_cuts_at_a_word(text, limit, expected):
    got = propose.shorten(text, limit)
    assert got == expected and len(got) <= limit, f"got {got!r} ({len(got)} characters, limit {limit})"


@pytest.mark.parametrize("seconds, expected", [(5, "0:05"), (75.9, "1:15"), (3725, "1:02:05")])
def test_clock(seconds, expected):
    assert propose.clock(seconds) == expected, f"{seconds} s: got {propose.clock(seconds)!r}"
