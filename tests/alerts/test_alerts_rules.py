import pytest

from alerts import rules, settings
from alerts.rules import RulesError, decide


@pytest.fixture
def default_rules():
    return rules.load()


def custom(**changes):
    """The default rules with some fields replaced."""
    from dataclasses import replace

    return replace(rules.default(), **changes)


# ---- loading ----


def test_the_default_rules_load_and_are_ordered(default_rules):
    assert [(t.name, t.min_usd, t.effect) for t in default_rules.tiers] == [
        ("small", 0, "banner"),
        ("medium", 5, "confetti"),
        ("big", 20, "shake"),
        ("huge", 50, "spotlight"),
    ]
    assert (default_rules.speak_min_usd, default_rules.max_spoken_chars, default_rules.cooldown_seconds) == (2.0, 200, 30.0)
    assert default_rules.blocked_words == ()


def test_personal_rules_lie_over_the_defaults(write_rules):
    write_rules('[speech]\nmin_usd = 10\n[filter]\nblocked_words = ["spoiler"]\n[templates.headline]\ntip = "{user}: {amount}!"\n')
    loaded = rules.load()
    assert loaded.speak_min_usd == 10
    assert loaded.max_spoken_chars == 200, "a key the personal file does not name keeps its default"
    assert loaded.blocked_words == ("spoiler",)
    assert loaded.headlines["tip"] == "{user}: {amount}!"
    assert loaded.headlines["sub"] == "{user} subscribed", "other headlines keep their default"
    assert len(loaded.tiers) == 4, "tiers stay as shipped when the personal file has none"


def test_personal_tiers_replace_the_whole_list_and_are_sorted(write_rules):
    write_rules(
        '[[tiers]]\nname = "top"\nmin_usd = 100\neffect = "spotlight"\nseconds = 9\nspeak = true\n'
        '[[tiers]]\nname = "base"\nmin_usd = 0\neffect = "banner"\nseconds = 4\nspeak = false\n'
    )
    assert [(t.name, t.min_usd) for t in rules.load().tiers] == [("base", 0), ("top", 100)]


TIER = 'name = "only"\nmin_usd = 0\neffect = "banner"\nseconds = 5\nspeak = true\n'


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[speech\nmin_usd = 1", "is not valid TOML"),
        ("[speech]\nvoice = \"caf\u00e9\"\n".encode("utf-16"), "is not saved as UTF-8 text"),
        ("[speech]\nmin_usd = -1\n", "speech.min_usd is -1"),
        ('[speech]\nmin_usd = "2"\n', "speech.min_usd is '2'"),
        ("[speech]\nmin_usd = true\n", "speech.min_usd is True"),
        ("[speech]\nmax_chars = 0\n", "speech.max_chars is 0"),
        ("[speech]\nmax_chars = 12.5\n", "speech.max_chars is 12.5"),
        ("[speech]\ncooldown_seconds = -3\n", "speech.cooldown_seconds is -3"),
        ("[speech]\nvoice = 3\n", "speech.voice is 3"),
        ("[speech]\nmin_ussd = 3\n", "speech: unknown key 'min_ussd'"),
        ("speech = 3\n", "speech is 3; expected a [speech] table"),
        ("[speach]\nmin_usd = 3\n", "unknown key 'speach'"),
        ('[filter]\nblocked_words = "spoiler"\n', "filter.blocked_words is 'spoiler'"),
        ('[filter]\nblocked_words = ["ok", ""]\n', "filter.blocked_words is ['ok', '']"),
        ('[filter]\nhidden_name = " "\n', "filter.hidden_name is ' '"),
        ('[templates]\nspoken = "{headline} {mesage}"\n', "templates.spoken uses {mesage}"),
        ('[templates]\nspoken = "{user.__class__}"\n', "templates.spoken uses {user.__class__}"),
        ('[templates]\nspoken = "{amount:>10}"\n', "templates.spoken uses {amount}"),
        ('[templates]\nspoken = "{headline"\n', "templates.spoken is '{headline'"),
        ('[templates.headline]\ntip = "{message}"\n', "templates.headline.tip uses {message}"),
        ('[templates.headline]\ntip = ""\n', "templates.headline.tip is ''"),
        ('[templates.headline]\nhug = "{user}"\n', "templates.headline: unknown key 'hug'"),
        ("tiers = []\n", "tiers is []"),
        ("[[tiers]]\n" + TIER.replace('"banner"', '"fireworks"'), "tier 'only': effect is 'fireworks'"),
        ("[[tiers]]\n" + TIER.replace("seconds = 5", "seconds = 0"), "tier 'only': seconds is 0"),
        ("[[tiers]]\n" + TIER.replace("seconds = 5", "seconds = 600"), "tier 'only': seconds is 600"),
        ("[[tiers]]\n" + TIER.replace("speak = true", 'speak = "yes"'), "tier 'only': speak is 'yes'"),
        ("[[tiers]]\n" + TIER.replace("min_usd = 0", "min_usd = -1"), "tier 'only': min_usd is -1"),
        ("[[tiers]]\n" + TIER.replace("min_usd = 0", "min_usd = 1"), "the lowest tier, 'only', starts at 1"),
        ("[[tiers]]\n" + TIER + "colour = 1\n", "tiers entry 1: unknown key 'colour'"),
        ("[[tiers]]\n" + TIER.replace('name = "only"\n', ""), "tiers entry 1: name is None"),
        ("[[tiers]]\n" + TIER + "[[tiers]]\n" + TIER.replace("only", "twin"), "tiers 'only' and 'twin' both start at 0"),
        ("[[tiers]]\n" + TIER + "[[tiers]]\n" + TIER.replace("min_usd = 0", "min_usd = 5"), "tier names are ['only', 'only']"),
    ],
)
def test_a_mistake_in_the_rules_file_is_named(write_rules, text, expected):
    if isinstance(text, bytes):
        write_rules("")
        rules.personal_path().write_bytes(text)
    else:
        write_rules(text)
    with pytest.raises(RulesError) as refused:
        rules.load()
    assert expected in str(refused.value), f"for {text!r} expected {expected!r} in {str(refused.value)!r}"


