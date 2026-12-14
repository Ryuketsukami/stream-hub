"""One folder per stream. Everything made after the stream reads it.

    data/sessions/<id>/
        session.json     title, platforms, start and end, files
        markers.jsonl    moments marked during the stream
        events.jsonl     donations and other alerts
        chat.jsonl       chat lines from every platform
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import paths


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "stream"


@dataclass
class Session:
    id: str
    title: str
    started_at: str
    ended_at: str | None = None
    platforms: list[str] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)

    @property
    def folder(self) -> Path:
        return paths.data_dir() / "sessions" / self.id

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "session.json").write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")

    def append(self, log: str, record: dict[str, Any]) -> dict[str, Any]:
        """Add one line to markers, events or chat. Every line gets the time it was written."""
        if log not in ("markers", "events", "chat"):
            raise ValueError(f"unknown session log {log!r}; expected markers, events or chat")
        record = {"at": _now(), **record}
        with (self.folder / f"{log}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    def read(self, log: str) -> list[dict[str, Any]]:
        path = self.folder / f"{log}.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def end(self) -> None:
        self.ended_at = _now()
        self.save()


def new(title: str, platforms: list[str] | None = None, when: datetime | None = None) -> Session:
    when = when or datetime.now(timezone.utc)
    session = Session(
        id=f"{when:%Y-%m-%d_%H%M}-{_slug(title)}",
        title=title,
        started_at=when.isoformat(timespec="seconds"),
        platforms=list(platforms or []),
    )
    session.save()
    return session


def load(session_id: str) -> Session:
    path = paths.data_dir() / "sessions" / session_id / "session.json"
    if not path.exists():
        raise FileNotFoundError(f"no session {session_id!r} in {path.parent.parent}")
    return Session(**json.loads(path.read_text(encoding="utf-8")))


def all_ids() -> list[str]:
    root = paths.data_dir() / "sessions"
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if (p / "session.json").exists())


def latest() -> Session | None:
    ids = all_ids()
    return load(ids[-1]) if ids else None
