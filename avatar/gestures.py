"""Gestures fired on demand: a nod, a bounce, a wave, while the camera keeps tracking the face.

The engine tracks a face and nothing else, and its few scripted moves run only in its demo mode. This module adds
gestures from outside, without a copy of the engine:

- A gesture is data: a length in seconds and a list of moves (the table in `avatar/README.md`). The ones every
  character has are in `BUILTIN`. A character adds its own under `[gestures.<name>]` in its `character.toml`,
  for example a wave that shows a second drawing of an arm.
- The page server keeps the fired gestures in a short queue. Each open avatar page asks for new ones a few times
  a second, so a gesture reaches the OBS browser source, which gets no key presses.
- The page plays them with `addon/gestures.js`, which the server adds to the engine's page. The add-on reaches the
  engine through four small text patches (`PATCHES`) that the server applies to the engine's scripts as it serves
  them. The engine is fetched at a fixed commit, so the patched lines are known; a patch whose line is missing is
  skipped and `hub avatar gestures` says so.
"""
from __future__ import annotations

import json
import posixpath
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import characters

ADDON = Path(__file__).parent / "addon" / "gestures.js"
SCRIPT_TAG = '<script src="/hub/gestures.js"></script>'
MOVES = {
    "nod": {"degrees", "times"},
    "shake": {"degrees", "times"},
    "tilt": {"degrees", "times"},
    "look": {"yaw", "pitch"},
    "still": {"yaw", "pitch", "roll"},
    "brows": {"amount"},
    "lean": {"amount", "times"},
    "bounce": {"pixels", "times"},
    "shrug": {"pixels", "times"},
    "show": {"layers"},
    "hide": {"layers"},
    "swing": {"part", "degrees", "times", "offset"},
    "face": {"expression"},
}
TIMING = {"start", "end"}

BUILTIN: dict[str, dict[str, Any]] = {
    "nod": {"about": "two nods, the body dips with them", "seconds": 1.3, "moves": [{"move": "nod", "degrees": 13, "times": 2}]},
    "shake": {"about": "shakes the head", "seconds": 1.4, "moves": [{"move": "shake", "degrees": 14, "times": 3}]},
    "tilt": {"about": "tilts the head to one side and back", "seconds": 1.8, "moves": [{"move": "tilt", "degrees": 16}]},
    "bounce": {"about": "the whole body dips and comes back, twice", "seconds": 1.3, "moves": [{"move": "bounce", "pixels": 110, "times": 2}]},
    "sway": {
        "about": "leans to one side, then the other, the head tilting along",
        "seconds": 2.6,
        "moves": [{"move": "lean", "amount": 2.4, "times": 1}, {"move": "tilt", "degrees": 8, "times": 1}],
    },
    "laugh": {
        "about": "head back, shoulders shaking",
        "seconds": 1.8,
        "moves": [{"move": "look", "yaw": 0, "pitch": 10}, {"move": "shrug", "pixels": 16, "times": 8}, {"move": "bounce", "pixels": 50, "times": 4}],
    },
}

# (file in the engine, the exact text to find once, what replaces it). Lines of the engine at `engine.COMMIT`.
PATCHES: list[tuple[str, str, str]] = [
    (
        "js/render.js",
        "    for (const p of PARAMS) F[p.key] = cur[p.key];\n",
        "    for (const p of PARAMS) F[p.key] = cur[p.key];\n    if (window.__hubGesture) window.__hubGesture.frame(F, body, time);\n",
    ),
    (
        "js/render.js",
        "      const byT = (pY + Math.max(dip, shake) + nod + brY) * USER.body;\n",
        "      const byT = (pY + Math.max(dip, shake) + nod + brY) * USER.body + ((window.__hubGesture || 0).by || 0);\n",
    ),
    (
        "js/render.js",
        "      const a = (d.alpha ? d.alpha() : p.alpha() * (L.hidden && !p.diff ? 0 : 1)) * L.opacity;\n",
        "      const hubG = window.__hubGesture || 0, hubA = hubG ? hubG.layer[L.name] : undefined, hubF = hubG && hubG.fade[L.name] !== undefined ? hubG.fade[L.name] : 1;\n"
        "      const a = (hubA !== undefined ? hubA : (d.alpha ? d.alpha() : p.alpha() * (L.hidden && !p.diff ? 0 : 1)) * hubF) * L.opacity;\n",
    ),
    (
        "js/physics.js",
        "      s.phi2 = clamp(s.phi2, ex - s.max * 1.6, ex + s.max * 1.6);\n",
        "      s.phi2 = clamp(s.phi2, ex - s.max * 1.6, ex + s.max * 1.6);\n"
        "      if (window.__hubGesture && window.__hubGesture.angle[s.id] !== undefined) { s.phi = s.phi2 = window.__hubGesture.angle[s.id]; s.w = s.w2 = 0; }\n",
    ),
]


def engine_file(path: str) -> str:
    """A request path as a file of the engine: `/js/../js/render.js?v=1` and `/js/render%2ejs` are `js/render.js`."""
    return posixpath.normpath(urllib.parse.unquote(path.split("?", 1)[0])).lstrip("/")


def patch(path: str, text: str) -> tuple[str, int, int]:
    """Apply the patches meant for one engine file. Returns the text, how many patches fit, and how many were meant for it."""
    meant = [(old, new) for file, old, new in PATCHES if file == path]
    fitted = 0
    text = text.replace("\r\n", "\n")
    for old, new in meant:
        if text.count(old) == 1:
            text = text.replace(old, new)
            fitted += 1
    return text, fitted, len(meant)


