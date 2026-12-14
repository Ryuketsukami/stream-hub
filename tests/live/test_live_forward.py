import json
import subprocess
import threading
import time
from datetime import datetime

import pytest

from live import forward, mediamtx, proc
from live.targets import Target

pytestmark = pytest.mark.timeout(20)

SOURCE = "rtmp://127.0.0.1:1935/live"
KEY = "live_111_forwardSECRETxyz"
ADDRESS = f"rtmps://ingest.example.net/app/{KEY}"
TWITCH = Target("twitch", ADDRESS, KEY)

NO_STREAM = [
    "[in#0 @ 0x64664c1ae140] Error opening input: Input/output error",
    f"Error opening input file {SOURCE}.",
    "Error opening input files: Input/output error",
]
PLATFORM_DOWN = [
    "[tcp @ 0x5db25b1b7d80] Connection to tcp://ingest.example.net:443?tcp_nodelay=0 failed: Connection refused",
    f"[out#0/flv @ 0x5db25b1a6980] Error opening output {ADDRESS}: Connection refused",
    f"Error opening output file {ADDRESS}.",
]
DELIVERING = ["frame=60", "fps=0.00", "bitrate= 456.7kbits/s", "total_size=165623", "out_time=00:00:02.901000", "progress=continue"]
PLATFORM_DROPPED = [*DELIVERING, "[out#0/flv @ 0x5a4d9a0e1980] Error muxing a packet", "[out#0/flv @ 0x5a4d9a0e1980] Error closing file: Broken pipe"]


class Run:
    """Runs one forwarder over a list of fake ffmpeg processes, without threads or real waiting."""

    def __init__(self, tmp_path, processes, clock=time.monotonic):
        self.path = tmp_path / "relay-status.json"
        self.commands = []
        self.pauses = []
        self.at_pause = []
        self.announced = []
        queue = list(processes)

        def spawn(arguments):
            self.commands.append(arguments)
            return queue.pop(0)

        def pause(seconds):
            self.pauses.append(seconds)
            self.at_pause.append(self.target())
            return not queue

        status = forward.Status(self.path, ["twitch"], lambda *change: self.announced.append(change))
        self.at_start = self.target()
        forward.Forwarder(TWITCH, SOURCE, "ffmpeg", status, spawn, pause, clock).run()

    def text(self):
        return self.path.read_text(encoding="utf-8")

    def target(self):
        return json.loads(self.text())["targets"]["twitch"]

    @property
    def states(self):
        return [state for _, state, _ in self.announced]


def test_backoff_is_1_2_5_10_then_30_seconds():
    waits = [forward.backoff(failures) for failures in range(1, 9)]
    assert waits == [1, 2, 5, 10, 30, 30, 30, 30], f"backoff sequence is {waits}"


def test_a_platform_that_stays_down_is_retried_on_the_backoff_sequence(tmp_path, fake_process):
    run = Run(tmp_path, [fake_process(PLATFORM_DOWN, code=145) for _ in range(7)])
    assert run.pauses == [1, 2, 5, 10, 30, 30, 30], f"waits between attempts were {run.pauses}"
    assert len(run.commands) == 7, f"expected 7 ffmpeg starts, got {len(run.commands)}"
    assert [seen["restarts"] for seen in run.at_pause] == [0, 1, 2, 3, 4, 5, 6], "restarts counts each start after a failure"
    assert all(seen["state"] == "retrying" for seen in run.at_pause), f"states while down: {[s['state'] for s in run.at_pause]}"
    assert run.states == ["retrying", "stopped"], f"one line per change of state, got {run.states}"


def test_no_stream_on_the_relay_is_waiting_not_a_failure(tmp_path, fake_process):
    run = Run(tmp_path, [fake_process(NO_STREAM, code=251) for _ in range(4)])
    assert run.pauses == [forward.WAIT_POLL] * 4, f"waiting looks again every {forward.WAIT_POLL}s, got {run.pauses}"
    seen = run.at_pause[-1]
    assert seen["state"] == "waiting", f"state is {seen['state']!r}"
    assert seen["restarts"] == 0, f"looking for the stream is not a restart, got {seen['restarts']}"
    assert seen["last_error"] is None, f"a missing stream is not an error, got {seen['last_error']!r}"
    assert run.states == ["stopped"], f"waiting was already the state, so nothing new to announce before the stop: {run.states}"


def test_it_starts_as_waiting_before_anything_runs(tmp_path, fake_process):
    run = Run(tmp_path, [fake_process(NO_STREAM, code=251)])
    assert run.at_start["state"] == "waiting" and run.at_start["restarts"] == 0, run.at_start