# ---- tiers ----


@pytest.mark.parametrize(
    ("amount", "tier"),
    [(0.01, "small"), (4.99, "small"), (5, "medium"), (5.01, "medium"), (19.99, "medium"), (20, "big"), (49.99, "big"), (50, "huge"), (100000, "huge")],
)
def test_the_tier_changes_exactly_at_its_minimum(donation, default_rules, amount, tier):
    got = decide(donation(amount=amount), default_rules, 0, []).tier.name
    assert got == tier, f"${amount} should be {tier}, got {got}"


def test_bits_and_kicks_reach_tiers_through_their_dollar_value(donation, default_rules):
    assert decide(donation(kind="bits", amount=499, currency=None), default_rules, 0, []).tier.name == "small"
    assert decide(donation(kind="bits", amount=500, currency=None), default_rules, 0, []).tier.name == "medium"
    assert decide(donation(kind="kicks", amount=5000, currency=None), default_rules, 0, []).tier.name == "huge"
    cheap_bits = settings.AlertSettings(bits_per_dollar=1000)
    assert decide(donation(kind="bits", amount=500, currency=None), default_rules, 0, [], cheap_bits).tier.name == "small"


def test_money_without_a_rate_gets_the_lowest_tier_and_a_known_rate_is_used(donation, default_rules):
    unknown = decide(donation(amount=100000, currency="JPY"), default_rules, 0, [])
    assert (unknown.tier.name, unknown.value_usd) == ("small", None)
    assert not unknown.speak and "no dollar estimate for 100000 JPY" in unknown.reason, unknown.reason
    known = decide(donation(amount=20, currency="EUR"), default_rules, 0, [], settings.AlertSettings(usd_rates={"EUR": 1.1}))
    assert (known.tier.name, known.value_usd) == ("big", pytest.approx(22.0))


def test_money_without_a_rate_is_spoken_when_speech_has_no_minimum(donation):
    alert = decide(donation(amount=300, currency="JPY"), custom(speak_min_usd=0), 0, [])
    assert alert.speak, f"with no minimum nothing stops speech, got: {alert.reason}"


def test_a_gift_counts_every_sub(donation, default_rules):
    alert = decide(donation(kind="gift", amount=4.99, count=5, message=""), default_rules, 0, [])
    assert (alert.tier.name, alert.headline) == ("big", "sam gifted 5 subs")
    one = decide(donation(kind="gift", amount=4.99, count=1), default_rules, 0, [])
    assert one.headline == "sam gifted 1 sub"


# ---- speech ----


@pytest.mark.parametrize(("amount", "speaks"), [(1.99, False), (2, True), (2.01, True)])
def test_speech_starts_exactly_at_the_minimum(donation, default_rules, amount, speaks):
    alert = decide(donation(amount=amount), default_rules, 0, [])
    assert alert.speak is speaks, f"${amount}: expected speak={speaks}, got {alert.speak} ({alert.reason})"
    if not speaks:
        assert alert.reason == "worth $1.99, below the speech minimum of $2.00"
        assert alert.spoken_text == "", "an alert that is not spoken carries no spoken text"


