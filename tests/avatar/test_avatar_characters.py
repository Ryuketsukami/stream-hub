import pytest

from avatar import characters
from hub import config


def test_add_copies_the_model_and_lists_the_character(data_folder, built_model):
    assert characters.names() == [], "a new data folder should hold no characters"
    target = characters.add("mira", built_model)
    assert target == data_folder / "characters" / "mira" / "model"
    assert (target / "parts" / "head.png").read_bytes() == b"png", "the parts folder was not copied"
    assert characters.names() == ["mira"]


def test_add_refuses_a_folder_without_a_model_a_bad_name_and_a_second_copy(built_model, tmp_path):
    with pytest.raises(ValueError, match="model.json"):
        characters.add("mira", tmp_path)
    with pytest.raises(ValueError, match="letters, digits"):
        characters.add("../mira", built_model)
    characters.add("mira", built_model)
    with pytest.raises(ValueError, match="--replace"):
        characters.add("mira", built_model)
    (built_model / "model.json").write_text('{"from": "second build"}', encoding="utf-8")
    characters.add("mira", built_model, replace=True)
    assert "second build" in (characters.model_dir("mira") / "model.json").read_text(encoding="utf-8")


def test_page_url_carries_the_defaults(built_model):
    characters.add("mira", built_model)
    url = characters.page_url(config.load_settings(), "mira")
    assert url == "http://127.0.0.1:8782/index.html?model=mira&ui=0&bg=transparent&mode=camera"


def test_page_url_uses_the_characters_views_and_page_options(data_folder, built_model):
    characters.add("mira", built_model)
    (data_folder / "characters" / "mira" / "character.toml").write_text(
        'page = "yawMax=25"\n[views]\nbust = "zoom=0.85&cy=830"\nfull = "zoom=0.24&cx=1500&cy=4000"\n', encoding="utf-8"
    )
    settings = config.load_settings()
    url = characters.page_url(settings, "mira", view="full", mode="mouse", background="green")
    assert url == "http://127.0.0.1:8782/index.html?model=mira&ui=0&bg=green&mode=mouse&zoom=0.24&cx=1500&cy=4000&yawMax=25"
    with pytest.raises(ValueError, match="no view 'side'.*default, bust, full"):
        characters.page_url(settings, "mira", view="side")
    with pytest.raises(ValueError, match="mode is one of"):
        characters.page_url(settings, "mira", mode="telepathy")


def test_a_settings_file_saved_with_a_byte_order_mark_still_reads(data_folder, built_model):
    characters.add("mira", built_model)
    (data_folder / "characters" / "mira" / "character.toml").write_bytes(b'\xef\xbb\xbf[views]\nbust = "zoom=1"\n')
    assert characters.options("mira") == {"views": {"bust": "zoom=1"}}


def test_a_broken_settings_file_is_named_in_the_error(data_folder, built_model):
    characters.add("mira", built_model)
    (data_folder / "characters" / "mira" / "character.toml").write_text("views = [", encoding="utf-8")
    with pytest.raises(ValueError, match=r"character\.toml is not valid TOML"):
        characters.page_url(config.load_settings(), "mira")
