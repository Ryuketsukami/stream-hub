import pytest

from hub import config
from live import targets

pytestmark = pytest.mark.timeout(10)

TWITCH_KEY = "live_111_twitchSECRETabc"
KICK_KEY = "sk_us-west-2_kickSECRETdef"
YOUTUBE_KEY = "yt12-yout-ubeS-ECRE-Tghi"
KICK_URL = "rtmps://fa723fc1b171.global-contribute.live-video.net"


def write_secrets(data_folder, **values):
    (data_folder / "secrets.env").write_text("".join(f"{name}={value}\n" for name, value in values.items()))
    return config.Secrets()


def resolve(data_folder, **secret_values):
    return targets.resolve(config.load_settings(), write_secrets(data_folder, **secret_values))


def test_every_enabled_platform_with_its_key_becomes_a_target_with_the_full_address(data_folder):
    found = resolve(
        data_folder,
        TWITCH_STREAM_KEY=TWITCH_KEY,
        KICK_STREAM_URL=KICK_URL,
        KICK_STREAM_KEY=KICK_KEY,
        YOUTUBE_STREAM_KEY=YOUTUBE_KEY,
    )
    assert found.skipped == {}, f"nothing should be skipped when every secret is set, got {found.skipped}"
    addresses = {target.name: target.address for target in found.targets}
    assert addresses == {
        "twitch": f"rtmps://ingest.global-contribute.live-video.net/app/{TWITCH_KEY}",
        "kick": f"{KICK_URL}/{KICK_KEY}",
        "youtube": f"rtmps://a.rtmps.youtube.com/live2/{YOUTUBE_KEY}",
    }
    assert [target.name for target in found.targets] == ["twitch", "kick", "youtube"], "targets keep the order of [stream] platforms"


def test_a_platform_without_its_key_is_skipped_and_named_not_raised(data_folder):
    found = resolve(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY, YOUTUBE_STREAM_KEY="")
    assert [target.name for target in found.targets] == ["twitch"], f"only twitch has a key, got {found.targets}"
    assert found.skipped["youtube"] == "not set: YOUTUBE_STREAM_KEY", f"wrong reason for youtube: {found.skipped['youtube']!r}"
    assert found.skipped["kick"] == "not set: KICK_STREAM_URL, KICK_STREAM_KEY", f"wrong reason for kick: {found.skipped['kick']!r}"


def test_kick_takes_its_address_from_a_secret_and_needs_both(data_folder):
    with_both = resolve(data_folder, KICK_STREAM_URL=KICK_URL + "/app/", KICK_STREAM_KEY=KICK_KEY)
    kick = [target for target in with_both.targets if target.name == "kick"]
    assert len(kick) == 1, f"kick has its address and key, expected one target, got {with_both.targets}"
    assert kick[0].address == f"{KICK_URL}/app/{KICK_KEY}", "a trailing slash on the address must not double up"

    key_only = resolve(data_folder, KICK_STREAM_KEY=KICK_KEY)
    assert "kick" not in [target.name for target in key_only.targets], "kick without its address cannot be a target"
    assert key_only.skipped["kick"] == "not set: KICK_STREAM_URL", f"wrong reason: {key_only.skipped['kick']!r}"


def test_a_platform_that_is_not_enabled_is_left_out_even_with_a_key(data_folder):
    (data_folder / "config.toml").write_text('[stream]\nplatforms = ["youtube"]\n')
    found = resolve(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY, YOUTUBE_STREAM_KEY=YOUTUBE_KEY)
    assert [target.name for target in found.targets] == ["youtube"], f"only youtube is enabled, got {found.targets}"
    assert found.skipped == {}, f"twitch is not enabled, so it is not 'skipped' either: {found.skipped}"


def test_an_enabled_platform_with_no_settings_section_is_skipped_with_the_reason(data_folder):
    (data_folder / "config.toml").write_text('[stream]\nplatforms = ["twitch", "trovo"]\n')
    found = resolve(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY)
    assert [target.name for target in found.targets] == ["twitch"]
    assert found.skipped == {"trovo": "no [platforms.trovo] section in the settings"}


