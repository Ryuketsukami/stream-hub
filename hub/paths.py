"""Where things live.

Everything personal (settings, secrets, characters, recordings, tokens) sits in ONE folder, the data
folder, which git ignores. Copy that folder to move or back up a whole setup.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_ENV = "STREAMHUB_DATA"

# Sub-folders of the data folder. Created by `hub data init`.
DATA_LAYOUT = ("sessions", "characters", "tokens", "alerts", "obs", "cache")


def data_dir() -> Path:
    """The personal data folder: $STREAMHUB_DATA if set, else `data/` at the repo root."""
    override = os.environ.get(DATA_ENV)
    return Path(override).expanduser().resolve() if override else REPO_ROOT / "data"


def example_dir() -> Path:
    return REPO_ROOT / "data.example"
