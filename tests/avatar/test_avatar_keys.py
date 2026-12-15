import sys
import threading
import time

import pytest

from avatar import keys
from hub import cli

pytestmark = pytest.mark.timeout(20)


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("ctrl+alt+w", ("ctrl+alt+w", 0x0003, 0x57)),
        ("Alt + Ctrl + W", ("ctrl+alt+w", 0x0003, 0x57)),
        ("numpad1", ("numpad1", 0, 0x61)),
        ("ctrl+numpad0", ("ctrl+numpad0", 0x0002, 0x60)),
        ("shift+f24", ("shift+f24", 0x0004, 0x87)),
        ("win+7", ("win+7", 0x0008, 0x37)),
        ("ctrl+numpadadd", ("ctrl+numpadadd", 0x0002, 0x6B)),
    ],
)
def test_a_key_is_read_whatever_the_order_and_case(written, expected):
    assert keys.parse(written) == expected


@pytest.mark.parametrize(("written", "says"), [("ctrl+", "write it as"), ("hyper+w", "not a modifier"), ("ctrl+escape", "not a key"), ("numpad12", "not a key"), ("f25", "not a key"), ("ctrl+é", "not a key")])
def test_an_unknown_key_is_named(written, says):
    with pytest.raises(ValueError, match=says):
        keys.parse(written)


def test_bindings_come_from_the_settings_and_one_key_cannot_play_two_gestures():
    settings = {"avatar": {"keys": {"ctrl+alt+w": "wave", "Ctrl+Numpad1": " nod "}}}
    assert keys.bindings(settings) == [("ctrl+alt+w", 3, 0x57, "wave"), ("ctrl+numpad1", 2, 0x61, "nod")]
    assert keys.bindings({"avatar": {}}) == []
    with pytest.raises(ValueError, match="bound twice"):
        keys.bindings({"avatar": {"keys": {"ctrl+alt+w": "wave", "alt+ctrl+W": "nod"}}})
    with pytest.raises(ValueError, match="must be a name"):
        keys.bindings({"avatar": {"keys": {"ctrl+alt+w": 3}}})
    with pytest.raises(ValueError, match="table"):
        keys.bindings({"avatar": {"keys": "ctrl+alt+w"}})


class StandIn:
    """Windows as the listener sees it: it refuses one key, and hands out the presses it was given."""

    def __init__(self, refuse=(), presses=()):
        self.refuse, self.presses, self.registered, self.released = set(refuse), list(presses), [], []

    def register(self, number, modifiers, code):
        self.registered.append((number, modifiers, code))
        return code not in self.refuse

    def unregister(self, number):
        self.released.append(number)

    def pressed(self):
        return [self.presses.pop(0)] if self.presses else []


def test_the_listener_plays_the_gesture_of_each_press_and_gives_the_keys_back():
    bound = keys.bindings({"avatar": {"keys": {"ctrl+alt+w": "wave", "numpad1": "nod", "ctrl+f5": "sigh"}}})
    api, played, told, stop = StandIn(refuse={0x61}, presses=[3, 1, 2, 9, 1]), [], [], threading.Event()

    def fire(name):
        played.append(name)
        if len(played) == 3:
            stop.set()

    keys.listen(bound, fire, stop, api, lambda got, refused: told.append((got, refused)))
    assert played == ["sigh", "wave", "wave"], "a press of a key that was refused, or of an unknown number, plays nothing"
    assert told == [(["ctrl+alt+w", "ctrl+f5"], ["numpad1"])], "the caller should hear which keys another program holds"
    assert api.registered == [(1, 3, 0x57), (2, 0, 0x61), (3, 2, 0x74)] and api.released == [1, 3], "only the keys that were taken are given back"


def test_no_listener_starts_without_bindings_or_away_from_windows():
    assert keys.start([], print) is None
    if sys.platform != "win32":
        assert keys.start([("ctrl+alt+w", 3, 0x57, "wave")], print) is None


def test_only_a_desktop_session_can_take_keys():
    assert isinstance(keys.has_desktop(), bool)
    if sys.platform != "win32":
        assert keys.has_desktop() is False


@pytest.mark.skipif(not keys.has_desktop(), reason="Windows gives hotkeys only to a process in a desktop session (not over SSH)")
def test_windows_gives_a_hotkey_and_reports_its_press():
    import ctypes

    api = keys.WindowsKeys()
    _, modifiers, code = keys.parse("ctrl+alt+shift+f24")
    assert api.register(77, modifiers, code), "an unusual key should be free"
    try:
        assert not keys.WindowsKeys().register(78, modifiers, code), "the same key cannot be taken twice"
        assert api.pressed() == []
        ctypes.windll.user32.PostThreadMessageW(ctypes.windll.kernel32.GetCurrentThreadId(), keys.WM_HOTKEY, 77, 0)
        time.sleep(0.05)
        assert api.pressed() == [77], "a press arrives as a message to the thread that took the key"
    finally:
        api.unregister(77)


def test_the_commands_show_the_bindings_and_refuse_a_wrong_one(data_folder, fake_engine, capsys):
    assert cli.main(["avatar", "keys"]) == 0
    assert "no keys are bound" in capsys.readouterr().out
    (data_folder / "config.toml").write_text('[avatar.keys]\n"ctrl+alt+n" = "nod"\n"ctrl+numpad9" = "moonwalk"\n', encoding="utf-8")
    assert cli.main(["avatar", "keys"]) == 0
    out = capsys.readouterr().out
    assert "ctrl+alt+n  nod" in out and "ctrl+numpad9  moonwalk  (no character has this gesture)" in out
    engine_path = str(fake_engine).replace("\\", "/")
    (data_folder / "config.toml").write_text(f'[avatar]\nengine_dir = "{engine_path}"\n[avatar.keys]\n"ctrl+escape" = "nod"\n', encoding="utf-8")
    assert cli.main(["avatar", "keys"]) == 1
    assert "not a key" in capsys.readouterr().err
    assert cli.main(["avatar", "serve"]) == 1, "a wrong key must stop the server before it starts, not be skipped silently"
    assert "key bindings in the settings are wrong" in capsys.readouterr().err
