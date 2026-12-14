"""The relay with the real programs: MediaMTX from `install()`, ffmpeg and ffprobe from this machine.

Two more MediaMTX instances stand in for the platforms. Nothing leaves this machine.
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from live import forward, mediamtx

pytestmark = [pytest.mark.integration, pytest.mark.skipif(sys.platform != "linux", reason="uses /proc and POSIX signals")]

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
KEYS = {
    "twitch": "live_904117_tWiTcHsEcReT0a1b2c3d4",
    "kick": "sk_us-west-2_kIcKsEcReT5e6f7g8h9",
    "youtube": "yt9a-yOuT-uBeS-eCrE-t0j1k",
}
STAND_IN_CONFIG = """logLevel: info
rtmp: true
rtmpAddress: "127.0.0.1:{port}"
rtsp: false
hls: false
webrtc: false
srt: false
moq: false
paths:
  all_others:
"""


@pytest.fixture(scope="session")
def installed_mediamtx(request):
    """MediaMTX from `install()`, kept in the pytest cache so that it is downloaded once, not on every run."""
    keep = request.config.cache.mkdir("live-mediamtx")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STREAMHUB_DATA", str(keep))
        program = mediamtx.install()
    version = subprocess.run([str(program), "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
    assert version == f"v{mediamtx.VERSION}", f"install() gave {version!r}, pinned is v{mediamtx.VERSION}"
    return program


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def listening(port):
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def wait_until(check, seconds, message):
    """Poll `check`, which returns (done, what it saw). On timeout fail with `message` and the last thing seen."""
    began = time.monotonic()
    seen = None
    while time.monotonic() - began < seconds:
        done, seen = check()
        if done:
            return time.monotonic() - began
        time.sleep(0.2)
    raise AssertionError(f"{message}: timed out after {seconds}s; last seen: {seen}")


def codecs(address):
    done = subprocess.run(
        [FFPROBE, "-v", "error", "-rw_timeout", "5000000", "-show_entries", "stream=codec_name", "-of", "csv=p=0", address],
        capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    return set(done.stdout.split())


def seconds_until_readable(address, began, limit):
    """Seconds from `began` until ffprobe sees H.264 video and AAC sound at the address, or None after `limit`."""
    seen = set()
    while time.monotonic() - began < limit:
        seen = codecs(address)
        if {"h264", "aac"} <= seen:
            return time.monotonic() - began, seen
        time.sleep(0.25)
    return None, seen


def video_times(address, seconds):
    """Read the address for that many seconds of stream and return the time of every video frame received."""
    done = subprocess.run(
        [FFPROBE, "-v", "error", "-rw_timeout", "5000000", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
         "-of", "csv=p=0", "-read_intervals", f"%+{seconds}", address],
        capture_output=True, text=True, timeout=seconds + 30,
    )  # fmt: skip
    return sorted(float(value) for value in done.stdout.replace(",", " ").split() if value != "N/A")


def processes_mentioning(*needles):
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            words = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if any(needle in words for needle in needles):
            found.append(f"{entry.name}: {words.strip()}")
    return found


class Scene:
    """One temporary data folder, the two stand-in platforms, and every process started around them."""

    def __init__(self, tmp_path, data_folder, program):
        self.tmp = tmp_path
        self.data = data_folder
        self.program = program
        self.relay_port, self.port_a, self.port_b = free_port(), free_port(), free_port()
        self.relay_address = f"rtmp://127.0.0.1:{self.relay_port}/live"
        self.addresses = {
            "twitch": f"rtmp://127.0.0.1:{self.port_a}/twitch/{KEYS['twitch']}",
            "kick": f"rtmp://127.0.0.1:{self.port_a}/kick/{KEYS['kick']}",
            "youtube": f"rtmp://127.0.0.1:{self.port_b}/youtube/{KEYS['youtube']}",
        }
        self.running = []
        self.status_texts = []
        self.out_path = tmp_path / "relay-up.out"

        (data_folder / "cache" / "bin").mkdir(parents=True)
        shutil.copy2(program, data_folder / "cache" / "bin" / program.name)
        (data_folder / "config.toml").write_text(
            f'[relay]\nrtmp_port = {self.relay_port}\n'
            f'[platforms.twitch]\ningest = "rtmp://127.0.0.1:{self.port_a}/twitch"\n'
            f'[platforms.youtube]\ningest = "rtmp://127.0.0.1:{self.port_b}/youtube"\n'
        )
        (data_folder / "secrets.env").write_text(
            f"TWITCH_STREAM_KEY={KEYS['twitch']}\n"
            f"KICK_STREAM_URL=rtmp://127.0.0.1:{self.port_a}/kick\n"
            f"KICK_STREAM_KEY={KEYS['kick']}\n"
            f"YOUTUBE_STREAM_KEY={KEYS['youtube']}\n"
        )

    def start(self, arguments, log_name, **options):
        with (self.tmp / log_name).open("ab") as log:
            process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **options)
        self.running.append(process)
        return process

    def start_stand_in(self, name, port):
        config = self.tmp / f"stand-in-{name}.yml"
        config.write_text(STAND_IN_CONFIG.format(port=port))
        process = self.start([str(self.program), str(config)], f"stand-in-{name}.log")
        wait_until(lambda: (listening(port), process.poll()), 10, f"stand-in {name} did not listen on port {port}")
        return process

    def start_relay(self):
        env = {name: value for name, value in os.environ.items() if not name.endswith(("_STREAM_KEY", "_STREAM_URL"))}
        env["STREAMHUB_DATA"] = str(self.data)
        process = self.start([sys.executable, "-u", "-m", "hub.cli", "live", "relay", "up"], self.out_path.name, env=env)
        wait_until(lambda: (listening(self.relay_port), self.printed()), 10, f"the relay did not listen on port {self.relay_port}")
        return process

    def start_publisher(self):
        return self.start(
            [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-re",
             "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
             "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-g", "30", "-b:v", "800k",
             "-c:a", "aac", "-b:a", "96k", "-f", "flv", self.relay_address],
            "publisher.log",
        )  # fmt: skip

    def printed(self):
        return self.out_path.read_text(encoding="utf-8", errors="replace") if self.out_path.exists() else ""

    def status(self):
        text = (self.data / "cache" / forward.STATUS_NAME).read_text(encoding="utf-8")
        self.status_texts.append(text)
        return json.loads(text)["targets"]

    def states(self):
        return {name: target["state"] for name, target in self.status().items()}

    def stop_everything(self):
        for process in reversed(self.running):
            if process.poll() is None:
                process.kill()
            process.wait(10)


@pytest.fixture
def scene(tmp_path, data_folder, installed_mediamtx):
    made = Scene(tmp_path, data_folder, installed_mediamtx)
    yield made
    made.stop_everything()


@pytest.mark.timeout(240)
def test_one_stream_reaches_three_platforms_and_survives_one_of_them_dropping(scene):
    measured = {}
    stand_in_a = scene.start_stand_in("a", scene.port_a)
    stand_in_b = scene.start_stand_in("b", scene.port_b)
    relay = scene.start_relay()
    time.sleep(1.5 * forward.WAIT_POLL)
    idle = scene.status()
    assert {name: (target["state"], target["restarts"]) for name, target in idle.items()} == {
        "twitch": ("waiting", 0), "kick": ("waiting", 0), "youtube": ("waiting", 0)
    }, f"before any stream every target must be waiting and never restarted, got {idle}; the command printed:\n{scene.printed()}"  # fmt: skip
    assert "retrying" not in scene.printed(), f"a missing stream was taken for a platform failure:\n{scene.printed()}"

    # a. Within 20 seconds all three stand-in addresses carry H.264 video and AAC sound.
    publisher = scene.start_publisher()
    began = time.monotonic()
    with ThreadPoolExecutor(3) as pool:
        probes = {name: pool.submit(seconds_until_readable, address, began, 20) for name, address in scene.addresses.items()}
    arrived = {name: probe.result() for name, probe in probes.items()}
    late = {name: sorted(seen) for name, (took, seen) in arrived.items() if took is None}
    assert not late, (
        f"step a: no readable H.264 + AAC stream within 20s at {sorted(late)}; ffprobe saw {late}; "
        f"status {scene.states()}; the command printed:\n{scene.printed()}"
    )
    measured["a_seconds_until_readable"] = {name: round(took, 1) for name, (took, _) in arrived.items()}
    wait_until(lambda: (set(scene.states().values()) == {"up"}, scene.states()), 10, "step a: the streams are readable but the status file does not show all three as up")
    assert processes_mentioning(*KEYS.values()), "the stream keys are not in use by any process, so the checks below would prove nothing"
    before_drop = scene.status()

    # b. The platform behind youtube goes away. The other two keep delivering for at least 10 more seconds.
    stand_in_b.terminate()
    stand_in_b.wait(10)
    dropped = time.monotonic()
    with ThreadPoolExecutor(2) as pool:
        frames = {name: pool.submit(video_times, scene.addresses[name], 12) for name in ("twitch", "kick")}
        measured["b_seconds_until_youtube_retrying"] = round(
            wait_until(
                lambda: (scene.states() == {"twitch": "up", "kick": "up", "youtube": "retrying"}, scene.states()),
                10,
                "step b: the status file never showed youtube retrying with twitch and kick up",
            ),
            1,
        )
    watched = time.monotonic() - dropped
    measured["b_watched_seconds"] = round(watched, 1)
    for name, reading in frames.items():
        times = reading.result()
        assert len(times) >= 2, f"step b: {name} delivered {len(times)} video frames after youtube dropped"
        span = times[-1] - times[0]
        widest_gap = max(later - earlier for earlier, later in zip(times, times[1:]))
        assert span >= 10, f"step b: {name} delivered only {span:.1f}s of new video after youtube dropped ({len(times)} frames)"
        assert widest_gap < 1.0, f"step b: {name} had a gap of {widest_gap:.2f}s in its video after youtube dropped"
        assert len(times) >= 270, f"step b: {name} delivered {len(times)} frames in {span:.1f}s, expected about 30 a second"
        measured[f"b_{name}"] = {"frames": len(times), "seconds_of_video": round(span, 1), "widest_gap": round(widest_gap, 3)}
    assert watched >= 10, f"step b: the other two were watched for only {watched:.1f}s"
    during = scene.status()
    assert {name: target["state"] for name, target in during.items()} == {"twitch": "up", "kick": "up", "youtube": "retrying"}, (
        f"step b: after {watched:.1f}s the states are {during}"
    )
    for name in ("twitch", "kick"):
        assert during[name] == before_drop[name], f"step b: {name} was restarted or changed when youtube dropped: {before_drop[name]} -> {during[name]}"
    assert during["youtube"]["last_error"], f"step b: youtube is retrying without a reason: {during['youtube']}"
    assert during["youtube"]["restarts"] >= 1, f"step b: youtube was not tried again in {watched:.1f}s: {during['youtube']}"

    # c. The platform comes back. youtube carries the stream again, and the publisher was never restarted.
    stand_in_b = scene.start_stand_in("b", scene.port_b)
    back = time.monotonic()
    took, seen = seconds_until_readable(scene.addresses["youtube"], back, 60)
    assert took is not None, (
        f"step c: youtube did not carry a readable stream within 60s of its platform returning; ffprobe saw {sorted(seen)}; status {scene.status()}"
    )
    measured["c_seconds_until_youtube_readable_again"] = round(took, 1)
    assert publisher.poll() is None, f"step c: the publisher ended with code {publisher.returncode}; it must run through the whole test"
    wait_until(lambda: (scene.states()["youtube"] == "up", scene.states()), 10, "step c: youtube is readable again but the status file does not show it as up")
    recovered = scene.status()
    assert recovered["youtube"]["restarts"] > before_drop["youtube"]["restarts"], (
        f"step c: youtube's restart count did not go up: {before_drop['youtube']['restarts']} -> {recovered['youtube']['restarts']}"
    )
    measured["c_youtube_restarts"] = recovered["youtube"]["restarts"]
    for name in ("twitch", "kick"):
        assert recovered[name] == before_drop[name], f"step c: {name} changed while youtube recovered: {before_drop[name]} -> {recovered[name]}"

    # d. The publisher stops. Every forwarder goes back to waiting and the command keeps running.
    publisher.terminate()
    publisher.wait(10)
    measured["d_seconds_until_all_waiting"] = round(
        wait_until(
            lambda: (set(scene.states().values()) == {"waiting"}, scene.states()),
            15,
            "step d: the forwarders did not all go back to waiting after the publisher stopped",
        ),
        1,
    )
    time.sleep(2 * forward.WAIT_POLL)
    assert relay.poll() is None, f"step d: the command ended with code {relay.returncode} after the publisher stopped; it printed:\n{scene.printed()}"
    assert "Traceback" not in scene.printed(), f"step d: the command printed a traceback:\n{scene.printed()}"
    idle = scene.status()
    assert {name: target["state"] for name, target in idle.items()} == {"twitch": "waiting", "kick": "waiting", "youtube": "waiting"}, (
        f"step d: the states did not stay at waiting: {idle}"
    )
    for name in ("twitch", "kick"):
        assert idle[name]["restarts"] == 0, f"step d: the stream ending was counted as a failure of {name}: {idle[name]}"
    assert processes_mentioning(str(scene.data / "cache" / "mediamtx.yml")), "step d: the relay's MediaMTX is no longer running"

    # e. Shutdown leaves no child process behind.
    relay.send_signal(signal.SIGINT)
    stopping = time.monotonic()
    try:
        code = relay.wait(15)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"step e: the command was still running 15s after Ctrl+C; it printed:\n{scene.printed()}") from None
    measured["e_seconds_to_stop"] = round(time.monotonic() - stopping, 2)
    assert code == 0, f"step e: the command ended with code {code} after Ctrl+C; it printed:\n{scene.printed()}"
    left = processes_mentioning(str(scene.data), scene.relay_address)
    assert not left, f"step e: processes left running after shutdown: {left}"
    final = scene.status()
    assert {target["state"] for target in final.values()} == {"stopped"}, f"step e: the status file does not show everything stopped: {final}"
    assert scene.printed().splitlines()[-1] == "relay stopped", f"step e: the last line printed was {scene.printed().splitlines()[-1]!r}"

    # The stream keys appear nowhere: not in what the command printed, not in any status file it wrote,
    # not in anything else under data/cache.
    printed = scene.printed()
    for name in ("twitch", "kick", "youtube"):
        assert f"{name} up" in printed, f"the command never printed a line for {name} going up:\n{printed}"
    assert "youtube retrying: " in printed, f"the command never printed why youtube was retrying:\n{printed}"
    written = {
        str(path.relative_to(scene.data / "cache")): path.read_bytes()
        for path in (scene.data / "cache").rglob("*")
        if path.is_file() and path.parent.name != "bin"
    }
    assert forward.STATUS_NAME in written and "mediamtx.yml" in written, f"expected files are missing from data/cache: {sorted(written)}"
    for name, key in KEYS.items():
        assert key not in printed, f"the {name} stream key was printed by the command:\n{printed}"
        leaked = [text for text in scene.status_texts if key in text]
        assert not leaked, f"the {name} stream key was written to the status file:\n{leaked[0]}"
        holding = [path for path, content in written.items() if key.encode() in content]
        assert not holding, f"the {name} stream key is in data/cache files: {holding}"
    assert stand_in_a.poll() is None, "the stand-in for twitch and kick died during the test, so the run proves less than it claims"
    measured["status_files_read"] = len(scene.status_texts)
    print(f"MEASURED {json.dumps(measured)}")


@pytest.mark.timeout(60)
def test_a_second_start_on_the_same_port_ends_at_once_and_leaves_the_running_relay_s_files_alone(scene):
    first = scene.start_relay()
    status_path = scene.data / "cache" / forward.STATUS_NAME
    wait_until(lambda: (status_path.exists(), None), 10, "the first relay wrote no status file")
    before = {path.name: path.read_bytes() for path in (scene.data / "cache").iterdir() if path.is_file()}

    env = {name: value for name, value in os.environ.items() if not name.endswith(("_STREAM_KEY", "_STREAM_URL"))}
    env["STREAMHUB_DATA"] = str(scene.data)
    second = subprocess.run([sys.executable, "-m", "hub.cli", "live", "relay", "up"], env=env, capture_output=True, text=True, timeout=30)
    assert second.returncode == 1, f"the second start ended with code {second.returncode}; it printed:\n{second.stdout}{second.stderr}"
    assert f"something already listens on 127.0.0.1:{scene.relay_port}" in second.stderr, f"wrong reason:\n{second.stderr}"
    after = {path.name: path.read_bytes() for path in (scene.data / "cache").iterdir() if path.is_file()}
    assert after == before, f"the second start changed the first relay's files: {sorted(name for name in after if after[name] != before.get(name))}"
    assert first.poll() is None, f"the first relay ended with code {first.returncode} when a second was started"
    for key in KEYS.values():
        assert key not in second.stdout + second.stderr, "a stream key was printed"

    first.send_signal(signal.SIGTERM)
    assert first.wait(15) == 0, f"the first relay did not end cleanly on a termination signal; it printed:\n{scene.printed()}"
    left = processes_mentioning(str(scene.data), scene.relay_address)
    assert not left, f"processes left running: {left}"


@pytest.mark.timeout(60)
def test_mediamtx_failing_to_start_ends_the_command_with_its_reason_and_no_child_left(scene):
    # 192.0.2.1 is reserved for documentation, so no machine has it and MediaMTX cannot listen there.
    (scene.data / "config.toml").write_text(f'[relay]\nhost = "192.0.2.1"\nrtmp_port = {scene.relay_port}\n')
    env = {name: value for name, value in os.environ.items() if not name.endswith(("_STREAM_KEY", "_STREAM_URL"))}
    env["STREAMHUB_DATA"] = str(scene.data)
    (scene.data / "secrets.env").write_text(f"TWITCH_STREAM_KEY={KEYS['twitch']}\n")
    done = subprocess.run([sys.executable, "-m", "hub.cli", "live", "relay", "up"], env=env, capture_output=True, text=True, timeout=40)
    printed = done.stdout + done.stderr
    assert done.returncode == 1, f"expected exit code 1, got {done.returncode}; it printed:\n{printed}"
    assert "MediaMTX stopped with code 1" in done.stderr and "192.0.2.1" in done.stderr, f"MediaMTX's reason was not shown:\n{printed}"
    left = processes_mentioning(str(scene.data))
    assert not left, f"processes left running: {left}"
    assert KEYS["twitch"] not in printed, f"a stream key was printed:\n{printed}"