def test_a_tier_that_does_not_speak_wins_over_the_amount(donation):
    quiet = custom(tiers=tuple(rules.Tier(t.name, t.min_usd, t.effect, t.seconds, False) for t in rules.default().tiers))
    alert = decide(donation(amount=500), quiet, 0, [])
    assert not alert.speak and alert.reason == "the huge tier does not speak"


def test_what_is_spoken(donation, default_rules):
    with_message = decide(donation(amount=5, message="  great\nstream  "), default_rules, 0, [])
    assert with_message.message == "great stream"
    assert with_message.spoken_text == "sam tipped $5. great stream"
    assert decide(donation(amount=5, message=""), default_rules, 0, []).spoken_text == "sam tipped $5"
    assert decide(donation(amount=5, message="   "), default_rules, 0, []).spoken_text == "sam tipped $5", "a blank message is no message"


def test_spoken_text_is_cut_at_a_word_and_never_longer_than_the_limit(donation):
    short = custom(max_spoken_chars=30)
    alert = decide(donation(message="one two three four five six seven eight"), short, 0, [])
    assert alert.spoken_text == "sam tipped $5. one two three", alert.spoken_text
    assert alert.message == "one two three four five six seven eight", "the limit is for speech; the shown message stays whole"
    wall = decide(donation(message="x" * 400), short, 0, [])
    assert len(wall.spoken_text) <= 30, f"spoken text has {len(wall.spoken_text)} characters, limit 30"
    exact = decide(donation(message="x" * 15), short, 0, [])
    assert exact.spoken_text == "sam tipped $5. " + "x" * 15, "text of exactly the limit is not cut"


def test_the_voice_comes_from_the_rules(donation):
    assert decide(donation(), custom(voice="Microsoft Zira Desktop"), 0, []).voice == "Microsoft Zira Desktop"


# ---- headlines ----


@pytest.mark.parametrize(
    ("fields", "headline"),
    [
        ({"kind": "tip"}, "sam tipped $5"),
        ({"kind": "bits", "amount": 250, "currency": None}, "sam cheered 250 bits"),
        ({"kind": "sub", "amount": 0}, "sam subscribed"),
        ({"kind": "member"}, "sam became a member"),
        ({"kind": "superchat", "amount": 10, "currency": "EUR"}, "sam sent a Super Chat of 10 EUR"),
        ({"kind": "supersticker"}, "sam sent a Super Sticker of $5"),
        ({"kind": "kicks", "amount": 300, "currency": None}, "sam sent 300 kicks"),
    ],
)
def test_each_kind_has_its_headline(donation, default_rules, fields, headline):
    assert decide(donation(**fields), default_rules, 0, []).headline == headline


def test_text_from_a_donation_is_never_treated_as_a_template(donation, default_rules):
    alert = decide(donation(user="{amount}{0}", message="{user} {headline!r} %s"), default_rules, 0, [])
    assert alert.headline == "{amount}{0} tipped $5"
    assert alert.message == "{user} {headline!r} %s"
    assert alert.spoken_text == "{amount}{0} tipped $5. {user} {headline!r} %s"


def test_markup_in_a_donation_is_kept_as_plain_text(donation, default_rules):
    alert = decide(donation(user="<b>sam</b>", message="<script>alert(1)</script>"), default_rules, 0, [])
    assert alert.headline == "<b>sam</b> tipped $5"
    assert alert.message == "<script>alert(1)</script>", "the page shows it as text; the rules do not rewrite it"


# ---- blocked words ----


@pytest.mark.parametrize(
    "message",
    ["spoiler", "big SPOILER ahead", "Spoiler!", "(spoiler)", "a\nspoiler", "ｓｐｏｉｌｅｒ alert", "the ending is: the BUTLER  did it."],
)
def test_a_blocked_word_hides_the_message_and_stops_speech(donation, message):
    blocking = custom(blocked_words=("spoiler", "the butler did it"))
    alert = decide(donation(amount=50, message=message), blocking, 0, [])
    assert alert.message == "" and alert.message_hidden, f"{message!r} should be hidden, shown as {alert.message!r}"
    assert not alert.speak and alert.reason == "the message has a blocked word", alert.reason
    assert alert.spoken_text == ""
    assert (alert.tier.name, alert.headline) == ("huge", "sam tipped $50"), "the alert itself still shows"


@pytest.mark.parametrize("message", ["spo\u200biler", "spoi\u00adler", "s\u2060poiler!", "\ufeffspoiler"])
def test_invisible_characters_do_not_hide_a_blocked_word(donation, message):
    alert = decide(donation(message=message), custom(blocked_words=("spoiler",)), 0, [])
    assert alert.message_hidden and not alert.speak, f"{message!r} shows and sounds like the blocked word but was let through"