def test_delivering_data_is_up_and_the_stream_ending_is_waiting_again(tmp_path, fake_process):
    run = Run(tmp_path, [fake_process(DELIVERING, code=0), fake_process(NO_STREAM, code=251)])
    assert run.states == ["up", "waiting", "stopped"], f"states were {run.states}"
    assert run.pauses == [forward.WAIT_POLL, forward.WAIT_POLL], f"waits were {run.pauses}"
    assert run.target()["restarts"] == 0, "the stream ending is not the platform's failure"


@pytest.mark.parametrize("line", ["total_size=0", "total_size=N/A", "total_size=", "frame=0", "progress=continue"])
def test_progress_without_bytes_sent_is_not_up(tmp_path, fake_process, line):
    run = Run(tmp_path, [fake_process([line, "progress=continue"], code=0)])
    assert "up" not in run.states, f"{line!r} was taken as delivering; states {run.states}"


def test_a_platform_that_drops_mid_stream_is_retrying_with_the_reason(tmp_path, fake_process):
    run = Run(tmp_path, [fake_process(PLATFORM_DROPPED, code=224), fake_process(DELIVERING, code=0)])
    assert run.states == ["up", "retrying", "up", "waiting", "stopped"], f"states were {run.states}"
    assert run.pauses[0] == 1, f"the first retry waits 1 second, waited {run.pauses[0]}"
    assert run.at_pause[0]["last_error"] == "Error closing file: Broken pipe", (
        f"the reason is ffmpeg's last line without its '[part @ address]' prefix, got {run.at_pause[0]['last_error']!r}"
    )
    assert run.target()["restarts"] == 1, f"restarted once, counted {run.target()['restarts']}"
    assert run.target()["last_error"] is not None, "the last error stays readable after the platform is back"


@pytest.mark.parametrize("speaker", ["[out#0/flv @ 0x5a4d9a0e1980] ", "[out#0/flv @ 000001D2A8E6F040] ", "[rtmp @ 000001d2a8e6f040] ", ""])
def test_the_reason_drops_ffmpeg_s_speaker_prefix_in_the_linux_and_the_windows_form(tmp_path, fake_process, speaker):
    run = Run(tmp_path, [fake_process([f"{speaker}Error closing file: Broken pipe"], code=224)])
    assert run.at_pause[0]["last_error"] == "Error closing file: Broken pipe", f"prefix {speaker!r} gave {run.at_pause[0]['last_error']!r}"


def test_a_status_file_that_cannot_be_written_does_not_stop_the_forwarding(tmp_path, fake_process, monkeypatch):
    def refuse(source, target):
        raise PermissionError(13, "Access is denied", str(target))

    monkeypatch.setattr(forward.os, "replace", refuse)
    monkeypatch.setattr(forward.time, "sleep", lambda seconds: None)
    announced, started = [], []
    queue = [fake_process(PLATFORM_DROPPED, code=224), fake_process(DELIVERING, code=0)]

    def spawn(arguments):
        started.append(arguments)
        return queue.pop(0)

    status = forward.Status(tmp_path / "relay-status.json", ["twitch"], lambda name, state, error: announced.append(state))
    forward.Forwarder(TWITCH, SOURCE, "ffmpeg", status, spawn, pause=lambda seconds: not queue).run()
    assert len(started) == 2, f"ffmpeg was started {len(started)} times; a failed status write must not end the forwarder"
    assert announced == ["up", "retrying", "up", "waiting", "stopped"], f"states were {announced}"


def test_a_forwarder_that_ends_on_an_unexpected_error_does_not_leave_its_ffmpeg_running(tmp_path, fake_process):
    running = fake_process(DELIVERING, hold=True)

    def announce(name, state, error):
        if state == "up":
            raise RuntimeError("the announcer broke")

    status = forward.Status(tmp_path / "relay-status.json", ["twitch"], announce)
    with pytest.raises(RuntimeError, match="the announcer broke"):
        forward.Forwarder(TWITCH, SOURCE, "ffmpeg", status, lambda arguments: running).run()
    assert running.killed, "ffmpeg kept sending with nobody watching it"
    assert json.loads((tmp_path / "relay-status.json").read_text())["targets"]["twitch"]["state"] == "stopped"


def test_ffmpeg_dying_without_a_word_still_gives_a_reason(tmp_path, fake_process):
    run = Run(tmp_path, [fake_process([], code=137)])
    assert run.at_pause[0]["state"] == "retrying"
    assert run.at_pause[0]["last_error"] == "ffmpeg ended with code 137", run.at_pause[0]["last_error"]