@pytest.mark.parametrize("address", ["fa723fc1b171.example.net/app", "rtmp://", "rtmps:///app", "http://fa723fc1b171.example.net/app", "rtmp://[broken/app", ""])
def test_an_address_that_is_not_rtmp_to_a_host_is_skipped_without_showing_it(data_folder, address):
    found = resolve(data_folder, KICK_STREAM_URL=address or '""', KICK_STREAM_KEY=KICK_KEY, TWITCH_STREAM_KEY=TWITCH_KEY)
    assert [target.name for target in found.targets] == ["twitch"], (
        f"kick with the address {address!r} became a target; ffmpeg would write a local file named after the key"
    )
    reason = found.skipped["kick"]
    if address:
        assert reason == "the address in KICK_STREAM_URL must start with rtmp:// or rtmps:// and name a host", f"wrong reason: {reason!r}"
    else:
        assert reason == "not set: KICK_STREAM_URL", f"wrong reason: {reason!r}"


def test_a_platform_listed_twice_is_one_target(data_folder):
    (data_folder / "config.toml").write_text('[stream]\nplatforms = ["twitch", "youtube", "twitch"]\n')
    found = resolve(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY, YOUTUBE_STREAM_KEY=YOUTUBE_KEY)
    assert [target.name for target in found.targets] == ["twitch", "youtube"], (
        f"got {[target.name for target in found.targets]}; two forwarders would send the same key at once"
    )


@pytest.mark.parametrize("option", ["key_secret", "ingest_secret"])
def test_a_key_pasted_into_the_settings_where_a_name_belongs_is_not_printed_back(data_folder, option):
    (data_folder / "config.toml").write_text(f'[platforms.twitch]\n{option} = "{TWITCH_KEY}"\n')
    found = resolve(data_folder)
    reason = found.skipped["twitch"]
    assert TWITCH_KEY not in reason, f"the pasted key was shown: {reason!r}"
    assert reason == "key_secret and ingest_secret in [platforms.twitch] take the name of a secret in capitals, not its value", reason


def test_the_environment_wins_over_the_secrets_file(data_folder, monkeypatch):
    monkeypatch.setenv("TWITCH_STREAM_KEY", "from-the-environment")
    found = resolve(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY)
    assert found.targets[0].address.endswith("/app/from-the-environment"), "hub.config.Secrets lets the environment win"


def test_printing_a_target_or_the_result_never_shows_the_key(data_folder):
    found = resolve(data_folder, TWITCH_STREAM_KEY=TWITCH_KEY, KICK_STREAM_URL=KICK_URL, KICK_STREAM_KEY=KICK_KEY)
    shown = f"{found!r} {found.targets[0]!r} {found.targets[0]}"
    for key in (TWITCH_KEY, KICK_KEY):
        assert key not in shown, f"a key survived in the printed form: {shown}"
    assert "twitch" in shown, "the name is still shown"


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        (f"rtmps://a.rtmps.youtube.com/live2/{YOUTUBE_KEY}", "rtmps://a.rtmps.youtube.com/***"),
        (f"rtmp://ingest.example.net/app?key={TWITCH_KEY}&backup=1", "rtmp://ingest.example.net/***"),
        (f"rtmp://ingest.example.net:1935/app/stream?streamkey={TWITCH_KEY}", "rtmp://ingest.example.net:1935/***"),
        (f"rtmp://ingest.example.net?{TWITCH_KEY}", "rtmp://ingest.example.net/***"),
        (f"rtmp://ingest.example.net#{TWITCH_KEY}", "rtmp://ingest.example.net/***"),
        (f"rtmps://user:{TWITCH_KEY}@ingest.example.net:443/app", "rtmps://ingest.example.net:443/***"),
        (f"rtmps://{TWITCH_KEY}@ingest.example.net/app", "rtmps://ingest.example.net/***"),
        (f"rtmp://user:pa/ss{TWITCH_KEY}@ingest.example.net/app", "rtmp://***"),
        (f"rtmp://user:pa?ss{TWITCH_KEY}@ingest.example.net/app", "rtmp://***"),
        (f"rtmp://user:pa#ss{TWITCH_KEY}@ingest.example.net/app", "rtmp://***"),
        ("rtmp://user:pa/ss@ingest.example.net/app/key", "rtmp://***"),
        ("rtmps://ingest.example.net", "rtmps://ingest.example.net/***"),
        (f"rtmp://[::1]:1935/app/{TWITCH_KEY}", "rtmp://[::1]:1935/***"),
        (f"ingest.example.net/app/{TWITCH_KEY}", "***"),
        (f"rtmp:///{TWITCH_KEY}", "***"),
        (f"rtmp://[broken/{TWITCH_KEY}", "***"),
        (TWITCH_KEY, "***"),
        ("", "***"),
    ],
)
def test_redact_keeps_the_host_and_hides_the_rest(address, expected):
    shown = targets.redact(address)
    assert shown == expected, f"redact({address!r}) gave {shown!r}, expected {expected!r}"
    assert TWITCH_KEY not in shown and YOUTUBE_KEY not in shown, f"a key survived redaction: {shown!r}"