@pytest.mark.parametrize("message", ["spoilers", "nospoiler", "spoil er", "s.p.o.i.l.e.r", "the butler did"])
def test_only_whole_blocked_words_count(donation, message):
    blocking = custom(blocked_words=("spoiler", "the butler did it"))
    alert = decide(donation(message=message), blocking, 0, [])
    assert alert.message == message and not alert.message_hidden and alert.speak, f"{message!r} was treated as blocked ({alert.reason})"


def test_a_blocked_word_with_symbols_matches_as_written(donation):
    alert = decide(donation(message="what the f*ck"), custom(blocked_words=("f*ck", "c++")), 0, [])
    assert alert.message_hidden, "a word with * in it must match literally, not as a pattern"
    assert not decide(donation(message="what the fck"), custom(blocked_words=("f*ck",)), 0, []).message_hidden


def test_a_blocked_word_in_the_name_hides_the_name(donation):
    alert = decide(donation(user="xX_spoiler_Xx spoiler", message="hello"), custom(blocked_words=("spoiler",)), 0, [])
    assert alert.headline == "Someone tipped $5", alert.headline
    assert alert.spoken_text == "Someone tipped $5. hello"
    assert "spoiler" not in alert.headline + alert.spoken_text + alert.message


def test_a_hidden_message_does_not_start_the_cooldown(donation):
    blocking = custom(blocked_words=("spoiler",))
    first = decide(donation(message="spoiler"), blocking, 100, [])
    second = decide(donation(message="hello"), blocking, 101, [first])
    assert second.speak, f"nothing was spoken for sam yet, so the cooldown must not apply: {second.reason}"


# ---- cooldown ----


def test_the_cooldown_silences_the_same_person_until_it_ends(donation, default_rules):
    first = decide(donation(), default_rules, 1000.0, [])
    assert first.speak
    soon = decide(donation(), default_rules, 1012.0, [first])
    assert not soon.speak and soon.reason == "sam was read aloud 12 s ago; the cooldown is 30 s", soon.reason
    assert soon.tier.name == "medium" and soon.message == "hi", "a silenced alert still shows in full"
    edge = decide(donation(), default_rules, 1029.999, [first])
    assert not edge.speak, "29.999 s is still inside a 30 s cooldown"
    over = decide(donation(), default_rules, 1030.0, [first])
    assert over.speak, f"at exactly 30 s the cooldown is over: {over.reason}"


def test_the_cooldown_is_per_person_and_per_platform(donation, default_rules):
    first = decide(donation(user="Sam"), default_rules, 0, [])
    assert not decide(donation(user="  sAM "), default_rules, 5, [first]).speak, "letter case and spaces do not make a new person"
    assert decide(donation(user="samantha"), default_rules, 5, [first]).speak, "another name is another person"
    other_platform = decide(donation(platform="twitch", user="Sam"), default_rules, 5, [first])
    assert other_platform.speak, "sam on twitch is not sam on the test platform"


def test_the_cooldown_counts_from_the_last_time_the_person_was_spoken(donation, default_rules):
    first = decide(donation(), default_rules, 0, [])
    silenced = decide(donation(), default_rules, 20, [first])
    third = decide(donation(), default_rules, 35, [first, silenced])
    assert not silenced.speak
    assert third.speak, f"35 s after the last spoken alert, a silenced one in between must not extend the cooldown: {third.reason}"
    fourth = decide(donation(), default_rules, 40, [first, silenced, third])
    assert not fourth.speak and "5 s ago" in fourth.reason, fourth.reason


def test_no_cooldown_when_it_is_zero(donation):
    free = custom(cooldown_seconds=0)
    first = decide(donation(), free, 0, [])
    assert decide(donation(), free, 0, [first]).speak


def test_decide_changes_nothing_it_was_given(donation, default_rules):
    history = [decide(donation(), default_rules, 0, [])]
    before = list(history)
    given = donation()
    twice = [decide(given, default_rules, 10, history) for _ in range(2)]
    assert history == before and twice[0] == twice[1], "the same inputs must give the same alert and leave history alone"


def test_personal_rules_saved_with_a_byte_order_mark_still_load(data_folder):
    (data_folder / "alerts").mkdir(parents=True, exist_ok=True)
    (data_folder / "alerts" / "rules.toml").write_bytes(b'\xef\xbb\xbf[speech]\nmin_usd = 7\n')
    assert rules.load().speak_min_usd == 7