def patched_files() -> set[str]:
    return {file for file, _, _ in PATCHES}


def engine_fit(engine: Path) -> tuple[int, int]:
    """How many of the patches find their line in this engine copy, and how many there are."""
    fitted = 0
    for file in sorted(patched_files()):
        try:
            fitted += patch(file, (engine / file).read_text(encoding="utf-8"))[1]
        except OSError:
            pass
    return fitted, len(PATCHES)


def with_addon(page: str) -> str:
    """The engine's page with the add-on's script tag at its end. The engine starts from a module script, and a
    module script runs after every plain script of the page, so the add-on is there when the engine's first frame runs."""
    if SCRIPT_TAG in page:
        return page
    at = page.lower().rfind("</body>")
    return page + SCRIPT_TAG if at < 0 else page[:at] + SCRIPT_TAG + "\n" + page[at:]


def _checked(name: str, gesture: Any, where: str) -> dict[str, Any]:
    if not characters.NAME.fullmatch(name):
        raise ValueError(f"{where}: a gesture name is letters, digits, `_` and `-`, got {name!r}")
    if not isinstance(gesture, dict) or not isinstance(gesture.get("moves"), list) or not gesture["moves"]:
        raise ValueError(f"{where}: gesture {name!r} needs a list `moves` with at least one move")
    seconds = gesture.get("seconds")
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not 0.2 <= seconds <= 30:
        raise ValueError(f"{where}: gesture {name!r} needs `seconds` between 0.2 and 30")
    for move in gesture["moves"]:
        kind = move.get("move") if isinstance(move, dict) else None
        if kind not in MOVES:
            raise ValueError(f"{where}: gesture {name!r} has a move {kind!r}; moves are {', '.join(MOVES)}")
        unknown = set(move) - MOVES[kind] - TIMING - {"move"}
        if unknown:
            raise ValueError(f"{where}: move `{kind}` of gesture {name!r} does not take {', '.join(sorted(unknown))}")
        if kind in ("show", "hide") and not (isinstance(move.get("layers"), list) and all(isinstance(layer, str) for layer in move["layers"])):
            raise ValueError(f"{where}: move `{kind}` of gesture {name!r} needs `layers`, a list of layer names")
        if kind == "swing" and not isinstance(move.get("part"), str):
            raise ValueError(f"{where}: move `swing` of gesture {name!r} needs `part`, the id of a swinging part of the model")
        if kind == "face" and not (isinstance(move.get("expression"), str) and move["expression"]):
            raise ValueError(f"{where}: move `face` of gesture {name!r} needs `expression`, the engine's name of an expression")
        for key, value in move.items():
            if key not in ("move", "layers", "part", "expression") and (isinstance(value, bool) or not isinstance(value, (int, float))):
                raise ValueError(f"{where}: `{key}` of move `{kind}` of gesture {name!r} must be a number, got {value!r}")
    return {"about": str(gesture.get("about", "")), "seconds": float(seconds), "moves": gesture["moves"]}


def names_anywhere() -> set[str]:
    """Every gesture name some character can play. A character whose definitions are broken adds none of its own."""
    found = set(BUILTIN)
    for character in characters.names():
        try:
            found |= set(known(character))
        except ValueError:
            pass
    return found


def known(character: str | None = None) -> dict[str, dict[str, Any]]:
    """Every gesture a character can play: the built-in ones, then its own, which win. Raises ValueError for a bad definition."""
    found = {name: dict(gesture) for name, gesture in BUILTIN.items()}
    if character:
        own = characters.options(character).get("gestures", {})
        if not isinstance(own, dict):
            raise ValueError(f"character.toml of {character!r}: `gestures` must be a table")
        for name, gesture in own.items():
            found[name] = _checked(name, gesture, f"character.toml of {character!r}")
    return found


class Queue:
    """The gestures fired since the server started, numbered. A page asks for those after the last number it saw."""

    def __init__(self, keep: int = 50) -> None:
        self.epoch = secrets.token_hex(4)  # tells a page that the server started again, so its number means nothing now
        self._lock = threading.Lock()
        self._fired: list[tuple[int, str]] = []
        self._last = 0
        self._keep = keep

    def fire(self, name: str) -> int:
        with self._lock:
            self._last += 1
            self._fired = [*self._fired, (self._last, name)][-self._keep :]
            return self._last

    def after(self, seen: int, epoch: str = "") -> dict[str, Any]:
        """A page that has seen nothing yet (`seen` below 0) gets the current number and no old gestures. A page
        that counted under an earlier start of the server gets everything fired since this start."""
        with self._lock:
            if seen >= 0 and epoch and epoch != self.epoch:
                seen = 0
            names = [name for number, name in self._fired if number > seen] if seen >= 0 else []
            return {"seq": self._last, "epoch": self.epoch, "fired": names}


def fire(host: str, port: int, name: str) -> int:
    """Tell a running page server to play a gesture. Raises OSError when no server answers."""
    address = f"http://{host}:{port}/hub/gesture?name={urllib.parse.quote(name)}"
    request = urllib.request.Request(address, method="POST", data=b"")
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return int(json.loads(response.read().decode("utf-8"))["seq"])
    except urllib.error.HTTPError as error:
        raise OSError(f"the page server refused the gesture: {error.code} {error.read().decode('utf-8', 'replace')[:200]}") from error