def test_a_failure_after_waiting_starts_the_backoff_at_1_again(tmp_path, fake_process):
    down = lambda: fake_process(PLATFORM_DOWN, code=145)  # noqa: E731
    run = Run(tmp_path, [down(), down(), down(), fake_process(NO_STREAM, code=251), down(), down()])
    assert run.pauses == [1, 2, 5, forward.WAIT_POLL, 1, 2], f"waits were {run.pauses}"


def test_the_backoff_starts_over_only_after_a_long_enough_delivery(tmp_path, fake_process):
    down = lambda: fake_process(PLATFORM_DOWN, code=145)  # noqa: E731
    dropped = lambda: fake_process(PLATFORM_DROPPED, code=224)  # noqa: E731
    # The clock is read when a forwarder first delivers and again when it ends.
    readings = iter([100.0, 100.0 + forward.STABLE_AFTER - 0.1, 500.0, 500.0 + forward.STABLE_AFTER])
    run = Run(tmp_path, [down(), down(), dropped(), dropped(), down()], clock=lambda: next(readings))
    assert run.pauses == [1, 2, 5, 1, 2], (
        f"waits were {run.pauses}: a delivery just under {forward.STABLE_AFTER}s keeps the backoff going (5), "
        "one that lasted long enough starts it over (1)"
    )


def test_the_key_never_reaches_the_status_file_or_the_announcements(tmp_path, fake_process):
    loud = [
        f"[out#0/flv @ 0x1] Error opening output {ADDRESS}?token={KEY}: Connection refused",
        f"[rtmp @ 0x2] Server said: key {KEY} is not valid",
        f"Error opening output file {ADDRESS}.",
    ]
    for last in range(len(loud)):
        said = loud[: last + 1]
        run = Run(tmp_path, [fake_process(said, code=1), fake_process([*DELIVERING, *said], code=1)])
        everything = run.text() + repr(run.announced) + repr(run.at_pause)
        assert KEY not in everything, f"the key survived when ffmpeg's last line was {said[-1]!r}: {everything}"
        assert run.at_pause[0]["last_error"], "the error itself must still be reported"
    assert run.at_pause[0]["last_error"] == "Error opening output file rtmps://ingest.example.net/***.", run.at_pause[0]["last_error"]


def test_a_very_long_error_is_cut(tmp_path, fake_process):
    run = Run(tmp_path, [fake_process(["x" * 5000], code=1)])
    assert len(run.at_pause[0]["last_error"]) == 300, len(run.at_pause[0]["last_error"])


def test_the_status_file_holds_state_since_restarts_and_last_error_per_target(tmp_path, fake_process):
    run = Run(tmp_path, [fake_process(PLATFORM_DOWN, code=145), fake_process(PLATFORM_DOWN, code=145)])
    status = json.loads(run.text())
    assert set(status) == {"updated_at", "targets"}, f"top-level keys are {sorted(status)}"
    assert set(status["targets"]) == {"twitch"}
    twitch = status["targets"]["twitch"]
    assert set(twitch) == {"state", "since", "restarts", "last_error"}, f"target keys are {sorted(twitch)}"
    assert twitch["state"] == "stopped", f"the run has ended, state is {twitch['state']!r}"
    assert twitch["restarts"] == 1
    assert twitch["last_error"] == "Error opening output file rtmps://ingest.example.net/***."
    for stamp in (twitch["since"], status["updated_at"]):
        assert datetime.fromisoformat(stamp).utcoffset() is not None, f"{stamp!r} is not a time with its zone"
    assert not (tmp_path / "relay-status.json.part").exists(), "the half-written file must not be left behind"


def test_since_moves_only_when_the_state_changes(tmp_path, monkeypatch):
    stamps = iter(f"2026-12-12T20:00:{second:02d}+00:00" for second in range(60))
    monkeypatch.setattr(forward, "_now", lambda: next(stamps))
    path = tmp_path / "relay-status.json"
    status = forward.Status(path, ["twitch", "kick"])
    read = lambda name: json.loads(path.read_text())["targets"][name]  # noqa: E731

    status.set("twitch", "retrying", "first error")
    since = read("twitch")["since"]
    status.set("twitch", "retrying", "second error")
    status.restarted("twitch")
    again = read("twitch")
    assert again["since"] == since, f"since moved from {since} to {again['since']} without a change of state"
    assert again["last_error"] == "second error" and again["restarts"] == 1, again
    status.set("twitch", "up")
    assert read("twitch")["since"] > since, "since must move when the state changes"
    assert read("twitch")["last_error"] == "second error", "going up keeps the last error"
    assert read("kick") == {"state": "waiting", "since": "2026-12-12T20:00:00+00:00", "restarts": 0, "last_error": None}, (
        f"another target was touched: {read('kick')}"
    )


