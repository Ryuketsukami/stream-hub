import json

import pytest

from hub import cli, config, session


@pytest.fixture(autouse=True)
def data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("STREAMHUB_DATA", str(tmp_path / "data"))
    for name in ("TWITCH_STREAM_KEY", "KICK_STREAM_KEY", "KICK_STREAM_URL", "YOUTUBE_STREAM_KEY"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path / "data"


def test_data_init_creates_the_layout_and_never_overwrites(data_folder, capsys):
    assert cli.main(["data", "init"]) == 0
    assert (data_folder / "secrets.env").exists(), "expected secrets.env copied from the example"
    assert (data_folder / "sessions").is_dir()
    (data_folder / "secrets.env").write_text("TWITCH_STREAM_KEY=mine\n")
    assert cli.main(["data", "init"]) == 0
    assert (data_folder / "secrets.env").read_text() == "TWITCH_STREAM_KEY=mine\n", "a second init must not overwrite personal files"


def test_personal_settings_lie_over_defaults(data_folder):
    data_folder.mkdir()
    (data_folder / "config.toml").write_text('[stream]\nplatforms = ["kick"]\n')
    settings = config.load_settings()
    assert settings["stream"]["platforms"] == ["kick"]
    assert settings["stream"]["fps"] == 60, "keys not overridden keep their default"


def test_secrets_come_from_the_file_and_the_environment_wins(data_folder, monkeypatch):
    data_folder.mkdir()
    (data_folder / "secrets.env").write_text('# comment\nTWITCH_STREAM_KEY="from-file"\nKICK_STREAM_KEY=\n')
    secrets = config.Secrets()
    assert secrets.get("TWITCH_STREAM_KEY") == "from-file"
    assert not secrets.has("KICK_STREAM_KEY"), "an empty value counts as not set"
    monkeypatch.setenv("TWITCH_STREAM_KEY", "from-env")
    assert secrets.get("TWITCH_STREAM_KEY") == "from-env"
    with pytest.raises(KeyError, match="YOUTUBE_STREAM_KEY"):
        secrets.require("YOUTUBE_STREAM_KEY")


def test_a_session_keeps_markers_in_order(data_folder):
    made = session.new("First stream!", ["twitch"])
    assert made.id.endswith("-first-stream")
    made.append("markers", {"note": "funny"})
    made.append("markers", {"note": "win"})
    assert [m["note"] for m in session.load(made.id).read("markers")] == ["funny", "win"]
    with pytest.raises(ValueError, match="unknown session log"):
        made.append("nonsense", {})
    made.end()
    assert json.loads((made.folder / "session.json").read_text())["ended_at"] is not None
    assert session.latest().id == made.id


def test_mark_without_a_session_fails_with_a_hint(capsys):
    assert cli.main(["session", "mark", "x"]) == 1
    assert "hub session new" in capsys.readouterr().err


def test_doctor_reports_secrets_by_name_only(data_folder, capsys):
    data_folder.mkdir()
    (data_folder / "secrets.env").write_text("TWITCH_STREAM_KEY=super-secret-value\n")
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "secret TWITCH_STREAM_KEY: set" in out
    assert "super-secret-value" not in out, "doctor must never print a secret's value"


def test_doctor_fails_only_when_something_every_project_needs_is_missing(data_folder, capsys, monkeypatch):
    from hub import doctor

    monkeypatch.setattr(doctor, "_nvenc_works", lambda: False)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/usr/bin/{name}" if name in ("ffmpeg", "ffprobe") else None)
    assert cli.main(["doctor"]) == 1, "a missing data folder must fail the check"
    assert "MISS data folder" in capsys.readouterr().out
    data_folder.mkdir()
    assert cli.main(["doctor"]) == 0, "missing secrets, encoder and relay are notes, not failures"
    out = capsys.readouterr().out
    assert "note NVIDIA encoder" in out and "note secret TWITCH_STREAM_KEY" in out and "MISS" not in out, out
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)
    assert cli.main(["doctor"]) == 1, "without ffmpeg nothing renders or relays"


def test_listing_sessions_when_there_are_none_gives_a_hint(capsys):
    assert cli.main(["session", "list"]) == 0
    assert "hub session new" in capsys.readouterr().err


def test_files_saved_with_a_byte_order_mark_read_the_same(data_folder, monkeypatch):
    """Windows editors and PowerShell 5 start a UTF-8 file with a byte-order mark; the first line must survive it."""
    monkeypatch.delenv("TWITCH_STREAM_KEY", raising=False)
    data_folder.mkdir(parents=True, exist_ok=True)
    (data_folder / "config.toml").write_bytes(b"\xef\xbb\xbf[stream]\nfps = 30\n")
    (data_folder / "secrets.env").write_bytes(b"\xef\xbb\xbfTWITCH_STREAM_KEY=first-line\n")
    assert config.load_settings()["stream"]["fps"] == 30
    assert config.Secrets().get("TWITCH_STREAM_KEY") == "first-line", "the first secret in the file was lost to the byte-order mark"
