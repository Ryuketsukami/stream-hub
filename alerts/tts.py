"""Text to speech. An engine writes a WAV file and says whether it did.

When no engine makes audio, the overlay speaks with the browser's own `speechSynthesis`.
Donation text is never placed in a command line: it travels in an environment variable or on stdin.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000
ENGINE_TIMEOUT_SECONDS = 20
WAV_HEADER_BYTES = 44

_POWERSHELL_SCRIPT = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    if ($env:HUB_TTS_VOICE) { try { $speaker.SelectVoice($env:HUB_TTS_VOICE) } catch { } }
    $speaker.SetOutputToWaveFile($env:HUB_TTS_OUT)
    $speaker.Speak($env:HUB_TTS_TEXT)
} finally {
    $speaker.Dispose()
}
"""


class Engine(Protocol):
    name: str

    def synthesize(self, text: str, voice: str, out_path: Path) -> bool:
        """Write `text` as speech to `out_path`. True when the file holds audio."""
        ...


def _run(command: list[str], out_path: Path, *, stdin: str | None = None, env: dict[str, str] | None = None) -> bool:
    try:
        done = subprocess.run(
            command,
            input=None if stdin is None else stdin.encode("utf-8"),
            stdin=subprocess.DEVNULL if stdin is None else None,
            env=env,
            capture_output=True,
            timeout=ENGINE_TIMEOUT_SECONDS,
            creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        log.warning("speech engine %s failed: %s", command[0], error)
        return False
    if done.returncode != 0:
        log.warning("speech engine %s exited with %s: %s", command[0], done.returncode, done.stderr.decode("utf-8", "replace")[-300:])
        return False
    return out_path.exists() and out_path.stat().st_size > WAV_HEADER_BYTES


class WindowsSpeech:
    """The speech built into Windows, through PowerShell and System.Speech."""

    name = "windows"

    @staticmethod
    def available() -> bool:
        return sys.platform == "win32" and shutil.which("powershell") is not None

    def synthesize(self, text: str, voice: str, out_path: Path) -> bool:
        env = {**os.environ, "HUB_TTS_TEXT": text, "HUB_TTS_VOICE": voice, "HUB_TTS_OUT": str(out_path)}
        return _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _POWERSHELL_SCRIPT], out_path, env=env)


class Espeak:
    name = "espeak"

    @staticmethod
    def available() -> bool:
        return shutil.which("espeak-ng") is not None

    def synthesize(self, text: str, voice: str, out_path: Path) -> bool:
        command = ["espeak-ng", "-w", str(out_path), *(["-v", voice] if voice else []), "--stdin"]
        return _run(command, out_path, stdin=text)


class NullEngine:
    """Makes no audio, so the browser speaks."""

    name = "none"

    def synthesize(self, text: str, voice: str, out_path: Path) -> bool:
        return False


BROWSER_SPEAKS = "The overlay speaks with the browser's own voice."


def pick(choice: str) -> tuple[Engine, str]:
    """The engine for the `tts_engine` setting, and a line for the dev panel that says what was picked."""
    if choice == "none":
        return NullEngine(), f"Speech engines are switched off. {BROWSER_SPEAKS}"
    if choice in ("auto", "windows") and WindowsSpeech.available():
        return WindowsSpeech(), "Windows built-in speech."
    if choice in ("auto", "espeak") and Espeak.available():
        return Espeak(), f"espeak-ng at {shutil.which('espeak-ng')}."
    if choice == "auto":
        return NullEngine(), f"No speech engine found on this PC. {BROWSER_SPEAKS}"
    missing = "Windows built-in speech is" if choice == "windows" else "espeak-ng is"
    return NullEngine(), f"{missing} not available on this PC. {BROWSER_SPEAKS}"


def wav_seconds(path: Path) -> float | None:
    try:
        with wave.open(str(path), "rb") as audio:
            return audio.getnframes() / audio.getframerate()
    except (OSError, EOFError, wave.Error, ZeroDivisionError):
        return None
