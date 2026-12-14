"""Where the relay sends the stream: one address per platform, built from settings and secrets."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from hub.config import Secrets

HIDDEN = "***"
_SECRET_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://[^\s'\"<>]+", re.IGNORECASE)


@dataclass(frozen=True)
class Target:
    name: str
    # Both hold the stream key, so neither shows up when a target is printed.
    address: str = field(repr=False)
    key: str = field(repr=False)


@dataclass(frozen=True)
class Resolved:
    targets: list[Target]
    # Enabled platforms that cannot be used yet, each with the reason. Reasons name secrets, never show them.
    skipped: dict[str, str]


def _why_not(name: str, platform: dict[str, Any] | None, secrets: Secrets) -> str | None:
    if platform is None:
        return f"no [platforms.{name}] section in the settings"
    if "key_secret" not in platform:
        return f"no key_secret in [platforms.{name}]"
    names = [str(platform[option]) for option in ("ingest_secret", "key_secret") if option in platform]
    if not all(_SECRET_NAME.fullmatch(secret) for secret in names):
        # Not shown: a key pasted into the settings by mistake must not be printed back.
        return f"key_secret and ingest_secret in [platforms.{name}] take the name of a secret in capitals, not its value"
    missing = [secret for secret in names if not secrets.has(secret)]
    if missing:
        return f"not set: {', '.join(missing)}"
    return None


def _is_rtmp(address: str) -> bool:
    try:
        parts = urlsplit(address)
    except ValueError:
        return False
    return parts.scheme.lower() in ("rtmp", "rtmps") and bool(parts.hostname)


def resolve(settings: dict[str, Any], secrets: Secrets) -> Resolved:
    """The enabled platforms, split into those ready to receive the stream and those not configured."""
    targets: list[Target] = []
    skipped: dict[str, str] = {}
    for name in dict.fromkeys(settings["stream"]["platforms"]):
        platform = settings.get("platforms", {}).get(name)
        reason = _why_not(name, platform, secrets)
        if reason is None:
            from_secret = platform.get("ingest_secret")
            ingest = secrets.require(from_secret) if from_secret else str(platform.get("ingest", ""))
            if not _is_rtmp(ingest):
                reason = f"the address in {from_secret or 'ingest'} must start with rtmp:// or rtmps:// and name a host"
        if reason is not None:
            skipped[name] = reason
            continue
        key = secrets.require(platform["key_secret"])
        # Joined the way OBS joins its "Server" and "Stream key" fields.
        targets.append(Target(name=name, address=f"{ingest.rstrip('/')}/{key}", key=key))
    return Resolved(targets, skipped)


def redact(address: str) -> str:
    """The address with everything after the host hidden: rtmps://host:443/***"""
    try:
        parts = urlsplit(address)
    except ValueError:
        return HIDDEN
    host = parts.netloc.rpartition("@")[2]
    if not parts.scheme or not host:
        return HIDDEN
    if "@" in parts.path + parts.query + parts.fragment:
        # A password or key with "/", "?" or "#" in it: where the host starts cannot be told, so it is hidden too.
        return f"{parts.scheme}://{HIDDEN}"
    return f"{parts.scheme}://{host}/{HIDDEN}"


def _redact_found(found: re.Match[str]) -> str:
    address = found.group().rstrip(".,:;")
    return redact(address) + found.group()[len(address):]


def scrub(text: str, secrets: Iterable[str]) -> str:
    """Text that is safe to show: every secret in it is hidden, and every address is redacted."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, HIDDEN)
    return _ADDRESS.sub(_redact_found, text)
