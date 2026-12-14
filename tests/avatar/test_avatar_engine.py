import subprocess

import pytest

from avatar import engine
from hub import config


def git(folder, *arguments):
    return subprocess.run(["git", "-C", str(folder), *arguments], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def upstream(tmp_path, monkeypatch):
    """A local repository standing in for the engine's, with two commits; the first is the fixed one."""
    source = tmp_path / "upstream"
    (source / "js").mkdir(parents=True)
    subprocess.run(["git", "init", "--quiet", str(source)], check=True)
    git(source, "config", "user.email", "test@example.invalid")
    git(source, "config", "user.name", "test")
    (source / "index.html").write_text("first", encoding="utf-8")
    (source / "js" / "avatar.js").write_text("//", encoding="utf-8")
    git(source, "add", ".")
    git(source, "commit", "--quiet", "-m", "first")
    fixed = git(source, "rev-parse", "HEAD")
    (source / "index.html").write_text("second", encoding="utf-8")
    git(source, "commit", "--quiet", "-am", "second")
    monkeypatch.setattr(engine, "REPOSITORY", str(source))
    monkeypatch.setattr(engine, "COMMIT", fixed)
    return source


def test_engine_dir_defaults_to_the_data_folder_and_follows_the_setting(data_folder):
    assert engine.engine_dir(config.load_settings()) == data_folder / "cache" / "keshin2d"
    (data_folder / "config.toml").write_text('[avatar]\nengine_dir = "/somewhere/else"\n', encoding="utf-8")
    assert str(engine.engine_dir(config.load_settings())).replace("\\", "/").endswith("/somewhere/else")


def test_install_checks_out_the_fixed_commit_and_can_run_twice(upstream, tmp_path):
    folder = tmp_path / "data" / "cache" / "keshin2d"
    assert not engine.installed(folder)
    engine.install(folder)
    assert engine.installed(folder)
    assert (folder / "index.html").read_text(encoding="utf-8") == "first", "expected the fixed commit, not the newest one"
    engine.install(folder)
    assert git(folder, "rev-parse", "HEAD") == engine.COMMIT


def test_install_refuses_a_folder_that_is_not_a_clone(upstream, tmp_path):
    folder = tmp_path / "taken"
    folder.mkdir()
    (folder / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not a clone"):
        engine.install(folder)
    assert (folder / "notes.txt").read_text(encoding="utf-8") == "mine"
