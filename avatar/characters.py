"""Characters: built avatar models in the data folder, one folder each.

    data/characters/<name>/model/model.json   the model the engine loads (plus its parts/ folder)
    data/characters/<name>/character.toml     optional: named views, extra page options

The engine expects models inside its own `models/` folder. The page server maps
`/models/<name>/` to the character's folder instead, so personal models never sit in the engine's clone.
"""
from __future__ import annotations

import re
import shutil
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import quote

from hub import paths

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
MODES = ("camera", "mouse", "demo")
BACKGROUNDS = ("transparent", "green", "dark", "white", "room")


def characters_dir() -> Path:
    return paths.data_dir() / "characters"


def model_dir(name: str) -> Path:
    return characters_dir() / name / "model"


def names() -> list[str]:
    folder = characters_dir()
    if not folder.is_dir():
        return []
    return sorted(entry.name for entry in folder.iterdir() if NAME.fullmatch(entry.name) and (entry / "model" / "model.json").is_file())


def add(name: str, source: Path, replace: bool = False) -> Path:
    """Copy a built model folder (the one holding model.json) into the data folder as character `name`."""
    if not NAME.fullmatch(name):
        raise ValueError(f"a character name is letters, digits, `_` and `-`, got {name!r}")
    if not (source / "model.json").is_file():
        raise ValueError(f"{source} holds no model.json; point at the model folder the engine's build wrote (models/<name>)")
    target = model_dir(name)
    if target.exists():
        if not replace:
            raise ValueError(f"character {name!r} already has a model; pass --replace to overwrite it")
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)
    return target


def options(name: str) -> dict[str, Any]:
    """The character's own settings file, or nothing. Raises ValueError when the file cannot be read as TOML."""
    path = characters_dir() / name / "character.toml"
    if not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path} is not valid TOML: {error}") from error


def page_url(settings: dict[str, Any], name: str, view: str | None = None, mode: str | None = None, background: str | None = None) -> str:
    """The address of the avatar page for a browser source. Raises ValueError for an unknown view, mode or background."""
    avatar = settings["avatar"]
    own = options(name)
    mode = mode or str(avatar["mode"])
    background = background or str(avatar["background"])
    view = view or str(avatar["view"])
    if mode not in MODES:
        raise ValueError(f"mode is one of {', '.join(MODES)}, got {mode!r}")
    if background not in BACKGROUNDS:
        raise ValueError(f"background is one of {', '.join(BACKGROUNDS)}, got {background!r}")
    views = own.get("views", {})
    if view != "default" and view not in views:
        known = ", ".join(["default", *views])
        raise ValueError(f"character {name!r} has no view {view!r} (it has: {known}); add it under [views] in its character.toml")
    parts = [f"model={quote(name)}", "ui=0", f"bg={background}", f"mode={mode}"]
    if view != "default":
        parts.append(str(views[view]).strip("&?"))
    extra = str(own.get("page", "")).strip("&?")
    if extra:
        parts.append(extra)
    host = {"": "127.0.0.1", "0.0.0.0": "127.0.0.1"}.get(str(avatar["host"]), str(avatar["host"]))
    return f"http://{host}:{int(avatar['port'])}/index.html?{'&'.join(parts)}"
