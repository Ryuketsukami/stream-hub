"""The rules: which tier a donation gets, what the alert says, and whether it is read aloud.

Rules come from `default_rules.toml` in this package with `data/alerts/rules.toml` laid over it.
`decide` is the one place that turns a donation into an alert, and it reads nothing but its arguments.
"""
from __future__ import annotations

import re
import string
import tomllib
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from hub import paths
from hub.config import _merge

from .model import KINDS, Donation, amount_text, clean_text, estimate_usd
from .settings import AlertSettings

DEFAULT_RULES = Path(__file__).with_name("default_rules.toml")
EFFECTS = ("banner", "confetti", "shake", "spotlight")
MAX_SECONDS = 60
HEADLINE_FIELDS = ("user", "amount", "count", "s", "platform", "tier")
SPOKEN_FIELDS = ("headline", "message", *HEADLINE_FIELDS)


class RulesError(ValueError):
    """The rules file cannot be used. The message names the key and the value."""


@dataclass(frozen=True)
class Tier:
    name: str
    min_usd: float
    effect: str
    seconds: float
    speak: bool


@dataclass(frozen=True)
class Rules:
    tiers: tuple[Tier, ...]  # lowest first
    speak_min_usd: float
    max_spoken_chars: int
    voice: str
    cooldown_seconds: float
    blocked_words: tuple[str, ...]
    hidden_name: str
    headlines: Mapping[str, str]
    spoken: str

    def tier_for(self, value_usd: float | None) -> Tier:
        if value_usd is None:
            return self.tiers[0]
        return [tier for tier in self.tiers if tier.min_usd <= value_usd][-1]

    def has_blocked_word(self, text: str) -> bool:
        if not self.blocked_words:
            return False
        words = "|".join(re.escape(_fold(word)) for word in self.blocked_words)
        return re.search(rf"(?<!\w)(?:{words})(?!\w)", _fold(text)) is not None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Alert:
    """What to show for one donation, and what was decided about speech."""

    donation: Donation
    tier: Tier
    value_usd: float | None
    headline: str
    message: str  # cleaned; empty when there is none or it was hidden
    message_hidden: bool
    speak: bool
    spoken_text: str
    voice: str
    reason: str  # why it is or is not read aloud
    at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _fold(text: str) -> str:
    """One spelling for matching: styled letters become plain, case and invisible characters are dropped."""
    plain = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(ch for ch in plain if unicodedata.category(ch) != "Cf").split())


def _money(value: float) -> str:
    return f"${value:.2f}"


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit]
    if not text[limit].isspace() and " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip(" ,;:")


def decide(
    donation: Donation,
    rules: Rules,
    now: float,
    history: Sequence[Alert],
    settings: AlertSettings = AlertSettings(),
) -> Alert:
    """The alert for one donation. `history` holds earlier alerts, oldest first, for the speech cooldown."""
    value = estimate_usd(donation, settings)
    tier = rules.tier_for(value)
    user = clean_text(donation.user)
    shown_user = rules.hidden_name if rules.has_blocked_word(user) else user
    message = clean_text(donation.message)
    message_hidden = rules.has_blocked_word(message)
    if message_hidden:
        message = ""

    values = {
        "user": shown_user,
        "amount": amount_text(donation),
        "count": donation.count,
        "s": "" if donation.count == 1 else "s",
        "platform": donation.platform,
        "tier": tier.name,
    }
    headline = rules.headlines.get(donation.kind, rules.headlines["default"]).format(**values)

    reason = _silence_reason(donation, rules, tier, value, message_hidden, now, history)
    spoken = ""
    if reason is None:
        spoken = rules.spoken.format(headline=headline, message=message, **values) if message else headline
        spoken = _cut(clean_text(spoken), rules.max_spoken_chars)
    return Alert(
        donation=donation,
        tier=tier,
        value_usd=value,
        headline=headline,
        message=message,
        message_hidden=message_hidden,
        speak=reason is None,
        spoken_text=spoken,
        voice=rules.voice,
        reason=reason or "read aloud",
        at=now,
    )


def _silence_reason(
    donation: Donation,
    rules: Rules,
    tier: Tier,
    value: float | None,
    message_hidden: bool,
    now: float,
    history: Sequence[Alert],
) -> str | None:
    if not tier.speak:
        return f"the {tier.name} tier does not speak"
    if value is None and rules.speak_min_usd > 0:
        return f"no dollar estimate for {amount_text(donation)}, and speech starts at {_money(rules.speak_min_usd)}"
    if value is not None and value < rules.speak_min_usd:
        return f"worth {_money(value)}, below the speech minimum of {_money(rules.speak_min_usd)}"
    if message_hidden:
        return "the message has a blocked word"
    who = _speaker(donation)
    for earlier in reversed(history):
        since = now - earlier.at
        if earlier.speak and _speaker(earlier.donation) == who and 0 <= since < rules.cooldown_seconds:
            return f"{clean_text(donation.user)} was read aloud {since:.0f} s ago; the cooldown is {rules.cooldown_seconds:g} s"
    return None


def _speaker(donation: Donation) -> tuple[str, str]:
    return donation.platform, _fold(clean_text(donation.user))


def personal_path(data: Path | None = None) -> Path:
    return (data or paths.data_dir()) / "alerts" / "rules.toml"


def default() -> Rules:
    return parse(tomllib.loads(DEFAULT_RULES.read_text(encoding="utf-8")))