def test_setting_the_same_state_again_does_not_rewrite_the_file(tmp_path):
    path = tmp_path / "relay-status.json"
    status = forward.Status(path, ["twitch"])
    status.set("twitch", "up")
    before = path.stat().st_mtime_ns
    time.sleep(0.02)
    status.set("twitch", "up")
    assert path.stat().st_mtime_ns == before, "the file is written on changes only"


def test_the_command_copies_and_never_encodes():
    arguments = forward.command("/usr/bin/ffmpeg", SOURCE, ADDRESS)
    assert arguments[0] == "/usr/bin/ffmpeg"
    assert arguments[-1] == ADDRESS, f"the platform address must be the output, last: {arguments}"
    assert arguments[arguments.index("-i") + 1] == SOURCE, f"the relay must be the input: {arguments}"
    after_input = arguments[arguments.index("-i") + 2 :]
    assert after_input[:4] == ["-c", "copy", "-f", "flv"], f"output options are {after_input}"
    for option in ("-c:v", "-c:a", "-vcodec", "-acodec", "-b:v", "-vf", "-preset"):
        assert option not in arguments, f"{option} would re-encode or reshape the stream: {arguments}"
    assert "-nostdin" in arguments, "ffmpeg must not read the terminal"


def test_ffmpeg_that_cannot_be_started_ends_the_forwarder_as_stopped_with_the_reason(tmp_path):
    path = tmp_path / "relay-status.json"
    status = forward.Status(path, ["twitch"])

    def spawn(arguments):
        raise FileNotFoundError(2, "No such file or directory", f"ffmpeg {ADDRESS}")

    forward.Forwarder(TWITCH, SOURCE, "ffmpeg", status, spawn).run()
    twitch = json.loads(path.read_text())["targets"]["twitch"]
    assert twitch["state"] == "stopped", twitch
    assert twitch["last_error"].startswith("FileNotFoundError"), twitch
    assert KEY not in path.read_text(), "the key came through the error text"


class Platforms:
    """A fake process factory for the supervisor: each platform plays its own script."""

    def __init__(self, scripts):
        self._scripts = {address: list(processes) for address, processes in scripts.items()}
        self._lock = threading.Lock()
        self.started = {address: [] for address in scripts}

    def __call__(self, arguments):
        address = arguments[-1]
        with self._lock:
            process = self._scripts[address].pop(0)
            self.started[address].append(process)
            return process


def wait_for(what, check, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.02)
    raise AssertionError(f"timed out after {seconds}s waiting for {what}")


def test_one_platform_dropping_restarts_only_that_forwarder(tmp_path, fake_process):
    youtube = Target("youtube", "rtmps://a.example.net/live2/yt-SECRET", "yt-SECRET")
    kick = Target("kick", "rtmps://k.example.net/app/kick-SECRET", "kick-SECRET")
    platforms = Platforms(
        {
            TWITCH.address: [fake_process(DELIVERING, hold=True)],
            kick.address: [fake_process(DELIVERING, hold=True)],
            youtube.address: [fake_process(PLATFORM_DROPPED, code=224), fake_process(DELIVERING, hold=True)],
        }
    )
    path = tmp_path / "relay-status.json"
    announced = []
    supervisor = forward.Supervisor([TWITCH, kick, youtube], SOURCE, "ffmpeg", path, lambda *change: announced.append(change), platforms)
    read = lambda: json.loads(path.read_text())["targets"]  # noqa: E731
    supervisor.start()
    try:
        wait_for("youtube to show as retrying", lambda: ("youtube", "retrying") in [change[:2] for change in announced])
        during = read()
        assert during["twitch"]["state"] == "up" and during["kick"]["state"] == "up", f"the others were disturbed: {during}"
        wait_for("youtube to be up again after its 1 second backoff", lambda: read()["youtube"]["state"] == "up" and read()["youtube"]["restarts"] == 1)
        after = read()
        assert len(platforms.started[TWITCH.address]) == 1, f"twitch was started {len(platforms.started[TWITCH.address])} times"
        assert len(platforms.started[kick.address]) == 1, f"kick was started {len(platforms.started[kick.address])} times"
        assert len(platforms.started[youtube.address]) == 2, f"youtube was started {len(platforms.started[youtube.address])} times"
        assert after["twitch"] == during["twitch"] and after["kick"] == during["kick"], f"the others changed: {during} -> {after}"
        assert not platforms.started[TWITCH.address][0].terminated, "twitch's ffmpeg was stopped when youtube dropped"
    finally:
        supervisor.stop()
    final = read()
    assert {name: target["state"] for name, target in final.items()} == {"twitch": "stopped", "kick": "stopped", "youtube": "stopped"}, final
    for address, processes in platforms.started.items():
        assert processes[-1].terminated, f"the ffmpeg for {address.rsplit('/', 1)[0]} was not asked to end"
    for secret in (KEY, "yt-SECRET", "kick-SECRET"):
        assert secret not in path.read_text() + repr(announced), f"{secret} leaked"
    assert not [thread for thread in threading.enumerate() if thread.name.startswith("forward-")], "a forwarder thread is still alive"


