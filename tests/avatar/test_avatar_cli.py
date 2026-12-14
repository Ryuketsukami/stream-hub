from avatar import characters
from hub import cli


def test_characters_and_url_follow_the_data_folder(data_folder, built_model, capsys):
    assert cli.main(["avatar", "characters"]) == 0
    assert "no characters yet" in capsys.readouterr().out
    assert cli.main(["avatar", "url"]) == 1
    assert "no character is chosen" in capsys.readouterr().err

    assert cli.main(["avatar", "add", "mira", str(built_model)]) == 0
    capsys.readouterr()
    assert cli.main(["avatar", "url"]) == 0, "with one character there is nothing to choose"
    assert capsys.readouterr().out.strip() == "http://127.0.0.1:8782/index.html?model=mira&ui=0&bg=transparent&mode=camera"

    characters.add("nox", built_model)
    assert cli.main(["avatar", "url"]) == 1, "with two characters and none chosen, the command should ask"
    assert "mira, nox" in capsys.readouterr().err
    (data_folder / "config.toml").write_text('[avatar]\ncharacter = "nox"\n', encoding="utf-8")
    assert cli.main(["avatar", "url", "--mode", "demo"]) == 0
    assert "model=nox" in capsys.readouterr().out
    assert cli.main(["avatar", "characters"]) == 0
    assert "nox  (chosen)" in capsys.readouterr().out
    assert cli.main(["avatar", "url", "--character", "ghost"]) == 1
    assert "no character 'ghost'" in capsys.readouterr().err
    assert cli.main(["avatar", "url", "--view", "side"]) == 1
    assert "no view 'side'" in capsys.readouterr().err


def test_add_reports_a_wrong_folder(tmp_path, capsys):
    assert cli.main(["avatar", "add", "mira", str(tmp_path)]) == 1
    assert "model.json" in capsys.readouterr().err
