"""`hub live`: the relay that sends one stream to every platform."""
from __future__ import annotations

import argparse
import contextlib
import json
import shutil
import signal
import sys
import time
from datetime import datetime

from hub import config

from . import forward, mediamtx, proc, targets

_STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK")
# `hub live relay down` asks a running relay to stop by creating this file. A file works the same on
# Windows and Linux and from another session, where a signal does not.
STOP_NAME = "relay.stop"


def _targets(_: argparse.Namespace) -> int:
    settings = config.load_settings()
    found = targets.resolve(settings, config.Secrets())
    for name in settings["stream"]["platforms"]:
        print(f"{name}: not configured ({found.skipped[name]})" if name in found.skipped else f"{name}: configured")
    return 0


def _relay_install(_: argparse.Namespace) -> int:
    try:
        program = mediamtx.install()
    except (RuntimeError, OSError) as error:
        print(f"MediaMTX was not installed: {error}", file=sys.stderr)
        return 1
    print(f"MediaMTX {mediamtx.VERSION} is installed: {program}")
    return 0


def _say(name: str, state: str, error: str | None) -> None:
    reason = f": {error}" if error and state in ("retrying", "stopped") else ""
    print(f"{datetime.now():%H:%M:%S} {name} {state}{reason}", flush=True)


def _relay_up(_: argparse.Namespace) -> int:
    settings = config.load_settings()
    found = targets.resolve(settings, config.Secrets())
    for name, reason in found.skipped.items():
        print(f"{name}: not configured ({reason}), skipped", flush=True)
    if not found.targets:
        print("no platform is configured, so there is nowhere to send the stream; see `hub live targets`", file=sys.stderr)
        return 1
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        print("ffmpeg is not on PATH; see `hub doctor`", file=sys.stderr)
        return 1
    if mediamtx.find() is None:
        print("MediaMTX is not installed; run `hub live relay install`", file=sys.stderr)
        return 1

    relay = mediamtx.Relay.from_settings(settings)
    if relay.taken():
        # Checked before anything is written, so a second start cannot spoil the files of a relay that is running.
        print(f"something already listens on {relay.listens_on}; is the relay already running?", file=sys.stderr)
        return 1
    stop_requested = False
    stop_file = mediamtx.cache_dir() / STOP_NAME
    stop_file.unlink(missing_ok=True)

    def request_stop(*_: object) -> None:
        # Only sets a flag: a signal can arrive at any point, and a flag cannot get stuck on a lock.
        nonlocal stop_requested
        stop_requested = True

    with contextlib.ExitStack() as cleanup:
        for number in (getattr(signal, name) for name in _STOP_SIGNALS if hasattr(signal, name)):
            earlier = signal.getsignal(number)
            if earlier is signal.SIG_IGN:
                # Left alone, so that `nohup hub live relay up` survives the terminal closing.
                continue
            signal.signal(number, request_stop)
            cleanup.callback(signal.signal, number, signal.SIG_DFL if earlier is None else earlier)
        server = mediamtx.start(mediamtx.write_config(relay))
        cleanup.callback(print, "relay stopped", flush=True)
        cleanup.callback(proc.stop, server)
        supervisor = forward.Supervisor(found.targets, relay.address, ffmpeg, mediamtx.cache_dir() / forward.STATUS_NAME, _say)
        names = ", ".join(target.name for target in found.targets)
        print(f"relay takes the stream at rtmp://{relay.listens_on}/{relay.path} and sends it to: {names}", flush=True)
        supervisor.start()
        cleanup.callback(supervisor.stop)
        while not stop_requested:
            if stop_file.exists():
                stop_file.unlink(missing_ok=True)
                break
            code = server.poll()
            if code is not None:
                log = (mediamtx.cache_dir() / mediamtx.LOG_NAME).read_text(encoding="utf-8", errors="replace").strip()
                print(f"MediaMTX stopped with code {code}, so the relay stops too. It said:\n{log[-2000:]}", file=sys.stderr)
                return 1
            time.sleep(0.2)
    return 0


def _relay_down(_: argparse.Namespace) -> int:
    relay = mediamtx.Relay.from_settings(config.load_settings())
    if not relay.taken():
        print(f"nothing listens on {relay.listens_on}; the relay is not running")
        return 0
    stop_file = mediamtx.cache_dir() / STOP_NAME
    stop_file.parent.mkdir(parents=True, exist_ok=True)
    stop_file.write_text("stop\n", encoding="utf-8")
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if not relay.taken():
            print("relay stopped")
            return 0
        time.sleep(0.2)
    stop_file.unlink(missing_ok=True)
    print(f"{relay.listens_on} still answers after 20 seconds; whatever listens there is not a relay started by `hub live relay up`", file=sys.stderr)
    return 1


def _relay_status(_: argparse.Namespace) -> int:
    path = mediamtx.cache_dir() / forward.STATUS_NAME
    if not path.exists():
        print("no status yet; start the relay with `hub live relay up`", file=sys.stderr)
        return 1
    status = json.loads(path.read_text(encoding="utf-8"))
    rows = [("platform", "state", "since", "restarts", "last error")]
    for name, target in status["targets"].items():
        rows.append((name, target["state"], target["since"], str(target["restarts"]), target["last_error"] or ""))
    widths = [max(len(row[column]) for row in rows) for column in range(4)]
    for row in rows:
        print("  ".join([*(cell.ljust(width) for cell, width in zip(row, widths)), row[4]]).rstrip())
    return 0


def register(commands: argparse._SubParsersAction) -> None:
    live = commands.add_parser("live", help="send one stream to every platform").add_subparsers(dest="action", required=True)
    live.add_parser("targets", help="which platforms are enabled and configured").set_defaults(run=_targets)
    relay = live.add_parser("relay", help="the relay between OBS and the platforms").add_subparsers(dest="relay_action", required=True)
    relay.add_parser("install", help="download MediaMTX into data/cache/bin").set_defaults(run=_relay_install)
    relay.add_parser("up", help="run the relay until Ctrl+C or `hub live relay down`").set_defaults(run=_relay_up)
    relay.add_parser("down", help="stop a running relay from another terminal").set_defaults(run=_relay_down)
    relay.add_parser("status", help="what each platform's forwarder is doing").set_defaults(run=_relay_status)
