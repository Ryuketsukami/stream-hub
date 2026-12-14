"""The settings of the clips project: `[clips]` from the hub settings laid over the defaults below."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from hub import config

# Settings that hub/defaults.toml does not carry yet. Override any of them under [clips] in data/config.toml.
DEFAULTS: dict[str, Any] = {
    # Empty picks by device: large-v3-turbo on a graphics card, small.en (small for other languages) on a processor.
    "whisper_model": "",
    # auto, cuda or cpu.
    "whisper_device": "auto",
    # How much each signal counts in a window's score. Each signal is first scaled to 0..1 against the whole stream.
    "weights": {"markers": 3.0, "chat": 2.0, "donations": 2.0, "loudness": 1.0, "speech": 1.0},
    # How many of the best windows the brief shows and the automatic proposer looks at.
    "top_windows": 12,
    # The automatic proposer starts a short this long before its window, because a moment is marked after it happens.
    "lead_seconds": 10,
    # The length of an automatically proposed long video.
    "long_seconds": 600,
    # The part of a stacked short's height that the screen takes. The avatar takes the rest.
    "stack_screen_share": 0.5,
    "caption_font": "Arial",
}


def load(data: Path | None = None) -> dict[str, Any]:
    settings = config.load_settings(data)
    personal = settings.get("clips", {})
    merged = {**DEFAULTS, **personal}
    merged["weights"] = {**DEFAULTS["weights"], **personal.get("weights", {})}
    merged["language"] = settings["stream"]["language"]
    return merged
