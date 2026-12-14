"""Passes the relay's stream on to each platform: one ffmpeg per platform, each watched on its own.

A forwarder that ends is started again without touching the others. What every forwarder is doing
is written to data/cache/relay-status.json on each change.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from . import proc
from .targets import Target, scrub

STATUS_NAME = "relay-status.json"
# Seconds to wait before starting a failed forwarder again: the first failure, the second, and so on.
BACKOFF = (1, 2, 5, 10, 30)
# Seconds between looks for the stream while there is none.
WAIT_POLL = 2.0
# A forwarder that delivered for this long starts the backoff over when it fails.
STABLE_AFTER = 30.0
# ffmpeg gives up on a connection that is silent for this long, in microseconds.
IO_TIMEOUT = "10000000"

_PROGRESS = re.compile(r"[a-z0-9_]+=")
_BYTES_SENT = re.compile(r"total_size=0*[1-9]")
# ffmpeg starts many lines with the part that spoke and its place in memory: "[out#0/flv @ 0x5a4d9a0e1980] ".
# Windows builds print the place without the "0x".
_SPEAKER = re.compile(r"^\[[^\]]* @ (0x)?[0-9a-fA-F]+\] ")


class Process(Protocol):
    stdout: Iterable[str]

    def wait(self) -> int: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...


Spawn = Callable[[list[str]], Process]
Announce = Callable[[str, str, str | None], None]


def backoff(failures: int) -> float:
    """Seconds to wait after this many failures in a row."""
    return BACKOFF[min(failures, len(BACKOFF)) - 1]


def command(ffmpeg: str, source: str, address: str) -> list[str]:
    """Copy the stream from the relay to one platform. Nothing is re-encoded."""
    return [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-progress", "pipe:1",
        "-rw_timeout", IO_TIMEOUT, "-i", source,
        "-c", "copy", "-f", "flv", "-rw_timeout", IO_TIMEOUT, address,
    ]  # fmt: skip


def run_ffmpeg(arguments: list[str]) -> subprocess.Popen[str]:
    """Progress and errors come back on one pipe, so one reader is enough and nothing can fill up unread."""
    return proc.spawn(
        arguments, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace"
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Status:
    """What each forwarder is doing. Every change is written to the status file and announced."""

    def __init__(self, path: Path, names: Iterable[str], announce: Announce | None = None) -> None:
        self._path = path
        self._announce = announce
        self._lock = threading.Lock()
        started = _now()
        self._targets: dict[str, dict[str, Any]] = {
            name: {"state": "waiting", "since": started, "restarts": 0, "last_error": None} for name in names
        }
        self._write()

    def set(self, name: str, state: str, error: str | None = None) -> None:
        """Move a target to a state. `error` must already be free of secrets."""
        with self._lock:
            target = self._targets[name]
            moved = target["state"] != state
            if not moved and error in (None, target["last_error"]):
                return
            if moved:
                target["state"], target["since"] = state, _now()
            if error is not None:
                target["last_error"] = error
            self._write()
            if moved and self._announce:
                self._announce(name, state, error)

    def restarted(self, name: str) -> None:
        with self._lock:
            self._targets[name]["restarts"] += 1
            self._write()

    def _write(self) -> None:
        part = self._path.with_name(self._path.name + ".part")
        try:
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_text(json.dumps({"updated_at": _now(), "targets": self._targets}, indent=2) + "\n", encoding="utf-8")
            for _ in range(20):
                try:
                    os.replace(part, self._path)
                    return
                except PermissionError:
                    # Windows refuses while `hub live relay status` has the file open. It closes it at once.
                    time.sleep(0.05)
        except OSError:
            # The stream matters more than the file. A write that fails is made up for by the next change.
            pass


class Forwarder:
    """Keeps one platform fed: runs ffmpeg, and starts it again when it ends."""

    def __init__(
        self,
        target: Target,
        source: str,
        ffmpeg: str,
        status: Status,
        spawn: Spawn = run_ffmpeg,
        pause: Callable[[float], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._target = target
        self._source = source
        self._ffmpeg = ffmpeg
        self._status = status
        self._spawn = spawn
        self._stopping = threading.Event()
        # Waits that many seconds; true means stop now.
        self._pause = pause or self._stopping.wait
        self._clock = clock
        self._lock = threading.Lock()
        self._process: Process | None = None

    def run(self) -> None:
        name = self._target.name
        try:
            self._keep_running()
        except OSError as error:
            self._status.set(name, "stopped", scrub(f"{type(error).__name__}: {error}", [self._target.key])[:300])
        finally:
            self.kill()
            self._status.set(name, "stopped")

    def _keep_running(self) -> None:
        name = self._target.name
        failures = 0
        while (process := self._start()) is not None:
            delivered_at, said = self._follow(process)
            code = process.wait()
            if self._stopping.is_set():
                return
            # ffmpeg ends with 0 when the stream ends, and names the relay only when it cannot read from it.
            # Either way the platform is not at fault: there is no stream to send.
            if code == 0 or any(self._source in line for line in said):
                failures = 0
                self._status.set(name, "waiting")
                if self._pause(WAIT_POLL):
                    return
                continue
            if delivered_at is not None and self._clock() - delivered_at >= STABLE_AFTER:
                failures = 0
            failures += 1
            reason = _SPEAKER.sub("", said[-1]) if said else f"ffmpeg ended with code {code}"
            self._status.set(name, "retrying", scrub(reason, [self._target.key])[:300])
            if self._pause(backoff(failures)):
                return
            self._status.restarted(name)

    def _start(self) -> Process | None:
        with self._lock:
            if self._stopping.is_set():
                return None
            self._process = self._spawn(command(self._ffmpeg, self._source, self._target.address))
            return self._process

    def _follow(self, process: Process) -> tuple[float | None, Sequence[str]]:
        """Read ffmpeg until it ends. Returns when it first delivered data, if it did, and what else it said."""
        delivered_at: float | None = None
        said: deque[str] = deque(maxlen=20)
        for line in process.stdout:
            line = line.strip()
            if not _PROGRESS.match(line):
                if line:
                    said.append(line)
            elif delivered_at is None and _BYTES_SENT.match(line):
                delivered_at = self._clock()
                self._status.set(self._target.name, "up")
        return delivered_at, said

    def stop(self) -> None:
        self._stopping.set()
        with self._lock:
            if self._process is not None:
                self._process.terminate()

    def kill(self) -> None:
        with self._lock:
            if self._process is not None:
                self._process.kill()


class Supervisor:
    """All the forwarders, one thread each."""

    def __init__(
        self,
        targets: Sequence[Target],
        source: str,
        ffmpeg: str,
        status_path: Path,
        announce: Announce | None = None,
        spawn: Spawn = run_ffmpeg,
    ) -> None:
        self.status = Status(status_path, [target.name for target in targets], announce)
        self._forwarders = [Forwarder(target, source, ffmpeg, self.status, spawn) for target in targets]
        self._threads = [
            threading.Thread(target=forwarder.run, name=f"forward-{target.name}", daemon=True)
            for forwarder, target in zip(self._forwarders, targets)
        ]

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def stop(self, grace: float = 5.0) -> None:
        """Ask every ffmpeg to end, give them a moment, then end the ones still running."""
        for forwarder in self._forwarders:
            forwarder.stop()
        deadline = time.monotonic() + grace
        for thread in self._threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        for forwarder in self._forwarders:
            forwarder.kill()
        for thread in self._threads:
            thread.join()