def test_stop_during_a_backoff_wait_returns_at_once(tmp_path, fake_process):
    platforms = Platforms({TWITCH.address: [fake_process(PLATFORM_DOWN, code=145) for _ in range(5)]})
    path = tmp_path / "relay-status.json"
    supervisor = forward.Supervisor([TWITCH], SOURCE, "ffmpeg", path, None, platforms)
    supervisor.start()
    wait_for("the third failure, which waits 5 seconds", lambda: json.loads(path.read_text())["targets"]["twitch"]["restarts"] == 2)
    began = time.monotonic()
    supervisor.stop()
    took = time.monotonic() - began
    assert took < 1.0, f"stop took {took:.2f}s; it must not sit out the backoff"
    assert json.loads(path.read_text())["targets"]["twitch"]["state"] == "stopped"


def test_an_ffmpeg_that_ignores_the_request_to_end_is_killed(tmp_path, fake_process):
    hung = fake_process(DELIVERING, hold=True, deaf=True)
    path = tmp_path / "relay-status.json"
    supervisor = forward.Supervisor([TWITCH], SOURCE, "ffmpeg", path, None, Platforms({TWITCH.address: [hung]}))
    supervisor.start()
    wait_for("twitch to be up", lambda: json.loads(path.read_text())["targets"]["twitch"]["state"] == "up")
    supervisor.stop(grace=0.2)
    assert hung.terminated, "it must be asked first"
    assert hung.killed, "a hung ffmpeg was left running"
    assert json.loads(path.read_text())["targets"]["twitch"]["state"] == "stopped"


def test_a_stop_that_lands_before_the_first_start_runs_nothing(tmp_path):
    path = tmp_path / "relay-status.json"
    status = forward.Status(path, ["twitch"])

    def spawn(arguments):
        raise AssertionError("ffmpeg was started after stop")

    forwarder = forward.Forwarder(TWITCH, SOURCE, "ffmpeg", status, spawn)
    forwarder.stop()
    forwarder.run()
    assert json.loads(path.read_text())["targets"]["twitch"]["state"] == "stopped"


@pytest.mark.parametrize("windows", [True, False])
def test_children_never_get_a_console_window_on_windows(monkeypatch, tmp_path, windows):
    calls = []

    class Started:
        _handle = 7

    class FakeKernel:
        def AssignProcessToJobObject(self, job, handle):
            joined.append((job, handle))

    joined = []

    def popen(arguments, **options):
        calls.append((arguments, options))
        return Started()

    monkeypatch.setattr(proc, "WINDOWS", windows)
    monkeypatch.setattr(proc, "_job", None)
    monkeypatch.setattr(proc, "_job_that_dies_with_us", lambda: (FakeKernel(), "the job"))
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(mediamtx, "find", lambda: tmp_path / "mediamtx")
    forward.run_ffmpeg(["ffmpeg", "-i", SOURCE])
    mediamtx.start(tmp_path / "mediamtx.yml")
    assert len(calls) == 2, f"expected ffmpeg and MediaMTX to be started, got {len(calls)} starts"
    for arguments, options in calls:
        if windows:
            assert options.get("creationflags") == 0x08000000, f"{arguments[0]} would open a console window: {options}"
            assert "process_group" not in options, "process_group does not exist on Windows"
        else:
            assert "creationflags" not in options, f"creationflags is Windows only: {options}"
            assert options.get("process_group") == 0, f"{arguments[0]} would get the terminal's Ctrl+C: {options}"
        assert options.get("stdin") is subprocess.DEVNULL, f"{arguments[0]} must not read the terminal"
    expected = [("the job", 7)] * 2 if windows else []
    assert joined == expected, f"on Windows both children must join the job that ends them with the hub, got {joined}"
