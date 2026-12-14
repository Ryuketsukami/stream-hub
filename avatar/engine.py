"""The avatar engine, Keshin2D-Unlimited: where it is and how to fetch it at a fixed commit."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from hub import paths

REPOSITORY = "https://github.com/sa2kiryo/Keshin2D-Unlimited"
# The commit the first characters were built and recorded with. Move it on purpose, after a look at the engine's changes.
COMMIT = "9233b46678af75cd085bc3e1d9ebf32568b522df"
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def engine_dir(settings: dict[str, Any]) -> Path:
    """`[avatar] engine_dir` when set, else the copy `hub avatar install` fetches into the data folder."""
    chosen = str(settings["avatar"].get("engine_dir", "")).strip()
    return Path(chosen).expanduser() if chosen else paths.data_dir() / "cache" / "keshin2d"


def installed(folder: Path) -> bool:
    return (folder / "index.html").is_file() and (folder / "js").is_dir()


def _git(*arguments: str) -> None:
    done = subprocess.run(["git", *arguments], capture_output=True, text=True, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    if done.returncode != 0:
        raise RuntimeError(f"git {arguments[0]} failed: {done.stderr.strip() or done.stdout.strip()}")


def install(folder: Path) -> None:
    """Clone the engine and check out the fixed commit. Raises RuntimeError with git's own words."""
    if shutil.which("git") is None:
        raise RuntimeError("git is not on PATH")
    if not (folder / ".git").exists():
        if folder.exists() and any(folder.iterdir()):
            raise RuntimeError(f"{folder} exists and is not a clone of the engine")
        folder.parent.mkdir(parents=True, exist_ok=True)
        _git("clone", "--quiet", REPOSITORY, str(folder))
    else:
        _git("-C", str(folder), "fetch", "--quiet", "origin")
    _git("-C", str(folder), "checkout", "--quiet", "--detach", COMMIT)
