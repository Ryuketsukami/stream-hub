import math

import pytest

from alerts import model, settings
from alerts.model import DonationError


def test_a_donation_keeps_every_field_and_gets_an_id(donation):
    made = donation(id="", count=1)
    assert (made.platform, made.kind, made.amount, made.currency, made.user, made.message, made.count) == ("test", "tip", 5, "USD", "sam", "hi", 1)
    assert len(made.id) == 32, f"a missing id should be made up, got {made.id!r}"
    assert donation(id="evt-1").id == "evt-1", "a given id must be kept as it is"
    assert donation().id != donation().id, "two donations without an id must not share one"


def test_currency_is_put_in_capitals_and_units_fill_themselves_in(donation):
    assert donation(currency="eur").currency == "EUR"
    assert donation(kind="bits", amount=100, currency=None).currency == "BITS"
    assert donation(kind="kicks", amount=100, currency="").currency == "KICKS"
    assert donation(kind="sub", amount=0, currency=None).currency == "USD", "a sub without a price needs no currency"


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"platform": "tiktok"}, "platform is 'tiktok'"),
        ({"platform": []}, "platform is []; expected one of"),
        ({"platform": {"a": 1}}, "platform is {'a': 1}; expected one of"),
        ({"platform": 3}, "platform is 3; expected one of"),
        ({"kind": ["tip"]}, "kind is ['tip']; expected one of"),
        ({"kind": {}}, "kind is {}; expected one of"),
        ({"kind": "hug"}, "kind is 'hug'"),
        ({"platform": "twitch", "kind": "superchat"}, "kind 'superchat' does not exist on twitch"),
        ({"platform": "youtube", "kind": "bits", "amount": 100, "currency": None}, "kind 'bits' does not exist on youtube"),
        ({"platform": "kick", "kind": "member"}, "kind 'member' does not exist on kick"),
        ({"amount": "5"}, "amount is '5'; expected a number"),
        ({"amount": True}, "amount is True; expected a number"),
        ({"amount": None}, "amount is None; expected a number"),
        ({"amount": math.nan}, "amount is nan; expected a number"),
        ({"amount": math.inf}, "amount is inf; expected a number"),
        ({"amount": -1}, "amount is -1; expected 0 to"),
        ({"amount": 2_000_000_000}, "amount is 2000000000; expected 0 to"),
        ({"amount": 0}, "amount is 0; kind 'tip' needs an amount above 0"),
        ({"kind": "bits", "amount": 0, "currency": None}, "amount is 0; kind 'bits' needs an amount above 0"),
        ({"kind": "bits", "amount": 1.5, "currency": None}, "bits come in whole numbers"),
        ({"kind": "bits", "amount": 100, "currency": "USD"}, "for bits it is BITS or left out"),
        ({"currency": None}, "currency is missing"),
        ({"currency": "dollars"}, "currency is 'DOLLARS'; expected a three-letter code"),
        ({"currency": "U$D"}, "currency is 'U$D'; expected a three-letter code"),
        ({"currency": 5}, "currency is 5; expected text"),
        ({"count": 0}, "count is 0; expected a whole number from 1"),
        ({"count": 1.5}, "count is 1.5; expected a whole number"),
        ({"count": True}, "count is True; expected a whole number"),
        ({"count": 10_001}, "count is 10001"),
        ({"user": ""}, "user is empty"),
        ({"user": " \n\t "}, "user is empty"),
        ({"user": "‮"}, "user is empty"),
        ({"user": 7}, "user is 7; expected text"),
        ({"user": "x" * 65}, "user has 65 characters; the limit is 64"),
        ({"message": "x" * 501}, "message has 501 characters; the limit is 500"),
        ({"message": None}, "message is None; expected text"),
        ({"message": ["hi"]}, "message is ['hi']; expected text"),
        ({"id": 12}, "id is 12; expected text"),
        ({"id": "x" * 129}, "id has 129 characters; the limit is 128"),
        ({"tier": "huge"}, "unknown field 'tier'"),
    ],
)
def test_a_bad_field_is_refused_with_the_field_and_the_value(donation, fields, expected):
    with pytest.raises(DonationError) as refused:
        donation(**fields)
    assert expected in str(refused.value), f"for {fields!r} expected a reason containing {expected!r}, got {str(refused.value)!r}"


@pytest.mark.parametrize("missing", ["platform", "kind", "amount", "user"])
def test_a_missing_field_is_named(missing):
    fields = {"platform": "test", "kind": "tip", "amount": 5, "currency": "USD", "user": "sam"}
    del fields[missing]
    with pytest.raises(DonationError) as refused:
        model.from_dict(fields)
    assert str(refused.value) == f"{missing} is missing"


@pytest.mark.parametrize("body", [None, [], "text", 5])
def test_only_an_object_is_a_donation(body):
    with pytest.raises(DonationError, match="expected an object"):
        model.from_dict(body)


def test_half_an_emoji_is_replaced_so_the_text_can_be_stored(donation):
    made = donation(user="sam\ud83d", message="hi \ud83d there", id="evt\udc00")
    assert (made.user, made.message, made.id) == ("sam?", "hi ? there", "evt?")
    made.message.encode("utf-8")
    assert donation(message="hi \U0001f600").message == "hi \U0001f600", "a whole emoji must be kept"


