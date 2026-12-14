from __future__ import annotations

from pathlib import Path

import pytest

import clips_synthetic as synthetic

# Whisper models are downloaded once and kept here between test runs.
MODEL_CACHE = Path.home() / ".cache" / "stream-hub-tests" / "whisper"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "slow: runs ffmpeg renders or the real whisper model; run with `pytest -m slow`")


@pytest.fixture(autouse=True)
def data_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("STREAMHUB_DATA", str(data))
    return data


@pytest.fixture(scope="session")
def recordings(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("recordings")
    synthetic.build_recordings(folder)
    return folder


@pytest.fixture
def tiny_whisper(data_folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The smallest English model, on the processor, from a cache that outlives the test."""
    from clips import transcribe

    (data_folder / "config.toml").write_text('[clips]\nwhisper_model = "tiny.en"\nwhisper_device = "cpu"\n', encoding="utf-8")
    monkeypatch.setattr(transcribe, "model_dir", lambda: MODEL_CACHE)
