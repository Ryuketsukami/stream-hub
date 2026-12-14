"""`hub alerts`: run the playground, fire a test donation, print the rules."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any

from . import rules as rules_module, server, settings as settings_module
from .settings import LOCAL_HOST


def _settings() -> settings_module.AlertSettings | None:
    try:
        return settings_module.load()
    except settings_module.SettingsError as error:
        print(f"settings: {error}", file=sys.stderr)
        return None


def _serve(_: argparse.Namespace) -> int:
    settings = _settings()
    if settings is None:
        return 1
    try:
        server.run(settings)
    except OSError as error:
        print(f"could not listen on {LOCAL_HOST}:{settings.port}: {error}", file=sys.stderr)
        return 1
    return 0


def _test(args: argparse.Namespace) -> int:
    settings = _settings()
    if settings is None:
        return 1
    address = f"http://{LOCAL_HOST}:{settings.port}"
    donation = {"platform": "test", "kind": "tip", "amount": args.usd, "currency": "USD", "user": args.user, "message": args.message}
    request = urllib.request.Request(
        f"{address}/api/donations",
        data=json.dumps(donation).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            answer: dict[str, Any] = json.load(response)
    except urllib.error.HTTPError as error:
        print(f"the server refused the donation: {_reason(error)}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"no alerts server at {address} ({error}); start it with `hub alerts serve`", file=sys.stderr)
        return 1
    print(f"queued: {answer['headline']} | tier {answer['tier']['name']}, {answer['tier']['effect']} | speech: {answer['reason']}")
    return 0


def _stop(_: argparse.Namespace) -> int:
    settings = _settings()
    if settings is None:
        return 1
    address = f"http://{LOCAL_HOST}:{settings.port}"
    request = urllib.request.Request(
        f"{address}/api/control", data=json.dumps({"action": "stop"}).encode("utf-8"), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=10):
            pass
    except urllib.error.HTTPError as error:
        print(f"the server refused to stop: {_reason(error)}", file=sys.stderr)
        return 1
    except OSError:
        print(f"no alerts server at {address}; nothing to stop")
        return 0
    print("alerts server stopping")
    return 0


def _reason(error: urllib.error.HTTPError) -> str:
    try:
        return json.load(error)["error"]
    except (ValueError, KeyError, TypeError):
        return f"HTTP {error.code}"


def _rules(_: argparse.Namespace) -> int:
    personal = rules_module.personal_path()
    try:
        rules = rules_module.load()
    except rules_module.RulesError as error:
        print(f"rules: {error}", file=sys.stderr)
        return 1
    print(f"defaults:   {rules_module.DEFAULT_RULES}")
    print(f"your rules: {personal}" + ("" if personal.exists() else "  (not there yet; `hub data init` creates it)"))
    print("\ntiers")
    for tier in rules.tiers:
        speaks = "speaks" if tier.speak else "silent"
        print(f"  {tier.name:<12} from ${tier.min_usd:<8g} {tier.effect:<10} {tier.seconds:g} s  {speaks}")
    print("\nspeech")
    print(f"  speaks from:      ${rules.speak_min_usd:g}")
    print(f"  longest spoken:   {rules.max_spoken_chars} characters")
    print(f"  voice:            {rules.voice or '(the engine default)'}")
    print(f"  cooldown:         {rules.cooldown_seconds:g} s per person")
    print("\nfilter")
    print(f"  blocked words:    {', '.join(rules.blocked_words) or '(none)'}")
    print(f"  hidden name:      {rules.hidden_name}")
    print("\ntemplates")
    print(f"  spoken:           {rules.spoken}")
    for kind, template in rules.headlines.items():
        print(f"  {kind + ':':<17} {template}")
    return 0


def register(commands: Any) -> None:
    alerts = commands.add_parser("alerts", help="donation alerts: overlay, speech, dev panel")
    actions = alerts.add_subparsers(dest="action", required=True)
    actions.add_parser("serve", help="run the overlay and the dev panel on this PC").set_defaults(run=_serve)
    test = actions.add_parser("test", help="send a test donation to the running server")
    test.add_argument("--usd", type=float, default=5.0, help="the amount in US dollars (default 5)")
    test.add_argument("--user", default="sam", help="the name shown (default sam)")
    test.add_argument("--message", default="", help="the message shown and read aloud")
    test.set_defaults(run=_test)
    actions.add_parser("rules", help="print the rules in effect").set_defaults(run=_rules)
    actions.add_parser("stop", help="stop the running server from another terminal").set_defaults(run=_stop)