# What ffmpeg 8 really prints when it cannot reach a platform, with the address it was given.
FFMPEG_LINES = [
    "[tcp @ 0x5db25b1b7d80] Connection to tcp://127.0.0.1:21999?tcp_nodelay=0 failed: Connection refused",
    "[rtmp @ 0x5db25b26d0c0] Cannot open connection tcp://127.0.0.1:21999?tcp_nodelay=0",
    "[out#0/flv @ 0x5db25b1a6980] Error opening output rtmp://127.0.0.1:21999/app/{key}?x=1: Connection refused",
    "Error opening output file rtmp://127.0.0.1:21999/app/{key}.",
    "Error opening output file rtmp://127.0.0.1:21999/app?key={key}.",
    "[rtmp @ 0x1] Server error: stream key {key} was rejected",
    "'rtmp://127.0.0.1:21999/app/{key}': Input/output error",
    "<rtmp://127.0.0.1:21999/app/{key}> and (rtmps://h.example.net/{key}), then {key}{key}",
]


@pytest.mark.parametrize("line", FFMPEG_LINES)
def test_scrub_removes_the_key_from_error_text_wherever_it_sits(line):
    shown = targets.scrub(line.format(key=TWITCH_KEY), [TWITCH_KEY])
    assert TWITCH_KEY not in shown, f"the key survived in: {shown!r}"
    assert "127.0.0.1:21999" in shown or "rejected" in shown, f"the host must stay readable: {shown!r}"


def test_scrub_keeps_the_words_around_an_address():
    line = f"[out#0/flv @ 0x5d] Error opening output rtmp://127.0.0.1:21999/app/{TWITCH_KEY}?x=1: Connection refused"
    shown = targets.scrub(line, [TWITCH_KEY])
    assert shown == "[out#0/flv @ 0x5d] Error opening output rtmp://127.0.0.1:21999/***: Connection refused", shown


def test_scrub_hides_a_key_even_when_no_secret_list_is_given_if_it_is_inside_an_address():
    shown = targets.scrub(f"cannot open rtmps://live.example.net/app/{KICK_KEY}", [])
    assert shown == "cannot open rtmps://live.example.net/***", shown


@pytest.mark.parametrize("key", ["ab'cdSECRET", "my key", 'quo"ted', "<angle>", "tab\tbed", "semi;colon.", "a/b?c#d"])
def test_scrub_hides_a_key_with_characters_that_end_an_address(key):
    shown = targets.scrub(f"Error opening output rtmp://h.example/app/{key}: Connection refused, key {key}.", [key])
    assert shown == "Error opening output rtmp://h.example/***: Connection refused, key ***.", f"key {key!r} gave {shown!r}"


def test_scrub_ignores_an_empty_secret():
    assert targets.scrub("plain text", ["", "absent"]) == "plain text", "an empty secret must not blank the text"
