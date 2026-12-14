import json
import signal
import socket
import threading

import pytest

from hub import cli
from live import forward, mediamtx, proc

pytestmark = pytest.mark.timeout(20)

TWITCH_KEY = "live_111_cliSECRETtwitch"
YOUTUBE_KEY = "yt12-cliS-ECRE-Tyou-tube"


def write_secrets(data_folder, **values):
    (data_folder / "secrets.env").write_text("".join(f"{name}={value}\n" for name, value in values.items()))


def test_targets_lists_names_and_whether_each_is_configured_never_a_key(data_folder, capsys):
    write_secrets(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY, KICK_STREAM_KEY="sk_kick_SECRET")
    assert cli.main(["live", "targets"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines() == [
        "twitch: configured",
        "kick: not configured (not set: KICK_STREAM_URL)",
        "youtube: not configured (not set: YOUTUBE_STREAM_KEY)",
    ], out
    assert TWITCH_KEY not in out and "sk_kick_SECRET" not in out, f"a key was printed: {out}"
    assert "rtmp" not in out, f"`hub live targets` shows names only, no addresses: {out}"


def test_status_without_a_status_file_fails_with_a_hint(capsys):
    assert cli.main(["live", "relay", "status"]) == 1
    assert "hub live relay up" in capsys.readouterr().err


def test_status_prints_the_file_as_a_table(data_folder, capsys):
    status = forward.Status(data_folder / "cache" / forward.STATUS_NAME, ["twitch", "youtube"])
    status.set("twitch", "up")
    status.set("youtube", "retrying", "Error opening output files: Connection refused")
    status.restarted("youtube")
    status.restarted("youtube")
    assert cli.main(["live", "relay", "status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["platform", "state", "since", "restarts", "last", "error"], lines[0]
    twitch, youtube = lines[1].split(), lines[2].split(maxsplit=4)
    assert twitch[:2] == ["twitch", "up"] and twitch[3] == "0", f"twitch row is {lines[1]!r}"
    assert youtube[:2] == ["youtube", "retrying"] and youtube[3] == "2", f"youtube row is {lines[2]!r}"
    assert youtube[4] == "Error opening output files: Connection refused", f"youtube row is {lines[2]!r}"
    assert len(lines) == 3, f"expected a header and two rows, got {lines}"
    assert lines[1].index("up") == lines[2].index("retrying") == lines[0].index("state"), f"the columns do not line up: {lines}"


def refuse_to_start(*_, **__):
    raise AssertionError("a program was started")


def test_up_with_no_configured_platform_starts_nothing_and_says_why(monkeypatch, capsys):
    monkeypatch.setattr(proc, "spawn", refuse_to_start)
    assert cli.main(["live", "relay", "up"]) == 1
    captured = capsys.readouterr()
    assert "no platform is configured" in captured.err, captured.err
    assert "twitch: not configured (not set: TWITCH_STREAM_KEY), skipped" in captured.out, captured.out


def test_up_without_mediamtx_points_at_the_install_command(data_folder, monkeypatch, capsys):
    write_secrets(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY)
    monkeypatch.setattr(proc, "spawn", refuse_to_start)
    monkeypatch.setattr(mediamtx, "find", lambda: None)
    monkeypatch.setattr(cli.importlib.import_module("live.cli").shutil, "which", lambda name: f"/usr/bin/{name}")
    assert cli.main(["live", "relay", "up"]) == 1
    assert "hub live relay install" in capsys.readouterr().err


def test_up_without_ffmpeg_says_so(data_folder, monkeypatch, capsys):
    write_secrets(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY)
    monkeypatch.setattr(proc, "spawn", refuse_to_start)
    monkeypatch.setattr(cli.importlib.import_module("live.cli").shutil, "which", lambda name: None)
    assert cli.main(["live", "relay", "up"]) == 1
    assert "ffmpeg is not on PATH" in capsys.readouterr().err


def test_up_on_a_port_that_is_taken_touches_no_file_and_starts_nothing(data_folder, monkeypatch, capsys):
    write_secrets(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY)
    monkeypatch.setattr(proc, "spawn", refuse_to_start)
    monkeypatch.setattr(mediamtx, "find", lambda: "/fake/mediamtx")
    monkeypatch.setattr(cli.importlib.import_module("live.cli").shutil, "which", lambda name: f"/fake/{name}")
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        (data_folder / "config.toml").write_text(f"[relay]\nrtmp_port = {port}\n")
        assert cli.main(["live", "relay", "up"]) == 1
    assert f"something already listens on 127.0.0.1:{port}" in capsys.readouterr().err
    assert not (data_folder / "cache").exists(), f"files were written: {sorted(p.name for p in (data_folder / 'cache').iterdir())}"


def test_a_free_port_is_not_reported_as_taken():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    assert not mediamtx.Relay("127.0.0.1", port, "live").taken(), f"port {port} has no listener but was reported as taken"


def test_install_failure_is_one_line_and_exit_code_1(monkeypatch, capsys):
    def fail():
        raise RuntimeError("mediamtx.tar.gz: SHA-256 is aaa, expected bbb; nothing was installed")

    monkeypatch.setattr(mediamtx, "install", fail)
    assert cli.main(["live", "relay", "install"]) == 1
    assert capsys.readouterr().err.strip() == "MediaMTX was not installed: mediamtx.tar.gz: SHA-256 is aaa, expected bbb; nothing was installed"


class FakeRelay:
    """`hub live relay up` with a fake MediaMTX and fake ffmpeg processes behind `proc.spawn`."""

    def __init__(self, data_folder, monkeypatch, fake_process, ffmpeg, server=None):
        write_secrets(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY, YOUTUBE_STREAM_KEY=YOUTUBE_KEY)
        (data_folder / "cache").mkdir()
        self.server = server or fake_process(hold=True)
        self.started = []
        lock = threading.Lock()

        def spawn(arguments, **options):
            with lock:
                self.started.append(arguments)
                if arguments[0] == "/fake/mediamtx":
                    options["stdout"].write(b"2026/12/12 20:00:00 ERR listen tcp 127.0.0.1:1935: bind: address already in use\n")
                    return self.server
                return ffmpeg(arguments, len([a for a in self.started if a[-1] == arguments[-1]]))

        monkeypatch.setattr(proc, "spawn", spawn)
        monkeypatch.setattr(mediamtx, "find", lambda: "/fake/mediamtx")
        monkeypatch.setattr(mediamtx.Relay, "taken", lambda self: False)
        monkeypatch.setattr(cli.importlib.import_module("live.cli").shutil, "which", lambda name: f"/fake/{name}")


def test_up_prints_one_line_per_state_change_and_stops_cleanly_on_a_signal(data_folder, monkeypatch, fake_process, capsys):
    before = {name: signal.getsignal(getattr(signal, name)) for name in ("SIGINT", "SIGTERM")}

    def ffmpeg(arguments, attempt):
        address = arguments[-1]
        if TWITCH_KEY in address:
            return fake_process(["total_size=4096", "progress=continue"], hold=True)
        if attempt == 1:
            return fake_process([f"[out#0/flv @ 0x1] Error opening output {address}: Connection refused", f"Error opening output file {address}."], code=145)
        # YouTube's second start, one second later: everything worth seeing has happened, so ask the command to end.
        signal.raise_signal(signal.SIGTERM)
        return fake_process(hold=True)

    relay = FakeRelay(data_folder, monkeypatch, fake_process, ffmpeg)
    assert cli.main(["live", "relay", "up"]) == 0, "a requested stop is a clean exit"
    captured = capsys.readouterr()
    printed = captured.out + captured.err
    lines = [line.split(" ", 1)[1] for line in captured.out.splitlines() if line[:2].isdigit()]
    assert "twitch up" in lines, f"no line for twitch going up: {lines}"
    assert "youtube retrying: Error opening output file rtmps://a.rtmps.youtube.com/***." in lines, f"no line for youtube failing: {lines}"
    assert sorted(lines[-2:]) == ["twitch stopped", "youtube stopped"], lines
    assert len(lines) == 4, f"expected exactly 4 state changes, got {lines}"
    assert captured.out.splitlines()[-1] == "relay stopped", captured.out
    assert "kick: not configured (not set: KICK_STREAM_URL, KICK_STREAM_KEY), skipped" in captured.out

    status_text = (data_folder / "cache" / forward.STATUS_NAME).read_text()
    status = json.loads(status_text)["targets"]
    assert {name: target["state"] for name, target in status.items()} == {"twitch": "stopped", "youtube": "stopped"}, status
    assert status["youtube"]["restarts"] == 1 and status["twitch"]["restarts"] == 0, status
    for key in (TWITCH_KEY, YOUTUBE_KEY):
        assert key not in printed, f"a stream key was printed:\n{printed}"
        assert key not in status_text, f"a stream key is in the status file:\n{status_text}"
        assert key not in (data_folder / "cache" / "mediamtx.yml").read_text(), "a stream key is in the MediaMTX config"

    assert relay.server.terminated, "MediaMTX was left running"
    assert relay.started[0] == ["/fake/mediamtx", str(data_folder / "cache" / "mediamtx.yml")], f"MediaMTX must start first, with its config: {relay.started[0]}"
    after = {name: signal.getsignal(getattr(signal, name)) for name in before}
    assert after == before, "the signal handlers were not put back"
    assert not [thread for thread in threading.enumerate() if thread.name.startswith("forward-")], "a forwarder thread is still alive"


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="no SIGHUP on Windows")
def test_up_leaves_an_ignored_signal_ignored_so_nohup_keeps_working(data_folder, monkeypatch, fake_process):
    seen = []

    def ffmpeg(arguments, attempt):
        seen.append(signal.getsignal(signal.SIGHUP))
        signal.raise_signal(signal.SIGHUP)
        signal.raise_signal(signal.SIGTERM)
        return fake_process(hold=True)

    earlier = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        FakeRelay(data_folder, monkeypatch, fake_process, ffmpeg)
        assert cli.main(["live", "relay", "up"]) == 0
        assert seen and all(handler is signal.SIG_IGN for handler in seen), f"SIGHUP was ignored before the command and handled during it: {seen}"
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN, "SIGHUP is no longer ignored after the command"
    finally:
        signal.signal(signal.SIGHUP, earlier)


def test_up_ends_with_code_1_and_mediamtx_s_words_when_mediamtx_dies(data_folder, monkeypatch, fake_process, capsys):
    held = []

    def ffmpeg(arguments, attempt):
        held.append(fake_process(["total_size=4096"], hold=True))
        return held[-1]

    FakeRelay(data_folder, monkeypatch, fake_process, ffmpeg, server=fake_process(code=1))
    assert cli.main(["live", "relay", "up"]) == 1
    captured = capsys.readouterr()
    assert "MediaMTX stopped with code 1" in captured.err, captured.err
    assert "address already in use" in captured.err, f"what MediaMTX said must be shown: {captured.err}"
    assert held and all(process.terminated for process in held), "forwarders were left running after the relay died"
    status = json.loads((data_folder / "cache" / forward.STATUS_NAME).read_text())["targets"]
    assert {target["state"] for target in status.values()} == {"stopped"}, status
