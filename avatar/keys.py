"""Keys that play gestures: global hotkeys, so they work while OBS or a game has the focus.

An OBS browser source gets no key presses, so the keys cannot live in the avatar page. They live in the page
server instead: `hub avatar serve` takes the keys named under `[avatar.keys]` in the settings from Windows
(`RegisterHotKey`) and plays the bound gesture when one is pressed. No window, nothing to install.

    [avatar.keys]
    "ctrl+alt+w" = "wave"
    "ctrl+numpad1" = "nod"

A key is zero or more of `ctrl`, `alt`, `shift`, `win`, then one of: a letter, a digit, `f1` to `f24`, `numpad0` to
`numpad9`, `numpadadd`, `numpadsubtract`, `numpadmultiply`, `numpaddivide`, `numpaddecimal`. A key with no
modifier works too, but Windows then keeps it from every other program for as long as the server runs.

Windows only. Hotkeys belong to the desktop session of the process that takes them, so the server has to be
started in the session the streamer sits in.
"""
from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from typing import Any

MODIFIERS = {"alt": 0x0001, "ctrl": 0x0002, "shift": 0x0004, "win": 0x0008}
NAMED = {"numpadmultiply": 0x6A, "numpadadd": 0x6B, "numpadsubtract": 0x6D, "numpaddecimal": 0x6E, "numpaddivide": 0x6F}
NO_REPEAT = 0x4000  # a held key fires once
WM_HOTKEY = 0x0312

Binding = tuple[str, int, int, str]  # the key as written (normalised), modifiers, virtual key, gesture


def parse(text: str) -> tuple[str, int, int]:
    """`ctrl+alt+w` as (normalised text, modifier bits, virtual key code). Raises ValueError for a key it does not know."""
    parts = [part.strip().lower() for part in str(text).split("+")]
    if not all(parts):
        raise ValueError(f"key {text!r}: write it as `ctrl+alt+w` or `numpad1`")
    *held, key = parts
    modifiers = 0
    for name in held:
        if name not in MODIFIERS:
            raise ValueError(f"key {text!r}: {name!r} is not a modifier (modifiers: {', '.join(MODIFIERS)})")
        modifiers |= MODIFIERS[name]
    if len(key) == 1 and key.isascii() and key.isalnum():
        code = ord(key.upper())
    elif key.startswith("numpad") and key[6:].isdigit() and len(key) == 7:
        code = 0x60 + int(key[6:])
    elif key[:1] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        code = 0x6F + int(key[1:])
    elif key in NAMED:
        code = NAMED[key]
    else:
        raise ValueError(f"key {text!r}: {key!r} is not a key this knows (a letter, a digit, f1 to f24, numpad0 to numpad9, {', '.join(NAMED)})")
    ordered = [name for name in ("ctrl", "alt", "shift", "win") if modifiers & MODIFIERS[name]]
    return "+".join([*ordered, key]), modifiers, code


def bindings(settings: dict[str, Any]) -> list[Binding]:
    """The key bindings in the settings. Raises ValueError for an unknown key, an empty gesture, or one key bound twice."""
    table = settings.get("avatar", {}).get("keys", {})
    if not isinstance(table, dict):
        raise ValueError("[avatar.keys] must be a table of key = gesture")
    found: dict[tuple[int, int], Binding] = {}
    for written, gesture in table.items():
        text, modifiers, code = parse(written)
        if not isinstance(gesture, str) or not gesture.strip():
            raise ValueError(f"key {written!r}: the gesture must be a name, got {gesture!r}")
        if (modifiers, code) in found:
            raise ValueError(f"key {text!r} is bound twice: to {found[(modifiers, code)][3]!r} and to {gesture!r}")
        found[(modifiers, code)] = (text, modifiers, code, gesture.strip())
    return list(found.values())


def has_desktop() -> bool:
    """Whether this process runs in a desktop session. Windows gives hotkeys to no other kind (not over SSH, not to a service)."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class Flags(ctypes.Structure):
        _fields_ = [("inherit", wintypes.BOOL), ("reserved", wintypes.BOOL), ("flags", wintypes.DWORD)]

    user32 = ctypes.WinDLL("user32")
    user32.GetProcessWindowStation.restype = wintypes.HANDLE
    user32.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    flags, needed = Flags(), wintypes.DWORD()
    found = user32.GetUserObjectInformationW(user32.GetProcessWindowStation(), 1, ctypes.byref(flags), ctypes.sizeof(flags), ctypes.byref(needed))
    return bool(found) and bool(flags.flags & 0x0001)  # the window station is the visible one


class WindowsKeys:
    """The three Windows calls the listener needs. Use it from one thread only: hotkeys belong to the thread that takes them."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes, self._user32 = ctypes, ctypes.WinDLL("user32", use_last_error=True)
        self._message = wintypes.MSG()

    def register(self, number: int, modifiers: int, code: int) -> bool:
        return bool(self._user32.RegisterHotKey(None, number, modifiers | NO_REPEAT, code))

    def unregister(self, number: int) -> None:
        self._user32.UnregisterHotKey(None, number)

    def pressed(self) -> list[int]:
        """The numbers of the hotkeys pressed since the last call."""
        numbers = []
        while self._user32.PeekMessageW(self._ctypes.byref(self._message), None, 0, 0, 1):
            if self._message.message == WM_HOTKEY:
                numbers.append(int(self._message.wParam))
        return numbers


def listen(bound: list[Binding], fire: Callable[[str], Any], stop: threading.Event, api: Any = None, taken: Callable[[list[str], list[str]], Any] | None = None) -> None:
    """Take the keys, call `fire(gesture)` for each press until `stop` is set, then give the keys back.

    `taken(got, refused)` is called once with the keys Windows gave and the ones another program already holds.
    """
    api = api or WindowsKeys()
    got = {number: binding for number, binding in enumerate(bound, start=1) if api.register(number, binding[1], binding[2])}
    if taken:
        taken([binding[0] for binding in got.values()], [binding[0] for binding in bound if binding not in got.values()])
    try:
        while not stop.is_set():
            for number in api.pressed():
                if number in got:
                    fire(got[number][3])
            time.sleep(0.02)
    finally:
        for number in got:
            api.unregister(number)


def start(bound: list[Binding], fire: Callable[[str], Any], taken: Callable[[list[str], list[str]], Any] | None = None) -> threading.Event | None:
    """Listen on a thread of its own. Returns the event that stops it, or None where there are no global hotkeys (not Windows)."""
    if sys.platform != "win32" or not bound:
        return None
    stop = threading.Event()
    threading.Thread(target=listen, args=(bound, fire, stop, None, taken), daemon=True).start()
    return stop
