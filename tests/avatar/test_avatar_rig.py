import pytest

from avatar import characters, rig
from hub import cli


@pytest.fixture
def built_rig(tmp_path, fake_engine):
    """An engine after a build of `mira`: model, settings, and a work folder with pictures and check output."""
    model = fake_engine / "models" / "mira"
    (model / "parts").mkdir(parents=True)
    (model / "model.json").write_text('{"tune": {"downMax": 14}}', encoding="utf-8")
    (model / "parts" / "head.png").write_bytes(b"png")
    chars = fake_engine / "partsgen" / "chars" / "mira"
    (chars / "prompts").mkdir(parents=True)
    (chars / "char.json").write_text("{}", encoding="utf-8")
    (chars / "prompts" / "prompt_00.txt").write_text("draw", encoding="utf-8")
    work = tmp_path / "work" / "mira"
    for folder in ("hair", "_shots", "model_out"):
        (work / folder).mkdir(parents=True)
        (work / folder / "a.png").write_bytes(b"png")
    (work / "00_base.png").write_bytes(b"png")
    (work / "model_out.log").write_text("log", encoding="utf-8")
    return fake_engine, work


def test_save_gathers_the_three_places_and_leaves_out_what_the_tools_make_again(built_rig):
    engine, work = built_rig
    saved = rig.save("mira", engine, work)
    home = characters.characters_dir() / "mira"
    assert saved == [home / "model", home / "build" / "chars", home / "build" / "work"]
    assert characters.names() == ["mira"], "a saved rig should be a character the page can show"
    assert (home / "build" / "chars" / "prompts" / "prompt_00.txt").read_text(encoding="utf-8") == "draw"
    kept = sorted(p.relative_to(home / "build" / "work").as_posix() for p in (home / "build" / "work").rglob("*") if p.is_file())
    assert kept == ["00_base.png", "hair/a.png"], f"check pictures, the export copy and logs should stay behind, got {kept}"


def test_save_keeps_what_else_is_in_the_character_folder(built_rig):
    engine, work = built_rig
    home = characters.characters_dir() / "mira"
    (home / ".git").mkdir(parents=True)
    (home / "character.toml").write_text('[views]\nbust = "zoom=1"\n', encoding="utf-8")
    rig.save("mira", engine, work)
    (engine / "models" / "mira" / "parts" / "head.png").unlink()
    rig.save("mira", engine, work)
    assert (home / ".git").is_dir() and (home / "character.toml").is_file(), "the repository and the views must survive a save"
    assert not (home / "model" / "parts" / "head.png").exists(), "a second save should mirror the engine, not pile up old parts"


def test_restore_puts_a_saved_rig_back_and_does_not_overwrite_unasked(built_rig, tmp_path):
    engine, work = built_rig
    rig.save("mira", engine, work)
    with pytest.raises(ValueError, match="--replace"):
        rig.restore("mira", engine, work)
    fresh, fresh_work = tmp_path / "fresh", tmp_path / "fresh_work" / "mira"
    (fresh / "partsgen").mkdir(parents=True)
    assert rig.restore("mira", fresh, fresh_work) == [fresh / "models" / "mira", fresh / "partsgen" / "chars" / "mira", fresh_work]
    assert (fresh / "models" / "mira" / "model.json").read_text(encoding="utf-8") == '{"tune": {"downMax": 14}}'
    assert (fresh_work / "hair" / "a.png").is_file()
    (engine / "models" / "mira" / "model.json").write_text("changed", encoding="utf-8")
    rig.restore("mira", engine, work, replace=True)
    assert (engine / "models" / "mira" / "model.json").read_text(encoding="utf-8") == '{"tune": {"downMax": 14}}'


def test_wrong_folders_are_named(built_rig, tmp_path):
    engine, work = built_rig
    with pytest.raises(ValueError, match="no model.json"):
        rig.save("ghost", engine, work)
    with pytest.raises(ValueError, match="nothing saved"):
        rig.restore("ghost", engine, work)
    rig.save("mira", engine, work)
    with pytest.raises(ValueError, match="no partsgen folder"):
        rig.restore("mira", tmp_path / "empty", tmp_path / "w")


def test_the_work_folder_default_follows_the_engine_rule(monkeypatch, tmp_path):
    monkeypatch.setenv("KESHIN2D_WORK", str(tmp_path / "named"))
    assert rig.work_root() == tmp_path / "named"
    monkeypatch.delenv("KESHIN2D_WORK")
    assert rig.work_root().name == "keshin2d_work"


def test_the_commands(built_rig, capsys):
    engine, work = built_rig
    assert cli.main(["avatar", "save", "mira", "--engine", str(engine), "--work", str(work)]) == 0
    assert capsys.readouterr().out.count("saved: ") == 3
    assert cli.main(["avatar", "restore", "mira", "--engine", str(engine), "--work", str(work)]) == 1
    assert "--replace" in capsys.readouterr().err
    assert cli.main(["avatar", "restore", "mira", "--engine", str(engine), "--work", str(work), "--replace"]) == 0
    assert capsys.readouterr().out.count("restored: ") == 3
    assert cli.main(["avatar", "save", "ghost", "--engine", str(engine)]) == 1
    assert "not saved" in capsys.readouterr().err
