"""`hub doctor`: is this machine ready? One line per check. Secrets are reported by name only.

Exit code 1 when something every project needs is missing. Missing secrets and optional tools are
notes: they only matter for the part that uses them.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import config, paths

# Every secret the system reads today, and what needs it. docs/accounts.md says how to get each one.
SECRETS = {
    "TWITCH_STREAM_KEY": "streaming to Twitch",
    "KICK_STREAM_URL": "streaming to Kick",
    "KICK_STREAM_KEY": "streaming to Kick",
    "YOUTUBE_STREAM_KEY": "streaming to YouTube",
}

Check = tuple[str, str, str]  # state (ok, MISS or note), label, detail


def _nvenc_works() -> bool:
    """A tiny real encode. ffmpeg lists the NVIDIA encoder on machines that have no NVIDIA card."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    try:
        done = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:r=30:d=0.2",
             "-c:v", "h264_nvenc", "-f", "null", "-"],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=30, creationflags=0x08000000 if os.name == "nt" else 0,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def _mediamtx() -> str | None:
    name = "mediamtx.exe" if os.name == "nt" else "mediamtx"
    installed = paths.data_dir() / "cache" / "bin" / name
    return str(installed) if installed.exists() else shutil.which("mediamtx")


def _avatar_engine() -> str | None:
    chosen = str(config.load_settings()["avatar"].get("engine_dir", "")).strip()
    folder = Path(chosen).expanduser() if chosen else paths.data_dir() / "cache" / "keshin2d"
    return str(folder) if (folder / "index.html").is_file() else None


def _characters(data: Path) -> list[str]:
    folder = data / "characters"
    return sorted(entry.name for entry in folder.iterdir() if (entry / "model" / "model.json").is_file()) if folder.is_dir() else []


def checks() -> list[Check]:
    data = paths.data_dir()
    secrets = config.Secrets()

    def need(ok: bool) -> str:
        return "ok" if ok else "MISS"

    def nice(ok: bool) -> str:
        return "ok" if ok else "note"

    results: list[Check] = [
        (need(sys.version_info >= (3, 12)), "python 3.12 or newer", sys.version.split()[0]),
        (need(data.exists()), "data folder", f"{data}" if data.exists() else "missing; run `hub data init`"),
    ]
    for tool in ("ffmpeg", "ffprobe"):
        found = shutil.which(tool)
        results.append((need(found is not None), tool, found or "not on PATH"))
    nvenc = _nvenc_works()
    results.append((nice(nvenc), "NVIDIA encoder", "works" if nvenc else "not usable here; renders use the processor"))
    relay = _mediamtx()
    results.append((nice(relay is not None), "MediaMTX (the relay)", relay or "not installed; run `hub live relay install`"))
    engine = _avatar_engine()
    results.append((nice(engine is not None), "avatar engine", engine or "not installed; run `hub avatar install`"))
    characters = _characters(data)
    results.append((nice(bool(characters)), "avatar characters", ", ".join(characters) or "none; add a built model with `hub avatar add`"))
    for name, purpose in SECRETS.items():
        results.append((nice(secrets.has(name)), f"secret {name}", "set" if secrets.has(name) else f"not set; needed for {purpose}"))
    return results


def run(_: argparse.Namespace) -> int:
    results = checks()
    for state, label, detail in results:
        print(f"{state:<4} {label}: {detail}")
    return 1 if any(state == "MISS" for state, _, _ in results) else 0
