import json
import shutil
import subprocess
import threading
import urllib.request

import pytest

from avatar import characters, language, server

pytestmark = pytest.mark.timeout(30)


def run_english(script: str) -> dict:
    """Load the page script in Node with the real table, then run the test's script; it prints JSON."""
    table = json.loads(language.TABLE.read_text(encoding="utf-8"))
    code = (
        "globalThis.window = globalThis; globalThis.location = { search: '', protocol: 'file:' };\n"
        + language.ADDON.read_text(encoding="utf-8")
        + f"\nconst loaded = {json.dumps(table, ensure_ascii=False)};\n"
        + "window.__hubEnglish.table = { exact: loaded.exact, regex: loaded.regex.map(([p, e]) => [new RegExp(p), e]), prefix: loaded.prefix, parts: loaded.parts };\n"
        + "const t = window.__hubEnglish.translate;\n"
        + script
    )
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page script")
def test_texts_built_by_the_engine_come_out_in_english():
    out = run_english(
        "console.log(JSON.stringify([t('カメラで追従中'), t('  表情 '), t('カメラを開始できませんでした: Device in use'), t('▸ ほかの表情（12）'),"
        " t('「あ」を初期値に戻す'), t('数字キー 3 でも切り替え'), t('覚えた声: あ う'), t('Kami'), t('聞き取れませんでした。もう一度、「い」ー」と'),"
        " t('char.json の同じ名前の項目（tune）と置き換えて'), t('聞き取れませんでした。もう一度、「おー」と、のばして言ってください… (2)')]));"
    )
    assert out[:8] == ["Tracking with the camera", "  Expressions ", "Could not start the camera: Device in use", "▸ More expressions (12)",
                       'Reset "A"', "Number key 3 also switches", "Learned voice: A U", "Kami"]  # fmt: skip
    assert out[9].startswith("Replace the items of the same names in char.json")
    assert out[10] == 'Did not catch that. Once more, hold "O"… (2)', "inside a pattern, a Japanese part with its own entry is translated too"


def test_every_pattern_compiles_and_every_entry_is_text():
    import re

    table = json.loads(language.TABLE.read_text(encoding="utf-8"))
    assert len(table["exact"]) > 150 and all(isinstance(k, str) and isinstance(v, str) and v for k, v in table["exact"].items())
    for pattern, english in table["regex"]:
        re.compile(pattern)
        assert english


def test_a_character_adds_its_own_texts(built_model):
    characters.add("mira", built_model)
    (characters.characters_dir() / "mira" / "character.toml").write_text('[english]\n"腕（画面左）" = "Arm (screen left)"\n"通常" = "Resting"\n', encoding="utf-8")
    found = language.table("mira")
    assert found["exact"]["腕（画面左）"] == "Arm (screen left)" and found["exact"]["通常"] == "Resting", "the character's own text wins"
    assert language.table()["exact"]["通常"] == "Neutral"
    (characters.characters_dir() / "mira" / "character.toml").write_text('[english]\n"腕" = 3\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"\[english\] must hold texts"):
        language.table("mira")


def test_the_script_goes_in_only_for_english():
    page = "<html><body>x</body></html>"
    assert language.SCRIPT_TAG in language.with_script(page, "en") and language.with_script(page, "ja") == page
    twice = language.with_script(language.with_script(page, "en"), "en")
    assert twice.count(language.SCRIPT_TAG) == 1


def test_the_server_serves_english_by_default_and_japanese_when_asked(data_folder, fake_engine, built_model):
    (fake_engine / "index.html").write_text("<html><body>engine page</body></html>", encoding="utf-8")
    characters.add("mira", built_model)
    (characters.characters_dir() / "mira" / "character.toml").write_text('[english]\n"顔手" = "Hand on the face"\n', encoding="utf-8")
    httpd = server._Server(("127.0.0.1", 0), server.make_handler(fake_engine))
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def get(path):
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
            return response.read().decode("utf-8")

    try:
        assert language.SCRIPT_TAG in get("/index.html?model=mira")
        assert "__hubEnglish" in get("/hub/english.js")
        assert json.loads(get("/hub/english.json?model=mira"))["exact"]["顔手"] == "Hand on the face"
        assert "顔手" not in json.loads(get("/hub/english.json?model=ghost"))["exact"]
        (data_folder / "config.toml").write_text('[avatar]\nlanguage = "ja"\n', encoding="utf-8")
        assert language.SCRIPT_TAG not in get("/index.html?model=mira")
    finally:
        httpd.shutdown()
        httpd.server_close()
