"""A character's rig in one folder, so it can be its own (private) git repository.

The engine's build keeps a rig in three places: the built model in `models/<name>`, the settings and prompts in
`partsgen/chars/<name>`, and a work folder outside the engine with every generated picture. A fix later needs
all three. `save` copies them into the character's folder in the data folder; `restore` puts them back.

    data/characters/<name>/model/         the built model (what the page shows)
    data/characters/<name>/build/chars/   settings and prompts
    data/characters/<name>/build/work/    the work folder, without what the tools make again
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import characters

# Check pictures and the export's own copy: every one is written again by the engine's commands.
REMADE = ("_shots", "_audit", "_check", "_uicheck", "model_out", "__pycache__", "*.log", "*.pyc")


def work_root() -> Path:
    """Where the engine keeps work folders (its own rule, `partsgen/tools/kenv.py`)."""
    named = os.environ.get("KESHIN2D_WORK")
    if named:
        return Path(named)
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "keshin2d_work"
    return Path.home() / "keshin2d_work"


def places(name: str, engine: Path, work: Path | None) -> list[tuple[Path, Path]]:
    """Pairs of (the engine's place, the place in the character's folder)."""
    home = characters.characters_dir() / name
    return [
        (engine / "models" / name, home / "model"),
        (engine / "partsgen" / "chars" / name, home / "build" / "chars"),
        (work or work_root() / name, home / "build" / "work"),
    ]


def _copy(source: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(*REMADE))


def save(name: str, engine: Path, work: Path | None = None) -> list[Path]:
    """Copy the rig out of the engine into the character's folder. The model must exist; the other two are skipped when absent."""
    if not characters.NAME.fullmatch(name):
        raise ValueError(f"a character name is letters, digits, `_` and `-`, got {name!r}")
    pairs = places(name, engine, work)
    if not (pairs[0][0] / "model.json").is_file():
        raise ValueError(f"{pairs[0][0]} holds no model.json; is {engine} the engine folder the character was built in?")
    saved = []
    for source, target in pairs:
        if source.is_dir():
            _copy(source, target)
            saved.append(target)
    return saved


def restore(name: str, engine: Path, work: Path | None = None, replace: bool = False) -> list[Path]:
    """Copy the rig from the character's folder back into the engine. Refuses to overwrite unless `replace`."""
    pairs = [(inside, saved) for inside, saved in places(name, engine, work) if saved.is_dir()]
    if not pairs:
        raise ValueError(f"character {name!r} has nothing saved in {characters.characters_dir() / name}")
    if not (engine / "partsgen").is_dir():
        raise ValueError(f"{engine} has no partsgen folder; point --engine at an engine copy with the build tools")
    taken = [str(inside) for inside, _ in pairs if inside.exists()]
    if taken and not replace:
        raise ValueError(f"already there: {', '.join(taken)}; pass --replace to overwrite")
    for inside, saved in pairs:
        _copy(saved, inside)
    return [inside for inside, _ in pairs]
