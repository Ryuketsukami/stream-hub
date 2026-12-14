import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from avatar import characters

pytestmark = pytest.mark.timeout(40)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def answers(port):
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def hub(arguments, **options):
    return subprocess.run([sys.executable, "-m", "hub.cli", *arguments], capture_output=True, text=True, timeout=20, **options)


def get(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
        return response.read().decode("utf-8"), response.headers


@pytest.fixture
def running(data_folder, fake_engine, built_model):
    """A real `hub avatar serve` with a stand-in engine and one character that shares its name with an engine sample."""
    port = free_port()
    engine_path = str(fake_engine).replace("\\", "/")
    (data_folder / "config.toml").write_text(f'[avatar]\nport = {port}\nengine_dir = "{engine_path}"\n', encoding="utf-8")
    characters.add("mira", built_model)
    characters.add("usagi", built_model)
    server = subprocess.Popen([sys.executable, "-m", "hub.cli", "avatar", "serve"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "PYTHONUNBUFFERED": "1"})  # fmt: skip
    deadline = time.monotonic() + 15
    while not answers(port):
        assert server.poll() is None, f"the server ended early: {server.stdout.read()}"
        assert time.monotonic() < deadline, f"the server did not listen on port {port} within 15 s"
        time.sleep(0.1)
    yield port, server
    if server.poll() is None:
        server.kill()
        server.wait(10)


def test_serves_the_engine_and_the_characters_model(running):
    port, _ = running
    page, headers = get(port, "/index.html?model=mira&ui=0")
    assert page.startswith("<html>engine page</html>"), "the engine's page, with the gesture add-on's script tag after it"
    assert headers["Cache-Control"] == "no-store", "the page must not be cached, or a rebuilt model would not show"
    assert get(port, "/js/avatar.js")[1]["Content-Type"].startswith("text/javascript")
    assert json.loads(get(port, "/models/mira/model.json")[0]) == {"from": "character"}
    assert get(port, "/models/mira/parts/head.png")[0] == "png"
    assert json.loads(get(port, "/models/usagi/model.json")[0]) == {"from": "character"}, "a character should win over an engine sample of the same name"


def test_model_list_puts_characters_first_and_names_each_once(running):
    port, _ = running
    listed = json.loads(get(port, "/models/index.json")[0])["models"]
    assert [entry["name"] for entry in listed] == ["mira", "usagi"]


@pytest.mark.parametrize("path", ["/models/mira/../../config.toml", "/models/mira/%2e%2e/%2e%2e/config.toml", "/../data/config.toml"])
def test_paths_cannot_leave_the_served_folders(running, path):
    port, _ = running
    with pytest.raises(urllib.error.HTTPError) as refused:
        get(port, path)
    assert refused.value.code == 404, f"{path} should not be found, got {refused.value.code}"


def test_stop_ends_the_server_and_a_second_server_is_refused(running):
    port, server = running
    second = hub(["avatar", "serve"])
    assert second.returncode == 1 and "already running" in second.stderr, f"second server: {second.stdout!r} {second.stderr!r}"
    stopped = hub(["avatar", "stop"])
    assert stopped.returncode == 0 and "stopped" in stopped.stdout, f"stop failed: {stopped.stdout!r} {stopped.stderr!r}"
    assert server.wait(10) == 0, f"expected exit code 0 after stop: {server.stdout.read()}"
    assert not answers(port), f"port {port} still answers after stop"
    again = hub(["avatar", "stop"])
    assert again.returncode == 0 and "nothing to stop" in again.stdout


def test_serve_says_how_to_install_when_the_engine_is_missing(data_folder):
    (data_folder / "config.toml").write_text(f"[avatar]\nport = {free_port()}\n", encoding="utf-8")
    result = hub(["avatar", "serve"])
    assert result.returncode == 1 and "hub avatar install" in result.stderr, f"{result.stdout!r} {result.stderr!r}"