def load(data: Path | None = None) -> Rules:
    table = tomllib.loads(DEFAULT_RULES.read_text(encoding="utf-8"))
    personal = personal_path(data)
    if personal.exists():
        try:
            table = _merge(table, tomllib.loads(personal.read_text(encoding="utf-8-sig")))
        except UnicodeDecodeError as error:
            raise RulesError(f"{personal} is not saved as UTF-8 text: {error}") from error
        except tomllib.TOMLDecodeError as error:
            raise RulesError(f"{personal} is not valid TOML: {error}") from error
    return parse(table)


def parse(table: Mapping[str, Any]) -> Rules:
    _only(table, "", ("speech", "filter", "templates", "tiers"))
    speech = _table(table, "speech", ("min_usd", "max_chars", "voice", "cooldown_seconds"))
    word_filter = _table(table, "filter", ("blocked_words", "hidden_name"))
    templates = _table(table, "templates", ("spoken", "headline"))
    headlines = _table(templates, "headline", ("default", *KINDS), "templates.")

    blocked = word_filter.get("blocked_words")
    if not isinstance(blocked, list) or not all(isinstance(word, str) and _fold(word) for word in blocked):
        raise RulesError(f"filter.blocked_words is {blocked!r}; expected a list of words, none of them empty")
    max_chars = speech.get("max_chars")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise RulesError(f"speech.max_chars is {max_chars!r}; expected a whole number of at least 1")
    if "default" not in headlines:
        raise RulesError("templates.headline.default is missing; it covers every kind without its own line")
    for kind, template in headlines.items():
        _check_template(f"templates.headline.{kind}", template, HEADLINE_FIELDS)
    _check_template("templates.spoken", templates.get("spoken"), SPOKEN_FIELDS)

    return Rules(
        tiers=_tiers(table.get("tiers")),
        speak_min_usd=_number("speech.min_usd", speech.get("min_usd")),
        max_spoken_chars=max_chars,
        voice=_text("speech.voice", speech.get("voice"), allow_empty=True),
        cooldown_seconds=_number("speech.cooldown_seconds", speech.get("cooldown_seconds")),
        blocked_words=tuple(blocked),
        hidden_name=_text("filter.hidden_name", word_filter.get("hidden_name")),
        headlines=dict(headlines),
        spoken=templates["spoken"],
    )


def _tiers(raw: Any) -> tuple[Tier, ...]:
    if not isinstance(raw, list) or not raw:
        raise RulesError(f"tiers is {raw!r}; expected at least one [[tiers]] entry")
    tiers = []
    for index, entry in enumerate(raw, start=1):
        where = f"tiers entry {index}"
        if not isinstance(entry, Mapping):
            raise RulesError(f"{where} is {entry!r}; expected a [[tiers]] table")
        _only(entry, f"{where}: ", ("name", "min_usd", "effect", "seconds", "speak"))
        name = _text(f"{where}: name", entry.get("name"))
        where = f"tier {name!r}"
        effect = entry.get("effect")
        if effect not in EFFECTS:
            raise RulesError(f"{where}: effect is {effect!r}; expected one of {', '.join(EFFECTS)}")
        seconds = _number(f"{where}: seconds", entry.get("seconds"))
        if not 1 <= seconds <= MAX_SECONDS:
            raise RulesError(f"{where}: seconds is {seconds:g}; expected 1 to {MAX_SECONDS}")
        speak = entry.get("speak")
        if not isinstance(speak, bool):
            raise RulesError(f"{where}: speak is {speak!r}; expected true or false")
        tiers.append(Tier(name, _number(f"{where}: min_usd", entry.get("min_usd")), effect, seconds, speak))
    tiers.sort(key=lambda tier: tier.min_usd)
    for lower, upper in zip(tiers, tiers[1:]):
        if lower.min_usd == upper.min_usd:
            raise RulesError(f"tiers {lower.name!r} and {upper.name!r} both start at {lower.min_usd:g}; each tier needs its own min_usd")
    names = [tier.name for tier in tiers]
    if len(set(names)) != len(names):
        raise RulesError(f"tier names are {names}; each tier needs its own name")
    if tiers[0].min_usd != 0:
        raise RulesError(f"the lowest tier, {tiers[0].name!r}, starts at {tiers[0].min_usd:g}; it must start at 0 so every donation has a tier")
    return tuple(tiers)


def _only(table: Mapping[str, Any], where: str, known: Sequence[str]) -> None:
    unknown = sorted(set(table) - set(known))
    if unknown:
        raise RulesError(f"{where}unknown key {unknown[0]!r}; known keys: {', '.join(known)}")


def _table(parent: Mapping[str, Any], key: str, known: Sequence[str], prefix: str = "") -> Mapping[str, Any]:
    value = parent.get(key)
    if not isinstance(value, Mapping):
        raise RulesError(f"{prefix}{key} is {value!r}; expected a [{prefix}{key}] table")
    _only(value, f"{prefix}{key}: ", known)
    return value


def _number(where: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0 or value != value or value == float("inf"):
        raise RulesError(f"{where} is {value!r}; expected a number of at least 0")
    return float(value)


def _text(where: str, value: Any, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or not (allow_empty or value.strip()):
        raise RulesError(f"{where} is {value!r}; expected text")
    return value.strip()


def _check_template(where: str, template: Any, allowed: Sequence[str]) -> None:
    if not isinstance(template, str) or not template.strip():
        raise RulesError(f"{where} is {template!r}; expected text")
    try:
        parts = list(string.Formatter().parse(template))
    except ValueError as error:
        raise RulesError(f"{where} is {template!r}: {error}") from error
    for _, name, spec, conversion in parts:
        if name is not None and (name not in allowed or spec or conversion):
            raise RulesError(f"{where} uses {{{name}}}; the fields are {', '.join('{' + field + '}' for field in allowed)}")
