"""Alerts play one at a time, in the order they arrived."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .rules import Alert

HISTORY_SIZE = 50
OUTCOMES = ("played", "skipped", "cleared", "timeout")


@dataclass
class Entry:
    key: str  # unique for this queue; the overlay reports the end of an alert by its key
    alert: Alert
    state: str = "waiting"  # waiting, playing, then one of OUTCOMES


class AlertQueue:
    def __init__(self, history_size: int = HISTORY_SIZE, prefix: str = "a") -> None:
        self.waiting: deque[Entry] = deque()
        self.current: Entry | None = None
        self.history: deque[Entry] = deque(maxlen=history_size)  # oldest first
        self.paused = False
        self._prefix = prefix
        self._count = 0

    def add(self, alert: Alert) -> Entry:
        self._count += 1
        entry = Entry(f"{self._prefix}{self._count}", alert)
        self.waiting.append(entry)
        return entry

    def next_up(self) -> Entry | None:
        """The entry that may start now: nothing is playing, the queue is not paused, one is waiting."""
        if self.paused or self.current is not None or not self.waiting:
            return None
        return self.waiting[0]

    def start_next(self) -> Entry | None:
        entry = self.next_up()
        if entry is not None:
            self.waiting.popleft()
            entry.state = "playing"
            self.current = entry
        return entry

    def finish(self, key: str, outcome: str = "played") -> bool:
        """End the playing alert if it is the one named. A late report for an older alert changes nothing."""
        if outcome not in OUTCOMES:
            raise ValueError(f"unknown outcome {outcome!r}; expected one of {', '.join(OUTCOMES)}")
        if self.current is None or self.current.key != key:
            return False
        self.current.state = outcome
        self.history.append(self.current)
        self.current = None
        return True

    def skip(self) -> bool:
        return self.current is not None and self.finish(self.current.key, "skipped")

    def clear(self) -> int:
        """Drop the playing alert and everything waiting. Returns how many were dropped."""
        dropped = ([self.current] if self.current else []) + list(self.waiting)
        self.current = None
        self.waiting.clear()
        for entry in dropped:
            entry.state = "cleared"
            self.history.append(entry)
        return len(dropped)

    def pause(self) -> None:
        """Hold the queue. The alert on screen plays to its end; nothing starts after it."""
        self.paused = True

    def resume(self) -> None:
        self.paused = False
