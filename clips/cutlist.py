"""The cut list: which parts of the recording become clips. `cutlist.json` is a list of clips."""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any

from hub import session as sessions
from hub.session import Session

CUTLIST = "cutlist.json"
KINDS = ("short", "long")
LAYOUTS = {"short": ("stack", "pad"), "long": ("full",)}
STATUSES = ("proposed", "approved", "rejected", "rendered")
SHORT_MAX_SECONDS = 180
LONG_MIN_SECONDS = 180
# How far past the end of the recording a clip may reach, to forgive rounding.
END_SLACK_SECONDS = 0.05
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
REQUIRED = ("id", "kind", "start", "end", "title", "layout")


class CutlistError(ValueError):
    """The cut list is wrong. `errors` holds one line per problem."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors


@dataclass
class Clip:
    id: str
    kind: str
    start: float
    end: float
    title: str
    layout: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    reason: str = ""
    status: str = "proposed"

    @property
    def seconds(self) -> float:
        return self.end - self.start


def _shape_problems(item: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    missing = [key for key in REQUIRED if key not in item]
    if missing:
        problems.append(f"missing {', '.join(missing)}")
    extra = sorted(set(item) - set(Clip.__dataclass_fields__))
    if extra:
        problems.append(f"unknown fields {', '.join(extra)}")
    for key in ("start", "end"):
        if key in item and (isinstance(item[key], bool) or not isinstance(item[key], (int, float))):
            problems.append(f"{key} must be seconds as a number, got {item[key]!r}")
    for key in ("id", "kind", "title", "layout", "description", "reason", "status"):
        if key in item and not isinstance(item[key], str):
            problems.append(f"{key} must be text, got {item[key]!r}")
    tags = item.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        problems.append(f"tags must be a list of text, got {tags!r}")
    return problems


def parse(data: Any) -> list[Clip]:
    """Clips from decoded JSON. Raises CutlistError when the shape is wrong."""
    if not isinstance(data, list):
        raise CutlistError([f"the cut list must be a JSON list of clips, got {type(data).__name__}"])
    clips: list[Clip] = []
    errors: list[str] = []
    for position, item in enumerate(data):
        if not isinstance(item, dict):
            errors.append(f"clip number {position + 1}: must be a JSON object, got {type(item).__name__}")
            continue
        name = f"clip {item['id']!r}" if "id" in item else f"clip number {position + 1}"
        problems = _shape_problems(item)
        errors.extend(f"{name}: {problem}" for problem in problems)
        if not problems:
            clips.append(Clip(**{**item, "start": float(item["start"]), "end": float(item["end"])}))
    if errors:
        raise CutlistError(errors)
    return clips


def validate(clips: list[Clip], duration: float, can_stack: bool = True) -> list[str]:
    """Every rule a cut list must keep, checked against a recording `duration` seconds long. Returns the problems."""
    errors: list[str] = []
    for clip_id, count in Counter(clip.id for clip in clips).items():
        if count > 1:
            errors.append(f"clip id {clip_id!r} is used {count} times; every id must be unique")
    for clip in clips:
        name = f"clip {clip.id!r}"
        if not ID_PATTERN.fullmatch(clip.id):
            errors.append(f"{name}: the id becomes a file name, so it may only use letters, digits, - and _")
        if not clip.title.strip():
            errors.append(f"{name}: the title is empty")
        if clip.status not in STATUSES:
            errors.append(f"{name}: status {clip.status!r} is not one of {', '.join(STATUSES)}")
        if clip.kind not in KINDS:
            errors.append(f"{name}: kind {clip.kind!r} is not one of {', '.join(KINDS)}")
        elif clip.layout not in LAYOUTS[clip.kind]:
            errors.append(f"{name}: layout {clip.layout!r} does not fit a {clip.kind}; use {' or '.join(LAYOUTS[clip.kind])}")
        elif clip.layout == "stack" and not can_stack:
            errors.append(f"{name}: layout 'stack' needs avatar.mp4 and screen.mp4, which this session does not have; use pad")
        if clip.end <= clip.start:
            errors.append(f"{name}: end {clip.end} is not after start {clip.start}")
            continue
        if clip.start < 0 or clip.end > duration + END_SLACK_SECONDS:
            errors.append(f"{name}: {clip.start} to {clip.end} is outside the recording, which runs from 0 to {duration:.2f}")
        if clip.kind == "short" and clip.seconds > SHORT_MAX_SECONDS:
            errors.append(f"{name}: a short is at most {SHORT_MAX_SECONDS} seconds, this one is {clip.seconds:.1f}")
        if clip.kind == "long" and clip.seconds < LONG_MIN_SECONDS <= duration:
            errors.append(
                f"{name}: a long is at least {LONG_MIN_SECONDS} seconds, this one is {clip.seconds:.1f}"
                f" and the recording is {duration:.1f}"
            )
    return errors


def load(session: Session) -> list[Clip]:
    path = session.folder / CUTLIST
    if not path.exists():
        raise CutlistError([f"no cut list yet: {path}. Write one from the brief, or run `hub clips propose --auto`"])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as problem:
        raise CutlistError([f"{path} is not valid JSON: {problem}"]) from problem
    return parse(data)


def save(session: Session, clips: list[Clip]) -> None:
    text = json.dumps([asdict(clip) for clip in clips], ensure_ascii=False, indent=2) + "\n"
    (session.folder / CUTLIST).write_text(text, encoding="utf-8")


def _set_status(session: Session, ids: list[str], status: str, keep: tuple[str, ...]) -> list[Clip]:
    """Give the named clips a status, leave the ones whose status is in `keep`, and return the changed ones."""
    clips = load(session)
    unknown = [clip_id for clip_id in ids if clip_id not in {clip.id for clip in clips}]
    if unknown:
        have = ", ".join(clip.id for clip in clips) or "none"
        raise CutlistError([f"no clip {', '.join(map(repr, unknown))} in the cut list; it has: {have}"])
    changed = [clip for clip in clips if clip.id in ids and clip.status not in (status, *keep)]
    for clip in changed:
        clip.status = status
    save(session, clips)
    return changed


def approve(session: Session, ids: list[str]) -> list[Clip]:
    """Approve the named clips. A rendered clip stays rendered."""
    return _set_status(session, ids, "approved", keep=("rendered",))


def approve_all(session: Session) -> list[Clip]:
    """Approve every clip that is still proposed. Rejected clips stay rejected."""
    return approve(session, [clip.id for clip in load(session) if clip.status == "proposed"])


def reject(session: Session, ids: list[str]) -> list[Clip]:
    return _set_status(session, ids, "rejected", keep=())


def needs_approval(session_id: str, settings: dict[str, Any]) -> bool:
    """True for the streamer's first streams (`approve_first_streams`), counted over all sessions in order."""
    ids = sessions.all_ids()
    if session_id not in ids:
        raise FileNotFoundError(f"no session {session_id!r}; the sessions are: {', '.join(ids) or 'none'}")
    return ids.index(session_id) < settings["approve_first_streams"]


def may_render(clip: Clip, approval_needed: bool) -> bool:
    """A clip is rendered once approved. Past the first streams a proposed clip counts as approved."""
    return clip.status == "approved" or (clip.status == "proposed" and not approval_needed)
