"""The `[alerts]` settings: `data/config.toml` laid over the defaults stated here."""
from __future__ import annotations

import math
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Mapping

from hub import config

TTS_CHOICES = ("auto", "windows", "espeak", "none")
LOCAL_HOST = "127.0.0.1"


class SettingsError(ValueError):
    """A value under `[alerts]` in config.toml cannot be used."""


@dataclass(frozen=True)
class AlertSettings:
    host: str = LOCAL_HOST
    port: int = 8781
    # Twitch pays one cent per bit; one Kick is worth one cent.
    bits_per_dollar: float = 100.0
    kicks_per_dollar: float = 100.0
    # US dollars for one unit of another currency, for example {"EUR": 1.08}. USD is always 1.
    usd_rates: Mapping[str, float] = field(default_factory=dict)
    tts_engine: str = "auto"

    def __post_init__(self) -> None:
        if self.host != LOCAL_HOST:
            raise SettingsError(f"alerts.host is {self.host!r}; the alerts server only listens on this PC, so it must be {LOCAL_HOST!r}")
        if not _is_int(self.port) or not 1 <= self.port <= 65535:
            raise SettingsError(f"alerts.port is {self.port!r}; expected a whole number from 1 to 65535")
        for name in ("bits_per_dollar", "kicks_per_dollar"):
            if not _is_positive(getattr(self, name)):
                raise SettingsError(f"alerts.{name} is {getattr(self, name)!r}; expected a number above 0")
        if not isinstance(self.usd_rates, Mapping):
            raise SettingsError(f"alerts.usd_rates is {self.usd_rates!r}; expected a table such as EUR = 1.08")
        for code, rate in self.usd_rates.items():
            if not (isinstance(code, str) and len(code) == 3 and code.isalpha() and code.isupper()):
                raise SettingsError(f"alerts.usd_rates has the key {code!r}; expected a three-letter code in capitals, such as EUR")
            if not _is_positive(rate):
                raise SettingsError(f"alerts.usd_rates.{code} is {rate!r}; expected a number above 0")
        if self.tts_engine not in TTS_CHOICES:
            raise SettingsError(f"alerts.tts_engine is {self.tts_engine!r}; expected one of {', '.join(TTS_CHOICES)}")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_positive(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def from_table(table: Mapping[str, Any]) -> AlertSettings:
    known = {f.name for f in fields(AlertSettings)}
    unknown = sorted(set(table) - known)
    if unknown:
        raise SettingsError(f"unknown key alerts.{unknown[0]} in config.toml; known keys: {', '.join(sorted(known))}")
    return AlertSettings(**table)


def load(data: Path | None = None) -> AlertSettings:
    return from_table(config.load_settings(data).get("alerts", {}))
