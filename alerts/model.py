"""One donation, in a shape that fits Twitch, YouTube and Kick."""
from __future__ import annotations

import math
import unicodedata
import uuid
from dataclasses import asdict, dataclass, fields
from typing import Any, Mapping

from .settings import AlertSettings

KINDS = ("tip", "bits", "sub", "gift", "member", "superchat", "supersticker", "kicks")
PLATFORM_KINDS: dict[str, tuple[str, ...]] = {
    "twitch": ("tip", "bits", "sub", "gift"),
    "youtube": ("tip", "superchat", "supersticker", "member", "gift"),
    "kick": ("tip", "kicks", "sub", "gift"),
    "test": KINDS,
}
# Kinds counted in the platform's own unit. Their currency is fixed and is not money.
UNIT_KINDS = {"bits": "BITS", "kicks": "KICKS"}
# Kinds a platform may report without a price.
PRICE_OPTIONAL = ("sub", "gift", "member")

MAX_ID = 128
MAX_USER = 64
MAX_MESSAGE = 500
MAX_AMOUNT = 1_000_000_000
MAX_COUNT = 10_000

# Characters that reorder or hide the text around them.
_DIRECTION_MARKS = frozenset("‎‏‪‫‬‭‮⁦⁧⁨⁩")


class DonationError(ValueError):
    """A donation that cannot be accepted. The message says which field and why."""


def clean_text(text: str) -> str:
    """Text safe to lay out and to speak: no control or direction characters, single spaces."""
    kept = (" " if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch for ch in text if ch not in _DIRECTION_MARKS)
    return " ".join("".join(kept).split())


@dataclass(frozen=True)
class Donation:
    """`amount` is the value of one unit and `count` is how many units, so the total is amount x count.

    For bits and kicks the amount is the number of bits or kicks. For a gift, `count` is how many
    subs or memberships were given and `amount` is the price of one (0 when the platform does not say).
    """

    id: str
    platform: str
    kind: str
    amount: float
    currency: str
    user: str
    message: str = ""
    count: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.platform, str) or self.platform not in PLATFORM_KINDS:
            raise DonationError(f"platform is {self.platform!r}; expected one of {', '.join(PLATFORM_KINDS)}")
        if not isinstance(self.kind, str) or self.kind not in KINDS:
            raise DonationError(f"kind is {self.kind!r}; expected one of {', '.join(KINDS)}")
        if self.kind not in PLATFORM_KINDS[self.platform]:
            raise DonationError(f"kind {self.kind!r} does not exist on {self.platform}; it has {', '.join(PLATFORM_KINDS[self.platform])}")
        if isinstance(self.amount, bool) or not isinstance(self.amount, (int, float)) or not math.isfinite(self.amount):
            raise DonationError(f"amount is {self.amount!r}; expected a number")
        if self.amount < 0 or self.amount > MAX_AMOUNT:
            raise DonationError(f"amount is {self.amount!r}; expected 0 to {MAX_AMOUNT}")
        if self.amount == 0 and self.kind not in PRICE_OPTIONAL:
            raise DonationError(f"amount is 0; kind {self.kind!r} needs an amount above 0")
        if isinstance(self.count, bool) or not isinstance(self.count, int) or not 1 <= self.count <= MAX_COUNT:
            raise DonationError(f"count is {self.count!r}; expected a whole number from 1 to {MAX_COUNT}")
        if not isinstance(self.currency, str):
            raise DonationError(f"currency is {self.currency!r}; expected text such as USD")
        if self.kind in UNIT_KINDS:
            if self.currency != UNIT_KINDS[self.kind]:
                raise DonationError(f"currency is {self.currency!r}; for {self.kind} it is {UNIT_KINDS[self.kind]} or left out")
            if self.amount != int(self.amount):
                raise DonationError(f"amount is {self.amount!r}; {self.kind} come in whole numbers")
        elif not (len(self.currency) == 3 and self.currency.isascii() and self.currency.isalpha() and self.currency.isupper()):
            raise DonationError(f"currency is {self.currency!r}; expected a three-letter code such as USD")
        for name, limit in (("id", MAX_ID), ("user", MAX_USER), ("message", MAX_MESSAGE)):
            value = getattr(self, name)
            if not isinstance(value, str):
                raise DonationError(f"{name} is {value!r}; expected text")
            if len(value) > limit:
                raise DonationError(f"{name} has {len(value)} characters; the limit is {limit}")
        if not clean_text(self.id):
            raise DonationError("id is empty")
        if not clean_text(self.user):
            raise DonationError("user is empty; every donation needs a name to show")

    @property
    def total(self) -> float:
        return self.amount * self.count

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _whole_characters(value: Any) -> Any:
    """Half of a split emoji cannot be written to a file or sent to a page. Put `?` in its place."""
    return value.encode("utf-8", "replace").decode("utf-8") if isinstance(value, str) else value


def from_dict(data: Any) -> Donation:
    """Build a donation from parsed JSON. A missing id is made up; a currency is put in capitals."""
    if not isinstance(data, Mapping):
        raise DonationError(f"expected an object with the donation's fields, got {type(data).__name__}")
    known = [f.name for f in fields(Donation)]
    unknown = sorted(set(data) - set(known))
    if unknown:
        raise DonationError(f"unknown field {unknown[0]!r}; the fields are {', '.join(known)}")
    values = {name: _whole_characters(value) for name, value in data.items()}
    if "amount" not in values and values.get("kind") in PRICE_OPTIONAL:
        # Platforms report a sub, a gift or a membership without a price.
        values["amount"] = 0
    for name in ("platform", "kind", "amount", "user"):
        if name not in values:
            raise DonationError(f"{name} is missing")
    if values.get("id") in (None, ""):
        values["id"] = uuid.uuid4().hex
    kind = values["kind"]
    currency = values.get("currency")
    if isinstance(kind, str) and kind in UNIT_KINDS and currency in (None, ""):
        values["currency"] = UNIT_KINDS[kind]
    elif currency in (None, ""):
        if values["amount"] != 0:
            raise DonationError("currency is missing; money needs a three-letter code such as USD")
        values["currency"] = "USD"
    elif isinstance(currency, str):
        values["currency"] = currency.strip().upper()
    return Donation(**values)


def amount_text(donation: Donation) -> str:
    """The total as shown and spoken: `$5`, `$4.50`, `12.50 EUR`, `500 bits`, `1 kick`."""
    total = donation.total
    if donation.kind in UNIT_KINDS:
        unit = donation.kind if total != 1 else donation.kind[:-1]
        return f"{int(total)} {unit}"
    number = f"{int(total)}" if total == int(total) else f"{total:.2f}"
    return f"${number}" if donation.currency == "USD" else f"{number} {donation.currency}"


def estimate_usd(donation: Donation, settings: AlertSettings) -> float | None:
    """Roughly what the donation is worth in US dollars, to pick a tier. None when the rate is not known."""
    if donation.kind == "bits":
        return donation.total / settings.bits_per_dollar
    if donation.kind == "kicks":
        return donation.total / settings.kicks_per_dollar
    if donation.currency == "USD":
        return donation.total
    rate = settings.usd_rates.get(donation.currency)
    return None if rate is None else donation.total * rate
