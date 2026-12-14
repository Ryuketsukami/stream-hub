"""Settings and secrets.

Settings: `data/config.toml` laid over `hub/defaults.toml`. Safe to print.
Secrets: `data/secrets.env`, with the process environment winning. Never printed; ask by name.

Files a person edits are read as "utf-8-sig": Windows editors and PowerShell 5 put a byte-order mark
at the start, which would otherwise break the first line.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from . import paths

DEFAULTS = Path(__file__).with_name("defaults.toml")


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_settings(data: Path | None = None) -> dict[str, Any]:
    settings = tomllib.loads(DEFAULTS.read_text(encoding="utf-8"))
    personal = (data or paths.data_dir()) / "config.toml"
    if personal.exists():
        settings = _merge(settings, tomllib.loads(personal.read_text(encoding="utf-8-sig")))
    return settings


def parse_env(text: str) -> dict[str, str]:
    """KEY=value lines. Blank lines and # comments are skipped; surrounding quotes are removed."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


class Secrets:
    """Looks secrets up by name. Has no way to list values, on purpose."""

    def __init__(self, data: Path | None = None) -> None:
        path = (data or paths.data_dir()) / "secrets.env"
        self._values = parse_env(path.read_text(encoding="utf-8-sig")) if path.exists() else {}

    def get(self, name: str) -> str | None:
        return os.environ.get(name) or self._values.get(name) or None

    def require(self, name: str) -> str:
        value = self.get(name)
        if not value:
            raise KeyError(f"secret {name} is not set; add it to data/secrets.env (see docs/accounts.md)")
        return value

    def has(self, name: str) -> bool:
        return self.get(name) is not None
