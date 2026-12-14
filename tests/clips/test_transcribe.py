from __future__ import annotations

import json

import pytest

import clips_synthetic as synthetic
from clips import settings, transcribe


@pytest.mark.slow
@pytest.mark.timeout(600)
def test_the_real_model_hears_the_fixture_on_the_processor(recordings, tiny_whisper):
    session = synthetic.make_session(recordings, sources=("program",))
    transcript = transcribe.transcribe(session, settings.load())
    length = synthetic.speech_seconds()

    assert (transcript["model"], transcript["device"]) == ("tiny.en", "cpu"), f"ran {transcript['model']} on {transcript['device']}"
    on_disk = json.loads((session.folder / "transcript.json").read_text())
    assert on_disk == transcript, "transcript.json differs from what transcribe returned"

    text = " ".join(segment["text"] for segment in transcript["segments"]).lower()
    for expected in ("coins", "robot"):
        assert expected in text, f"{expected!r} is missing from the transcript: {text!r}"

    words = transcribe.words(transcript)
    assert len(words) >= 50, f"the fixture has 61 words, the transcript has {len(words)}: {[w['word'] for w in words]}"
    assert " ".join(w["word"] for w in words).lower() == text, "the words do not spell the segments' text"
    starts = [word["start"] for word in words]
    assert starts == sorted(starts), f"word start times must rise: {starts}"
    for word in words:
        assert 0 <= word["start"] <= word["end"] <= length, f"word {word['word']!r} runs {word['start']} to {word['end']}, outside 0 to {length:.2f}"
    assert starts[-1] > 20, f"the speech runs to about 27 s but the last word starts at {starts[-1]}"

    for segment in transcript["segments"]:
        assert 0 <= segment["start"] < segment["end"] <= length, f"segment {segment['text']!r} runs {segment['start']} to {segment['end']}"
        assert segment["words"], f"segment {segment['text']!r} has no words"
        assert segment["words"][0]["start"] >= segment["start"] - 0.01 and segment["words"][-1]["end"] <= segment["end"] + 0.01, (
            f"segment {segment['start']} to {segment['end']} does not hold its words {segment['words'][0]['start']} to {segment['words'][-1]['end']}"
        )


def test_the_model_follows_the_device_and_the_language():
    assert transcribe.GPU_MODEL == "large-v3-turbo"
    assert transcribe.cpu_model("en") == "small.en", f"got {transcribe.cpu_model('en')!r}"
    assert transcribe.cpu_model("es") == "small", f"an English-only model cannot hear Spanish, got {transcribe.cpu_model('es')!r}"


def test_an_unknown_device_setting_is_an_error():
    with pytest.raises(ValueError, match="whisper_device is 'gpu'; expected auto, cuda or cpu"):
        transcribe.load_model({**settings.load(), "whisper_device": "gpu"})