def test_limits_are_inclusive(donation):
    assert donation(user="x" * 64, message="y" * 500, id="z" * 128, count=10_000).count == 10_000


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"amount": 5}, 5.0),
        ({"amount": 4.99}, 4.99),
        ({"kind": "bits", "amount": 500, "currency": None}, 5.0),
        ({"kind": "bits", "amount": 499, "currency": None}, 4.99),
        ({"kind": "kicks", "amount": 250, "currency": None}, 2.5),
        ({"kind": "gift", "amount": 4.99, "count": 10}, 49.9),
        ({"kind": "sub", "amount": 0}, 0.0),
        ({"amount": 10, "currency": "EUR"}, 11.0),
        ({"amount": 1000, "currency": "JPY"}, None),
        ({"kind": "superchat", "amount": 20, "currency": "BRL"}, None),
    ],
)
def test_the_dollar_estimate(donation, fields, expected):
    rates = settings.AlertSettings(usd_rates={"EUR": 1.1})
    got = model.estimate_usd(donation(**fields), rates)
    if expected is None:
        assert got is None, f"{fields!r} has no known rate, so no estimate; got {got!r}"
    else:
        assert got == pytest.approx(expected), f"{fields!r} should be worth about ${expected}, got {got!r}"


def test_bits_and_kicks_per_dollar_come_from_the_settings(donation):
    generous = settings.AlertSettings(bits_per_dollar=50, kicks_per_dollar=200)
    assert model.estimate_usd(donation(kind="bits", amount=100, currency=None), generous) == pytest.approx(2.0)
    assert model.estimate_usd(donation(kind="kicks", amount=100, currency=None), generous) == pytest.approx(0.5)
    stated = settings.AlertSettings()
    assert (stated.bits_per_dollar, stated.kicks_per_dollar) == (100, 100), "the stated defaults are 100 bits and 100 kicks per dollar"


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"amount": 5}, "$5"),
        ({"amount": 4.5}, "$4.50"),
        ({"amount": 0.1 + 0.2}, "$0.30"),
        ({"amount": 12.5, "currency": "EUR"}, "12.50 EUR"),
        ({"amount": 1000, "currency": "JPY"}, "1000 JPY"),
        ({"kind": "bits", "amount": 500, "currency": None}, "500 bits"),
        ({"kind": "bits", "amount": 1, "currency": None}, "1 bit"),
        ({"kind": "kicks", "amount": 1, "currency": None}, "1 kick"),
        ({"kind": "gift", "amount": 5, "count": 3}, "$15"),
    ],
)
def test_the_amount_as_text(donation, fields, expected):
    assert model.amount_text(donation(**fields)) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  two   spaces  ", "two spaces"),
        ("line\nbreak\ttab", "line break tab"),
        ("bell\x07null\x00", "bell null"),
        ("‮evil‬", "evil"),
        ("<script>alert(1)</script>", "<script>alert(1)</script>"),
        ("café \U0001f600", "café \U0001f600"),
    ],
)
def test_clean_text_drops_what_cannot_be_shown_and_keeps_the_rest(raw, expected):
    assert model.clean_text(raw) == expected


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ({"host": "0.0.0.0"}, "alerts.host is '0.0.0.0'"),
        ({"port": 0}, "alerts.port is 0"),
        ({"port": "8781"}, "alerts.port is '8781'"),
        ({"bits_per_dollar": 0}, "alerts.bits_per_dollar is 0"),
        ({"kicks_per_dollar": -5}, "alerts.kicks_per_dollar is -5"),
        ({"usd_rates": {"eur": 1.1}}, "alerts.usd_rates has the key 'eur'"),
        ({"usd_rates": {"EUR": 0}}, "alerts.usd_rates.EUR is 0"),
        ({"tts_engine": "siri"}, "alerts.tts_engine is 'siri'"),
        ({"bits_per_dolar": 100}, "unknown key alerts.bits_per_dolar"),
    ],
)
def test_bad_settings_are_named(table, expected):
    with pytest.raises(settings.SettingsError) as refused:
        settings.from_table(table)
    assert expected in str(refused.value), f"for {table!r} expected {expected!r} in {str(refused.value)!r}"


def test_settings_come_from_config_toml_over_the_defaults(data_folder):
    assert settings.load() == settings.AlertSettings(), "with no config.toml the stated defaults apply"
    data_folder.mkdir()
    (data_folder / "config.toml").write_text('[alerts]\nport = 9000\nbits_per_dollar = 80\ntts_engine = "none"\n[alerts.usd_rates]\nEUR = 1.08\n')
    loaded = settings.load()
    assert (loaded.port, loaded.bits_per_dollar, loaded.kicks_per_dollar, loaded.tts_engine) == (9000, 80, 100, "none")
    assert loaded.usd_rates == {"EUR": 1.08}


def test_a_sub_without_an_amount_is_accepted_and_a_tip_without_one_is_not():
    sub = model.from_dict({"platform": "kick", "kind": "sub", "user": "rex"})
    assert sub.amount == 0, f"a sub reported without a price counts as 0, got {sub.amount!r}"
    with pytest.raises(model.DonationError, match="amount is missing"):
        model.from_dict({"platform": "test", "kind": "tip", "user": "rex"})
