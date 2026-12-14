import threading

import pytest

SECRET_NAMES = ("TWITCH_STREAM_KEY", "KICK_STREAM_KEY", "KICK_STREAM_URL", "YOUTUBE_STREAM_KEY")


def pytest_configure(config):
    config.addinivalue_line("markers", "integration: runs the real programs (ffmpeg, ffprobe, MediaMTX)")


@pytest.fixture(autouse=True)
def data_folder(tmp_path, monkeypatch):
    """Every test gets its own empty data folder and starts with no stream secret in the environment."""
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setenv("STREAMHUB_DATA", str(folder))
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    return folder


class FakeProcess:
    """Stands in for ffmpeg or MediaMTX. Says its lines, then ends with `code`.

    With `hold=True` it keeps running after its lines until it is terminated or killed.
    With `deaf=True` it ignores terminate, as a hung program would.
    """

    def __init__(self, lines=(), code=0, hold=False, deaf=False):
        self._lines = list(lines)
        self._code = code
        self._deaf = deaf
        self._ended = threading.Event()
        if not hold:
            self._ended.set()
        self.terminated = False
        self.killed = False
        self.returncode = None
        self.stdout = self._say()

    def _say(self):
        yield from self._lines
        self._ended.wait()

    def wait(self, timeout=None):
        if not self._ended.wait(timeout):
            raise TimeoutError("the fake process is still running")
        self.returncode = self._code
        return self._code

    def poll(self):
        return self._code if self._ended.is_set() else None

    def terminate(self):
        self.terminated = True
        if not self._deaf:
            self._ended.set()

    def kill(self):
        self.killed = True
        self._ended.set()


@pytest.fixture
def fake_process():
    return FakeProcess
