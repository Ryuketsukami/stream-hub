from __future__ import annotations

import re

import pysubs2
import pytest

import clips_synthetic as synthetic
from clips import captions, transcribe

HIGHLIGHTED = re.compile(r"\{\\c&H00E6FF&\}(.*?)\{\\c&HFFFFFF&\}")
START, END = 5.0, 15.0


@pytest.fixture
def all_words() -> list[dict]:
    return transcribe.words(synthetic.even_transcript())


@pytest.fixture
def spoken(all_words) -> list[dict]:
    """The words a clip from 5 to 15 seconds holds, as the transcript has them."""
    return [word for word in all_words if word["end"] > START and word["start"] < END]


@pytest.fixture
def events(all_words, tmp_path) -> list[pysubs2.SSAEvent]:
    """The caption file written to disk and read back, as ffmpeg will read it."""
    path = tmp_path / "captions.ass"
    captions.write(path, captions.clip_words(all_words, START, END), 1080, 1920, 960, "Arial", END - START)
    return list(pysubs2.load(str(path)).events)


def test_every_word_is_highlighted_once_in_spoken_order(events, spoken):
    highlighted = [HIGHLIGHTED.findall(event.text) for event in events]
    assert all(len(found) == 1 for found in highlighted), f"each caption must highlight exactly one word: {highlighted}"
    got = [found[0] for found in highlighted]
    expected = [word["word"] for word in spoken]
    assert len(expected) > 15, f"the fixture must put a good number of words in the clip, got {len(expected)}"
    assert got == expected, f"highlighted words differ from the spoken words.\ngot      {got}\nexpected {expected}"


def test_times_are_shifted_to_the_clip_and_stay_inside_it(events, spoken):
    length = round((END - START) * 1000)
    for event in events:
        assert 0 <= event.start < event.end <= length, f"caption {event.plaintext!r} runs {event.start} to {event.end} ms, outside 0 to {length}"
    starts = [event.start for event in events]
    expected = [round((max(word["start"], START) - START) * 1000) for word in spoken]
    # An ASS file keeps hundredths of a second, so a start may move by up to 5 ms.
    late = [(got, want) for got, want in zip(starts, expected, strict=True) if abs(got - want) > 5]
    assert not late, f"each caption must start when its word starts, counted from the clip's start. (got, expected) in ms: {late}"


def test_captions_never_overlap_in_time(events):
    for earlier, later in zip(events, events[1:]):
        assert earlier.end <= later.start, f"{earlier.plaintext!r} ends at {earlier.end} ms after {later.plaintext!r} starts at {later.start} ms"


def test_one_to_three_words_are_on_screen_and_together_they_are_the_speech(events, spoken):
    shown: list[str] = []
    for event in events:
        if not shown or shown[-1] != event.plaintext:
            shown.append(event.plaintext)
    sizes = [len(text.split()) for text in shown]
    assert all(1 <= size <= 3 for size in sizes), f"groups must hold 1 to 3 words, got sizes {sizes}: {shown}"
    assert sum(size >= 2 for size in sizes) >= len(sizes) / 2, f"most groups should hold two or three words, got sizes {sizes}"
    assert " ".join(shown).split() == [word["word"] for word in spoken], f"the groups in order must spell the speech, got {shown}"


def test_a_group_ends_with_its_sentence(events):
    texts = {event.plaintext for event in events}
    inside = [text for text in texts if re.search(r"[.!?] ", text)]
    assert not inside, f"a sentence end must close its group, but these run on: {inside}"


def test_a_word_cut_by_the_clip_edge_is_clamped():
    words = [{"word": "early", "start": 4.8, "end": 5.3}, {"word": "late", "start": 14.9, "end": 15.4}, {"word": "out", "start": 15.0, "end": 15.5}]
    got = captions.clip_words(words, START, END)
    assert [word["word"] for word in got] == ["early", "late"], f"a word that starts at the clip's end is outside, got {got}"
    assert got[0]["start"] == 0.0 and got[0]["end"] == pytest.approx(0.3), f"'early' must start at 0, got {got[0]}"
    assert got[1]["end"] == pytest.approx(10.0), f"'late' must end with the clip, got {got[1]}"


def test_the_style_is_large_bold_outlined_and_centred_on_the_wanted_line(all_words):
    subs = captions.build(captions.clip_words(all_words, START, END), 1080, 1920, 960, "Arial", END - START)
    style = subs.styles["Default"]
    assert (subs.info["PlayResX"], subs.info["PlayResY"]) == ("1080", "1920"), f"the caption canvas must be the frame, got {subs.info}"
    assert style.bold, "captions must be bold"
    assert style.fontsize >= 96, f"captions must be at least a twentieth of the frame height to read on a phone, got {style.fontsize}"
    assert style.outline >= 5, f"captions need a thick outline, got {style.outline}"
    assert style.alignment == pysubs2.Alignment.MIDDLE_CENTER, f"got alignment {style.alignment}"
    assert all(event.text.startswith("{\\pos(540,960)") for event in subs.events), f"every caption must sit at 540,960: {subs.events[0].text!r}"


def test_a_pause_starts_a_new_group():
    words = [{"word": "one", "start": 0.0, "end": 0.3}, {"word": "two", "start": 2.0, "end": 2.3}]
    groups = captions.groups(words)
    assert [[w["word"] for w in group] for group in groups] == [["one"], ["two"]], f"got {groups}"
    events = captions.build(words, 1080, 1920, 960, "Arial", 5.0).events
    assert (events[0].start, events[0].end) == (0, 300), f"the caption must leave during the pause, got {events[0].start} to {events[0].end} ms"


def test_wide_text_is_split_and_a_single_long_word_is_narrowed():
    words = [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.3} for i, w in enumerate(["WOW", "WHAT", "A", "GAME", "supercalifragilisticexpialidocious"])]
    groups = [[w["word"] for w in group] for group in captions.groups(words)]
    assert groups == [["WOW", "WHAT", "A"], ["GAME"], ["supercalifragilisticexpialidocious"]], f"got {groups}"
    last = captions.build(words, 1080, 1920, 960, "Arial", 5.0).events[-1].text
    scale = re.search(r"\\fscx(\d+)", last)
    assert scale and 30 <= int(scale.group(1)) < 60, f"a 34 letter word must be narrowed to about half, got {last!r}"


def test_braces_and_backslashes_cannot_break_the_caption_file():
    words = [{"word": "{\\an8}hi", "start": 0.0, "end": 0.5}]
    [event] = captions.build(words, 1080, 1920, 960, "Arial", 5.0).events
    assert event.plaintext == "(/an8)hi", f"got {event.plaintext!r} from {event.text!r}"


def test_no_words_give_an_empty_caption_file():
    assert captions.build([], 1080, 1920, 960, "Arial", 5.0).events == []
