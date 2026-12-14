import json

import pytest


@pytest.fixture(autouse=True)
def data_folder(tmp_path, monkeypatch):
    """Every test gets its own empty data folder, so no test reads the real one."""
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setenv("STREAMHUB_DATA", str(folder))
    return folder


@pytest.fixture
def fake_engine(tmp_path):
    """A folder shaped like the engine: a page, a script folder, one sample model."""
    engine = tmp_path / "engine"
    (engine / "js").mkdir(parents=True)
    (engine / "index.html").write_text("<html>engine page</html>", encoding="utf-8")
    (engine / "js" / "avatar.js").write_text("// engine script", encoding="utf-8")
    (engine / "models" / "usagi").mkdir(parents=True)
    (engine / "models" / "usagi" / "model.json").write_text('{"from": "engine"}', encoding="utf-8")
    (engine / "models" / "index.json").write_text(json.dumps({"models": [{"name": "usagi", "label": "sample"}]}), encoding="utf-8")
    return engine


@pytest.fixture
def built_model(tmp_path):
    """A folder shaped like the output of the engine's build."""
    model = tmp_path / "built"
    (model / "parts").mkdir(parents=True)
    (model / "model.json").write_text('{"from": "character"}', encoding="utf-8")
    (model / "parts" / "head.png").write_bytes(b"png")
    return model
