import pytest

from alerts import model


def pytest_configure(config):
    config.addinivalue_line("markers", "e2e: drives a real browser against a running server")


@pytest.fixture(autouse=True)
def data_folder(tmp_path, monkeypatch):
    """Every test gets its own empty data folder, so no test reads the real one."""
    folder = tmp_path / "data"
    monkeypatch.setenv("STREAMHUB_DATA", str(folder))
    return folder


@pytest.fixture
def write_rules(data_folder):
    def write(text: str) -> None:
        (data_folder / "alerts").mkdir(parents=True, exist_ok=True)
        (data_folder / "alerts" / "rules.toml").write_text(text, encoding="utf-8")

    return write


TIP = {"platform": "test", "kind": "tip", "amount": 5, "currency": "USD", "user": "sam", "message": "hi"}


@pytest.fixture
def donation():
    """Makes a five dollar test tip from sam, with any field replaced."""

    def make(**fields) -> model.Donation:
        return model.from_dict({**TIP, **fields})

    return make


class RunningServer:
    """The real server on a free local port, in its own thread, for tests that need a real address."""

    def __init__(self) -> None:
        import asyncio
        import threading

        self.loop = asyncio.new_event_loop()
        self.server = None
        self.port = 0
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        assert self._ready.wait(10), "the test server did not start within 10 s"
        self.address = f"http://127.0.0.1:{self.port}"

    def _run(self) -> None:
        import asyncio

        from aiohttp import web

        from alerts.server import AlertServer
        from alerts.settings import AlertSettings

        asyncio.set_event_loop(self.loop)
        self.server = AlertServer(AlertSettings(tts_engine="none"))
        runner = web.AppRunner(self.server.app())
        self.loop.run_until_complete(runner.setup())
        self.loop.run_until_complete(web.TCPSite(runner, "127.0.0.1", 0).start())
        self.port = runner.addresses[0][1]
        self._ready.set()
        self.loop.run_forever()
        self.loop.run_until_complete(runner.cleanup())

    def post(self, path: str, body: dict) -> dict:
        import json
        import urllib.request

        request = urllib.request.Request(self.address + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)

    def state(self) -> dict:
        import json
        import urllib.request

        with urllib.request.urlopen(self.address + "/api/state", timeout=10) as response:
            return json.load(response)

    def stop(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(10)


@pytest.fixture
def running_server(data_folder):
    running = RunningServer()
    yield running
    running.stop()
