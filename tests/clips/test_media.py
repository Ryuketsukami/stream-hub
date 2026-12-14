from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import clips
from clips import media
from hub import session as sessions


def test_child_processes_never_open_a_console_window(monkeypatch):
    seen: dict = {}

    def fake_run(args, **options):
        seen.update(options)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    media.ffmpeg(["-version"])
    expected = 0x08000000 if os.name == "nt" else 0
    assert seen.get("creationflags") == expected, f"creationflags is {seen.get('creationflags')!r}, expected {expected:#x} on {os.name}"
    assert seen.get("stdin") == subprocess.DEVNULL, "a child must not wait on the keyboard"


def test_only_the_media_module_starts_processes():
    folder = Path(clips.__file__).parent
    others = [path.name for path in folder.glob("*.py") if path.name != "media.py" and "subprocess" in path.read_text(encoding="utf-8")]
    assert not others, f"these modules start processes themselves and may open a console window on Windows: {others}"


def test_a_failed_command_reports_its_exit_code_and_last_words():
    with pytest.raises(media.MediaError) as caught:
        media.ffmpeg(["-i", "no-such-file.mp4", "-f", "null", "-"])
    message = str(caught.value)
    assert "ffmpeg failed with exit code" in message and "no-such-file.mp4" in message, f"got {message!r}"


def test_a_missing_tool_says_what_to_install(monkeypatch):
    monkeypatch.setattr(media.shutil, "which", lambda name: None)
    with pytest.raises(media.MediaError, match="ffprobe is not on PATH"):
        media.duration(Path("anything.mp4"))


def test_a_missing_recording_names_the_expected_file():
    session = sessions.new("No recording")
    assert media.source(session, "avatar") is None and not media.can_stack(session)
    with pytest.raises(media.MediaError, match=r"the recording is missing: .*program\.mp4"):
        media.program(session)
