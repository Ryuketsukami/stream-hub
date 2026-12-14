import os
import stat
import subprocess
import sys
import wave

import pytest

from alerts import tts

EVIL = 'hi"; Remove-Item C:\\ -Recurse; $(calc) `whoami` \' | & <x>'


def write_wav(path, seconds=0.5, rate=8000):
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b"\x00\x00" * int(rate * seconds))


@pytest.fixture
def no_engines(monkeypatch):
    monkeypatch.setattr(tts.WindowsSpeech, "available", staticmethod(lambda: False))
    monkeypatch.setattr(tts.Espeak, "available", staticmethod(lambda: False))


@pytest.fixture
def fake_espeak(tmp_path, monkeypatch):
    """A stand-in `espeak-ng` on PATH that records how it was called and writes a real WAV."""
    if sys.platform == "win32":
        pytest.skip("the stand-in program is a shell script")
    folder = tmp_path / "bin"
    folder.mkdir()
    program = folder / "espeak-ng"
    program.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$@" > "{tmp_path}/args.txt"\n'
        f'cat > "{tmp_path}/stdin.txt"\n'
        f'[ -n "$FAKE_ESPEAK_FAILS" ] && exit 3\n'
        f'cp "{tmp_path}/sample.wav" "$2"\n'
    )
    program.chmod(program.stat().st_mode | stat.S_IEXEC)
    write_wav(tmp_path / "sample.wav")
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return tmp_path


def test_the_null_engine_makes_no_audio(tmp_path):
    out = tmp_path / "out.wav"
    assert tts.NullEngine().synthesize("hello", "", out) is False
    assert not out.exists()


def test_espeak_gets_the_text_on_stdin_and_writes_the_file(fake_espeak):
    out = fake_espeak / "out.wav"
    assert tts.Espeak.available(), "espeak-ng is on PATH, so it must count as available"
    assert tts.Espeak().synthesize(EVIL, "en-us", out) is True
    assert (fake_espeak / "stdin.txt").read_text() == EVIL, "the text must arrive unchanged"
    args = (fake_espeak / "args.txt").read_text().splitlines()
    assert args == ["-w", str(out), "-v", "en-us", "--stdin"], f"donation text must not be an argument: {args}"
    assert tts.wav_seconds(out) == pytest.approx(0.5)


def test_espeak_without_a_voice_passes_no_voice_flag(fake_espeak):
    assert tts.Espeak().synthesize("-v evil --help", "", fake_espeak / "out.wav")
    assert (fake_espeak / "args.txt").read_text().splitlines() == ["-w", str(fake_espeak / "out.wav"), "--stdin"]


def test_an_engine_that_fails_reports_no_audio(fake_espeak, monkeypatch):
    monkeypatch.setenv("FAKE_ESPEAK_FAILS", "1")
    out = fake_espeak / "out.wav"
    assert tts.Espeak().synthesize("hello", "", out) is False, "exit code 3 must count as no audio"


def test_an_engine_that_writes_an_empty_file_reports_no_audio(tmp_path, monkeypatch):
    out = tmp_path / "out.wav"

    def writes_only_a_header(command, **_):
        out.write_bytes(b"RIFF" + b"\x00" * 40)
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", writes_only_a_header)
    assert tts.Espeak().synthesize("hello", "", out) is False, "a 44 byte file is a header with no sound"


@pytest.mark.parametrize("error", [FileNotFoundError("gone"), subprocess.TimeoutExpired("x", 20), ValueError("embedded null")])
def test_an_engine_that_cannot_run_reports_no_audio(tmp_path, monkeypatch, error):
    def fails(*_, **__):
        raise error

    monkeypatch.setattr(subprocess, "run", fails)
    assert tts.Espeak().synthesize("hello", "", tmp_path / "out.wav") is False
    assert tts.WindowsSpeech().synthesize("hello", "", tmp_path / "out.wav") is False


def test_windows_speech_runs_hidden_and_keeps_the_text_out_of_the_command(tmp_path, monkeypatch):
    out = tmp_path / "out.wav"
    calls = []

    def fake_run(command, **options):
        calls.append((command, options))
        write_wav(out)
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "platform", "win32")
    assert tts.WindowsSpeech().synthesize(EVIL, "Microsoft Zira Desktop", out) is True

    command, options = calls[0]
    assert options["creationflags"] == 0x08000000, f"PowerShell must start with no window, got flags {options['creationflags']:#x}"
    assert command[:4] == ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
    script = command[4]
    assert "System.Speech" in script and "SetOutputToWaveFile" in script
    for piece in (EVIL, "Remove-Item", "Zira", str(out)):
        assert all(piece not in part for part in command), f"{piece!r} must travel in the environment, not in the command line"
    assert options["env"]["HUB_TTS_TEXT"] == EVIL
    assert options["env"]["HUB_TTS_VOICE"] == "Microsoft Zira Desktop"
    assert options["env"]["HUB_TTS_OUT"] == str(out)
    assert options.get("stdin") == subprocess.DEVNULL and options.get("input") is None


def test_other_systems_do_not_pass_the_windows_flag(fake_espeak):
    seen = {}
    real_run = subprocess.run

    def spy(command, **options):
        seen.update(options)
        return real_run(command, **options)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(subprocess, "run", spy)
        tts.Espeak().synthesize("hello", "", fake_espeak / "out.wav")
    assert seen["creationflags"] == 0, "creationflags other than 0 is an error outside Windows"


def test_windows_speech_is_only_available_on_windows(monkeypatch):
    monkeypatch.setattr(tts.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(sys, "platform", "linux")
    assert not tts.WindowsSpeech.available(), "PowerShell on Linux has no System.Speech"
    monkeypatch.setattr(sys, "platform", "win32")
    assert tts.WindowsSpeech.available()


def test_auto_prefers_windows_then_espeak_then_the_browser(monkeypatch):
    monkeypatch.setattr(tts.WindowsSpeech, "available", staticmethod(lambda: True))
    monkeypatch.setattr(tts.Espeak, "available", staticmethod(lambda: True))
    assert tts.pick("auto")[0].name == "windows"
    monkeypatch.setattr(tts.WindowsSpeech, "available", staticmethod(lambda: False))
    assert tts.pick("auto")[0].name == "espeak"
    monkeypatch.setattr(tts.Espeak, "available", staticmethod(lambda: False))
    engine, note = tts.pick("auto")
    assert engine.name == "none" and "No speech engine found" in note and "browser" in note, note


def test_a_named_engine_is_used_only_when_it_is_there(monkeypatch, no_engines):
    for choice, said in (("windows", "Windows built-in speech is not available"), ("espeak", "espeak-ng is not available")):
        engine, note = tts.pick(choice)
        assert engine.name == "none" and said in note, f"{choice}: {note}"
    monkeypatch.setattr(tts.WindowsSpeech, "available", staticmethod(lambda: True))
    assert tts.pick("espeak")[0].name == "none", "asking for espeak must not hand back Windows speech"
    assert tts.pick("windows")[0].name == "windows"


def test_none_switches_engines_off_even_when_one_is_there(monkeypatch):
    monkeypatch.setattr(tts.WindowsSpeech, "available", staticmethod(lambda: True))
    engine, note = tts.pick("none")
    assert engine.name == "none" and "switched off" in note


def test_wav_seconds_of_something_that_is_not_audio(tmp_path):
    (tmp_path / "junk.wav").write_bytes(b"not audio")
    assert tts.wav_seconds(tmp_path / "junk.wav") is None
    assert tts.wav_seconds(tmp_path / "missing.wav") is None
