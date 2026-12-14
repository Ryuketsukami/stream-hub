import os
import socket
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.timeout(40)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def answers(port):
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def hub(arguments, env, **options):
    return subprocess.run([sys.executable, "-m", "hub.cli", *arguments], env=env, capture_output=True, text=True, timeout=20, **options)


def test_stop_ends_a_running_server_and_is_harmless_without_one(tmp_path):
    port = free_port()
    data = tmp_path / "data"
    data.mkdir()
    (data / "config.toml").write_text(f"[alerts]\nport = {port}\ntts_engine = \"none\"\n")
    env = {**os.environ, "STREAMHUB_DATA": str(data)}

    nothing = hub(["alerts", "stop"], env)
    assert nothing.returncode == 0 and "nothing to stop" in nothing.stdout, f"stop without a server: {nothing.stdout!r} {nothing.stderr!r}"

    server = subprocess.Popen([sys.executable, "-m", "hub.cli", "alerts", "serve"], env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)  # fmt: skip
    try:
        deadline = time.monotonic() + 15
        while not answers(port):
            assert server.poll() is None, f"the server ended early: {server.stdout.read()}"
            assert time.monotonic() < deadline, f"the server did not listen on port {port} within 15 s"
            time.sleep(0.1)
        stopped = hub(["alerts", "stop"], env)
        assert stopped.returncode == 0, f"stop failed: {stopped.stdout!r} {stopped.stderr!r}"
        code = server.wait(10)
        assert code == 0, f"expected the server to end with code 0 after stop, got {code}: {server.stdout.read()}"
        assert not answers(port), f"port {port} still answers after stop"
    finally:
        if server.poll() is None:
            server.kill()
            server.wait(10)
