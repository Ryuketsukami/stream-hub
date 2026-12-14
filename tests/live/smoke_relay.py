"""A run of the real relay that works on Windows and Linux. Not collected by pytest.

    uv run python tests/live/smoke_relay.py

It downloads MediaMTX, starts the relay with three stand-in platforms, and checks: all three get the
stream; one stand-in going away does not disturb the other two; it comes back by itself;
`hub live relay down` stops everything; and on Windows, a hard-killed hub takes its children with it.
Prints one line per step and exits 1 at the first failure.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import test_live_relay_integration as it  # noqa: E402

from live import mediamtx  # noqa: E402


def step(text: str) -> None:
    print(f"ok   {text}", flush=True)


def port_closed(port: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with socket.socket() as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) != 0:
                return True
        time.sleep(0.2)
    return False


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="streamhub-smoke-"))
    data = work / "data"
    data.mkdir()
    os.environ["STREAMHUB_DATA"] = str(work / "install")
    program = mediamtx.install()
    step(f"MediaMTX {mediamtx.VERSION} downloaded, checksum matched: {program.name}")
    os.environ["STREAMHUB_DATA"] = str(data)
    scene = it.Scene(work, data, program)
    try:
        stand_in_a = scene.start_stand_in("a", scene.port_a)
        stand_in_b = scene.start_stand_in("b", scene.port_b)
        relay = scene.start_relay()
        began = time.monotonic()
        scene.start_publisher()
        for name, address in scene.addresses.items():
            took, seen = it.seconds_until_readable(address, began, 30)
            assert took is not None, f"{name} never carried the stream; saw {seen}; relay printed:\n{scene.printed()}"
            step(f"{name} carries H.264 and AAC after {took:.1f}s")

        stand_in_b.kill()
        stand_in_b.wait(10)
        it.wait_until(lambda: (scene.states()["youtube"] == "retrying", scene.states()), 15, "youtube did not go to retrying")
        frames = it.video_times(scene.addresses["twitch"], 8)
        assert len(frames) > 150, f"twitch delivered only {len(frames)} frames in 8s while youtube was down"
        assert scene.states()["twitch"] == "up" and scene.states()["kick"] == "up", scene.states()
        step(f"youtube down: twitch kept delivering ({len(frames)} frames in 8s), states {scene.states()}")

        scene.start_stand_in("b", scene.port_b)
        took, seen = it.seconds_until_readable(scene.addresses["youtube"], time.monotonic(), 45)
        assert took is not None, f"youtube did not come back; saw {seen}"
        step(f"youtube back after {took:.1f}s, restarts {scene.status()['youtube']['restarts']}")

        env = {**os.environ, "STREAMHUB_DATA": str(data)}
        down = subprocess.run([sys.executable, "-m", "hub.cli", "live", "relay", "down"], env=env, capture_output=True, text=True, timeout=40)
        assert down.returncode == 0, f"`relay down` failed: {down.stdout}{down.stderr}"
        assert relay.wait(15) == 0, f"`relay up` ended with code {relay.returncode}"
        assert port_closed(scene.relay_port, 5), "the relay port still answers after `relay down`"
        step("`hub live relay down` stopped the relay cleanly (exit 0, port closed)")

        if os.name == "nt":
            relay = scene.start_relay()
            relay.kill()
            relay.wait(10)
            assert port_closed(scene.relay_port, 8), "MediaMTX outlived a hard-killed hub"
            step("a hard-killed hub took MediaMTX with it")

        printed = scene.printed() + "".join(scene.status_texts)
        for name, key in it.KEYS.items():
            assert key not in printed, f"the {name} key appears in what the relay printed or wrote"
        step("no stream key in anything printed or in the status file")
    finally:
        scene.stop_everything()
        shutil.rmtree(work, ignore_errors=True)
    print("PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as failure:
        print(f"FAIL {failure}")
        sys.exit(1)
