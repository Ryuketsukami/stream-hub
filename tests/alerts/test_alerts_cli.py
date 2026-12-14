from hub import cli


def test_rules_prints_the_rules_in_effect(write_rules, data_folder, capsys):
    write_rules('[speech]\nmin_usd = 7\nvoice = "Microsoft Zira Desktop"\n[filter]\nblocked_words = ["spoiler", "leak"]\n')
    assert cli.main(["alerts", "rules"]) == 0
    out = capsys.readouterr().out
    for expected in (
        str(data_folder / "alerts" / "rules.toml"),
        "default_rules.toml",
        "small        from $0        banner     6 s  speaks",
        "huge         from $50       spotlight  12 s  speaks",
        "speaks from:      $7",
        "voice:            Microsoft Zira Desktop",
        "cooldown:         30 s per person",
        "blocked words:    spoiler, leak",
        "gift:             {user} gifted {count} sub{s}",
    ):
        assert expected in out, f"`hub alerts rules` should print {expected!r}; it printed:\n{out}"
    assert "not there yet" not in out, "the personal file exists, so it must not be reported missing"


def test_rules_without_a_personal_file_says_how_to_get_one(capsys):
    assert cli.main(["alerts", "rules"]) == 0
    out = capsys.readouterr().out
    assert "not there yet; `hub data init` creates it" in out and "speaks from:      $2" in out, out


def test_rules_with_a_mistake_fails_and_names_it(write_rules, capsys):
    write_rules('[[tiers]]\nname = "x"\nmin_usd = 0\neffect = "sparkles"\nseconds = 5\nspeak = true\n')
    assert cli.main(["alerts", "rules"]) == 1
    assert "tier 'x': effect is 'sparkles'; expected one of banner, confetti, shake, spotlight" in capsys.readouterr().err


def test_data_init_creates_the_rules_file_and_it_loads(data_folder, capsys):
    assert cli.main(["data", "init"]) == 0
    made = data_folder / "alerts" / "rules.toml"
    assert made.exists(), "expected data/alerts/rules.toml copied from data.example/alerts/rules.toml.example"
    capsys.readouterr()
    assert cli.main(["alerts", "rules"]) == 0, "the example rules file must be valid as shipped"
    out = capsys.readouterr().out
    assert "small        from $0        banner     6 s  speaks" in out, "the example changes nothing until a line is uncommented"


def test_every_commented_line_in_the_example_is_valid_when_switched_on(data_folder):
    """The example is a starting point, so removing the `# ` from its settings must give working rules."""
    from alerts import rules
    from hub import paths

    example = (paths.example_dir() / "alerts" / "rules.toml.example").read_text(encoding="utf-8")
    switched_on = "\n".join(line[2:] if line.startswith("# ") and ("=" in line or line[2:].startswith("[")) else line for line in example.splitlines())
    (data_folder / "alerts").mkdir(parents=True)
    (data_folder / "alerts" / "rules.toml").write_text(switched_on, encoding="utf-8")
    loaded = rules.load()
    assert len(loaded.tiers) >= 2 and loaded.blocked_words, f"the example should show tiers and blocked words, got {loaded}"


def test_test_without_a_server_fails_with_a_hint(data_folder, capsys):
    data_folder.mkdir()
    (data_folder / "config.toml").write_text("[alerts]\nport = 9\n")
    assert cli.main(["alerts", "test", "--usd", "5"]) == 1
    err = capsys.readouterr().err
    assert "no alerts server at http://127.0.0.1:9" in err and "hub alerts serve" in err, err


def test_test_sends_a_donation_to_the_running_server(running_server, data_folder, capsys):
    data_folder.mkdir(exist_ok=True)
    (data_folder / "config.toml").write_text(f"[alerts]\nport = {running_server.port}\n")
    assert cli.main(["alerts", "test", "--usd", "25", "--user", "sam", "--message", "hi"]) == 0
    out = capsys.readouterr().out
    assert out.strip() == "queued: sam tipped $25 | tier big, shake | speech: read aloud", out
    entry = running_server.state()["current"]
    assert entry and (entry["donation"]["platform"], entry["donation"]["kind"], entry["donation"]["amount"], entry["donation"]["user"], entry["message"]) == ("test", "tip", 25.0, "sam", "hi")


def test_test_reports_why_the_server_refused(running_server, data_folder, capsys):
    data_folder.mkdir(exist_ok=True)
    (data_folder / "config.toml").write_text(f"[alerts]\nport = {running_server.port}\n")
    assert cli.main(["alerts", "test", "--usd", "-3"]) == 1
    assert "the server refused the donation: amount is -3.0; expected 0 to 1000000000" in capsys.readouterr().err
    assert cli.main(["alerts", "test", "--usd", "5", "--user", ""]) == 1
    assert "user is empty" in capsys.readouterr().err


def test_serve_on_a_port_in_use_fails_with_the_reason_and_leaves_nothing_behind(data_folder, capsys):
    import socket
    import tempfile
    from pathlib import Path

    def leftovers() -> set[Path]:
        return set(Path(tempfile.gettempdir()).glob("hub-alerts-*"))

    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        data_folder.mkdir()
        (data_folder / "config.toml").write_text(f"[alerts]\nport = {port}\n")
        before = leftovers()
        assert cli.main(["alerts", "serve"]) == 1
    printed = capsys.readouterr()
    assert f"could not listen on 127.0.0.1:{port}" in printed.err
    assert "alerts server on" not in printed.out, "the server must not say it runs when it could not start"
    assert leftovers() == before, f"a failed start left temporary folders: {leftovers() - before}"


def test_bad_settings_stop_the_commands_with_the_reason(data_folder, capsys):
    data_folder.mkdir()
    (data_folder / "config.toml").write_text('[alerts]\nhost = "0.0.0.0"\n')
    assert cli.main(["alerts", "serve"]) == 1
    assert "alerts.host is '0.0.0.0'" in capsys.readouterr().err
