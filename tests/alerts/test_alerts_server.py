import asyncio
import json
import wave

import pytest
from aiohttp.test_utils import TestClient, TestServer

from alerts import server as server_module
from alerts.settings import AlertSettings
from hub import session

TIP = {"platform": "test", "kind": "tip", "amount": 5, "currency": "USD", "user": "sam", "message": "hi"}
SCRIPT = "<script>alert(1)</script>"
ONE_FAST_TIER = '[[tiers]]\nname = "quick"\nmin_usd = 0\neffect = "banner"\nseconds = 1\nspeak = true\n'


class FakeEngine:
    """Stands in for a speech engine: writes a short real WAV, or fails the way it is told to."""

    name = "fake"

    def __init__(self, makes_audio: bool = True, raises: bool = False) -> None:
        self.makes_audio = makes_audio
        self.raises = raises
        self.spoken: list[tuple[str, str]] = []

    def synthesize(self, text, voice, out_path) -> bool:
        self.spoken.append((text, voice))
        if self.raises:
            raise RuntimeError("the engine broke")
        if self.makes_audio:
            with wave.open(str(out_path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(8000)
                audio.writeframes(b"\x00\x00" * 800)
        return self.makes_audio


def serve(scenario, **options):
    """Run `scenario(client, server)` against a real server on a free local port."""
    options.setdefault("engine", FakeEngine(makes_audio=False))

    async def main():
        server = server_module.AlertServer(AlertSettings(), **options)
        async with TestClient(TestServer(server.app())) as client:
            await scenario(client, server)

    asyncio.run(main())


async def post(client, body, path="/api/donations"):
    response = await client.post(path, data=json.dumps(body), headers={"Content-Type": "application/json"})
    return response.status, await response.json()


async def until(socket, wanted, what: str):
    """Read states from the socket until one fits. Fails with the last state seen."""
    last = None
    try:
        async with asyncio.timeout(5):
            while True:
                last = await socket.receive_json()
                if wanted(last):
                    return last
    except TimeoutError:
        short = None if last is None else {k: last[k] for k in ("paused", "current", "waiting", "history")}
        pytest.fail(f"no state arrived where {what}; the last one was {json.dumps(short)[:1500]}")


def user_of(entry):
    return entry and entry["donation"]["user"]


def playing(name):
    return lambda state: user_of(state["current"]) == name


async def done(socket, state):
    await socket.send_json({"type": "done", "key": state["current"]["key"]})


# ---- the main path ----


def test_a_donation_reaches_the_overlay_and_done_starts_the_next():
    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        status, answer = await post(client, {**TIP, "user": "ana", "message": "first", "id": "evt-1"})
        assert status == 200 and answer["accepted"] is True, f"expected 200 accepted, got {status} {answer}"
        assert (answer["headline"], answer["tier"]["name"], answer["state"]) == ("ana tipped $5", "medium", "waiting")

        first = await until(overlay, playing("ana"), "ana's alert is current")
        current = first["current"]
        assert current["donation"] == {"id": "evt-1", "platform": "test", "kind": "tip", "amount": 5, "currency": "USD", "user": "ana", "message": "first", "count": 1}
        assert (current["headline"], current["message"], current["state"]) == ("ana tipped $5", "first", "playing")
        assert (current["tier"]["effect"], current["tier"]["seconds"]) == ("confetti", 8.0)
        assert current["speak"] is True and current["spoken_text"] == "ana tipped $5. first"

        await post(client, {**TIP, "user": "ben"})
        await post(client, {**TIP, "user": "cy"})
        queued = await until(overlay, lambda s: len(s["waiting"]) == 2, "two alerts wait")
        assert user_of(queued["current"]) == "ana", "a new donation must not replace the alert on screen"
        assert [user_of(e) for e in queued["waiting"]] == ["ben", "cy"]

        await done(overlay, queued)
        second = await until(overlay, playing("ben"), "ben's alert is current after ana's is done")
        assert [(user_of(e), e["state"]) for e in second["history"]] == [("ana", "played")]
        assert [user_of(e) for e in second["waiting"]] == ["cy"]

        await done(overlay, second)
        third = await until(overlay, playing("cy"), "cy's alert is current")
        await done(overlay, third)
        empty = await until(overlay, lambda s: s["current"] is None and len(s["history"]) == 3, "the queue is empty")
        assert [user_of(e) for e in empty["history"]] == ["cy", "ben", "ana"], "history lists the newest first"

    serve(scenario)


def test_a_late_or_made_up_done_report_changes_nothing():
    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        await post(client, {**TIP, "user": "ana"})
        await post(client, {**TIP, "user": "ben"})
        first = await until(overlay, playing("ana"), "ana's alert is current")
        await done(overlay, first)
        second = await until(overlay, playing("ben"), "ben's alert is current")

        for report in ({"type": "done", "key": first["current"]["key"]}, {"type": "done", "key": "nope"}, {"type": "done"}, {"type": "done", "key": 5}, ["done"]):
            await overlay.send_json(report)
        await overlay.send_str("not json")
        await overlay.send_str(json.dumps({"type": "done", "key": "x" * 5000})[:900])
        state = await (await client.get("/api/state")).json()
        assert user_of(state["current"]) == "ben", f"a stale report ended the wrong alert: {state['current']}"
        assert state["current"]["key"] == second["current"]["key"]

    serve(scenario)


def test_the_server_moves_on_when_the_overlay_never_reports(write_rules):
    write_rules(ONE_FAST_TIER)

    async def scenario(client, server):
        panel = await client.ws_connect("/ws?role=panel")
        await post(client, {**TIP, "user": "ana"})
        await post(client, {**TIP, "user": "ben"})
        await until(panel, playing("ana"), "ana's alert is current")
        started = asyncio.get_running_loop().time()
        moved = await until(panel, playing("ben"), "ben's alert starts after ana's timed out")
        waited = asyncio.get_running_loop().time() - started
        assert [(user_of(e), e["state"]) for e in moved["history"]] == [("ana", "timeout")]
        assert 1.0 <= waited < 3.0, f"the timeout is 1 s plus 0.3 s grace, but it took {waited:.2f} s"

    serve(scenario, finish_grace=0.3)


def test_the_timeout_waits_for_the_speech_to_end(write_rules):
    write_rules(ONE_FAST_TIER + "[speech]\nmin_usd = 0\n")

    async def scenario(client, server):
        long_message = "word " * 60  # about 315 spoken characters cut to 200, so about 20 s of browser speech
        await post(client, {**TIP, "message": long_message})
        await asyncio.sleep(0.05)
        entry = server.queue.current
        assert entry is not None and entry.alert.speak
        expected = len(entry.alert.spoken_text) / server_module.BROWSER_CHARS_PER_SECOND + 0.3
        assert server._timeout_for(entry) == pytest.approx(expected), "a spoken alert may run as long as its speech"
        assert expected > 15

    serve(scenario, finish_grace=0.3)


# ---- controls ----


def test_skip_clear_pause_and_resume():
    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        for name in ("ana", "ben", "cy", "dee"):
            await post(client, {**TIP, "user": name})
        await until(overlay, lambda s: user_of(s["current"]) == "ana" and len(s["waiting"]) == 3, "ana plays and three wait")

        status, answer = await post(client, {"action": "skip"}, "/api/control")
        assert (status, answer) == (200, {"done": "skip", "paused": False})
        skipped = await until(overlay, playing("ben"), "ben plays after ana is skipped")
        assert [(user_of(e), e["state"]) for e in skipped["history"]] == [("ana", "skipped")]

        status, answer = await post(client, {"action": "pause"}, "/api/control")
        assert (status, answer) == (200, {"done": "pause", "paused": True})
        paused = await until(overlay, lambda s: s["paused"], "the queue is paused")
        assert user_of(paused["current"]) == "ben", "pause must not cut the alert on screen"
        await done(overlay, paused)
        held = await until(overlay, lambda s: s["current"] is None, "ben finished")
        assert [user_of(e) for e in held["waiting"]] == ["cy", "dee"]
        await asyncio.sleep(0.2)
        assert server.queue.current is None, "nothing may start while paused"

        await post(client, {"action": "resume"}, "/api/control")
        resumed = await until(overlay, playing("cy"), "cy plays after resume")
        assert resumed["paused"] is False

        status, answer = await post(client, {"action": "clear"}, "/api/control")
        assert status == 200
        cleared = await until(overlay, lambda s: s["current"] is None and not s["waiting"], "everything is cleared")
        assert [(user_of(e), e["state"]) for e in cleared["history"]] == [("dee", "cleared"), ("cy", "cleared"), ("ben", "played"), ("ana", "skipped")]

        await post(client, {**TIP, "user": "eve"})
        await until(overlay, playing("eve"), "a donation after a clear plays")

    serve(scenario)


def test_skip_with_nothing_playing_is_harmless():
    async def scenario(client, server):
        await post(client, {"action": "pause"}, "/api/control")
        await post(client, {**TIP, "user": "ana"})
        status, _ = await post(client, {"action": "skip"}, "/api/control")
        state = await (await client.get("/api/state")).json()
        assert status == 200 and [user_of(e) for e in state["waiting"]] == ["ana"], "skip must not drop a waiting alert"

    serve(scenario)


# ---- bad input ----


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({**TIP, "amount": -5}, "amount is -5; expected 0 to 1000000000"),
        ({**TIP, "amount": "5"}, "amount is '5'; expected a number"),
        ({**TIP, "platform": "tiktok"}, "platform is 'tiktok'; expected one of twitch, youtube, kick, test"),
        ({**TIP, "platform": "twitch", "kind": "superchat"}, "kind 'superchat' does not exist on twitch; it has tip, bits, sub, gift"),
        ({**TIP, "user": ""}, "user is empty; every donation needs a name to show"),
        ({**TIP, "message": "x" * 501}, "message has 501 characters; the limit is 500"),
        ({**TIP, "admin": True}, "unknown field 'admin'; the fields are id, platform, kind, amount, currency, user, message, count"),
        ({"platform": "test"}, "kind is missing"),
        ([TIP], "expected an object with the donation's fields, got list"),
        ("tip", "expected an object with the donation's fields, got str"),
        (None, "expected an object with the donation's fields, got NoneType"),
    ],
)
def test_a_bad_donation_answers_400_with_the_reason(body, reason):
    async def scenario(client, server):
        status, answer = await post(client, body)
        assert status == 400, f"expected 400 for {body!r}, got {status} {answer}"
        assert answer == {"error": reason}
        assert not server.queue.waiting and server.queue.current is None, "a refused donation must not be queued"

    serve(scenario)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"{not json", "the body is not valid JSON"),
        (b"", "the body is not valid JSON"),
        (b"\xff\xfe", "the body is not valid JSON"),
        (b'{"platform":"test","kind":"tip","amount":NaN,"currency":"USD","user":"sam"}', "amount is nan; expected a number"),
        (b'{"platform":"test","kind":"tip","amount":1e999,"currency":"USD","user":"sam"}', "amount is inf; expected a number"),
        (b"[" * 12000, "the body is not valid JSON"),
    ],
)
def test_a_body_that_cannot_be_read_answers_400(raw, reason):
    async def scenario(client, server):
        response = await client.post("/api/donations", data=raw, headers={"Content-Type": "application/json"})
        answer = await response.json()
        assert response.status == 400, f"expected 400 for {raw[:40]!r}, got {response.status} {answer}"
        assert reason in answer["error"], answer

    serve(scenario)


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"action": "explode"}, "action is 'explode'; expected one of skip, clear, pause, resume"),
        ({"action": 5}, 'expected an object such as {"action": "skip"}'),
        ({}, 'expected an object such as {"action": "skip"}'),
        (["skip"], 'expected an object such as {"action": "skip"}'),
    ],
)
def test_a_bad_control_answers_400_with_the_reason(body, reason):
    async def scenario(client, server):
        status, answer = await post(client, body, "/api/control")
        assert status == 400 and reason in answer["error"], f"{status} {answer}"
        assert server.queue.paused is False

    serve(scenario)


def test_a_body_that_is_not_json_typed_is_refused():
    async def scenario(client, server):
        response = await client.post("/api/donations", data=json.dumps(TIP), headers={"Content-Type": "text/plain"})
        assert response.status == 415, "a plain-text post is what another website can send without asking; it must be refused"
        assert (await response.json())["error"] == "content type is 'text/plain'; send application/json"
        assert not server.queue.waiting and server.queue.current is None

    serve(scenario)


@pytest.mark.parametrize("extra", [1, 4000, 500_000])
def test_an_oversized_body_is_refused(extra):
    async def scenario(client, server):
        limit = server_module.MAX_BODY_BYTES
        body = json.dumps({**TIP, "message": ""})
        padded = body[:-1] + " " * (limit + extra - len(body)) + "}"
        assert len(padded) == limit + extra and json.loads(padded)["user"] == "sam", "the test body must be valid JSON that is only too large"
        response = await client.post("/api/donations", data=padded, headers={"Content-Type": "application/json"})
        assert response.status == 413, f"{len(padded)} bytes is over the limit of {limit}; got {response.status}"
        assert (await response.json()) == {"error": f"the body is larger than the limit of {limit} bytes"}
        assert not server.queue.waiting and server.queue.current is None, "an oversized donation must not be queued"

    serve(scenario)


def test_a_body_of_exactly_the_limit_is_accepted():
    async def scenario(client, server):
        body = json.dumps(TIP)
        padded = body[:-1] + " " * (server_module.MAX_BODY_BYTES - len(body)) + "}"
        response = await client.post("/api/donations", data=padded, headers={"Content-Type": "application/json"})
        assert response.status == 200, f"{len(padded)} bytes is within the limit; got {response.status} {await response.text()}"

    serve(scenario)


def test_an_unknown_socket_role_is_refused():
    async def scenario(client, server):
        response = await client.get("/ws?role=admin")
        assert response.status == 400
        assert (await response.json())["error"] == "role is 'admin'; expected one of overlay, preview, panel"

    serve(scenario)


# ---- only this PC's own pages ----


def test_another_website_cannot_post_or_listen():
    async def scenario(client, server):
        evil = {"Origin": "https://evil.example"}
        response = await client.post("/api/donations", json=TIP, headers=evil)
        assert response.status == 403, f"a post from another origin must be refused, got {response.status}"
        assert "another site" in (await response.json())["error"]
        response = await client.post("/api/control", json={"action": "clear"}, headers=evil)
        assert response.status == 403
        response = await client.get("/ws?role=panel", headers={**evil, "Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="})
        assert response.status == 403, f"a socket from another origin must be refused, got {response.status}"
        response = await client.get("/api/state", headers={"Origin": "null"})
        assert response.status == 403, "a sandboxed or local-file page is not this server's page"
        assert not server.queue.waiting and server.queue.current is None

        own = {"Origin": f"http://127.0.0.1:{client.port}"}
        response = await client.post("/api/donations", json=TIP, headers=own)
        assert response.status == 200, f"the server's own pages must be let in, got {response.status}"

    serve(scenario)


def test_a_request_under_another_host_name_is_refused():
    async def scenario(client, server):
        response = await client.get("/api/state", headers={"Host": "evil.example:8781"})
        assert response.status == 403, "a rebound DNS name must not reach the API"
        assert "this server answers on 127.0.0.1 only" in (await response.json())["error"]
        response = await client.get("/api/state", headers={"Host": f"localhost:{client.port}"})
        assert response.status == 200

    serve(scenario)


def test_the_server_refuses_to_listen_beyond_this_pc():
    with pytest.raises(ValueError, match="alerts.host is '0.0.0.0'"):
        AlertSettings(host="0.0.0.0")


# ---- pages ----


@pytest.mark.parametrize(
    ("path", "kind", "has"),
    [
        ("/overlay", "text/html", '<script src="/static/overlay.js">'),
        ("/dev", "text/html", '<script src="/static/dev.js">'),
        ("/static/overlay.js", "javascript", "textContent"),
        ("/static/overlay.css", "text/css", "background: transparent"),
        ("/static/dev.js", "javascript", "textContent"),
        ("/static/dev.css", "text/css", ".checker"),
    ],
)
def test_pages_are_served_with_a_policy_that_blocks_injected_script(path, kind, has):
    async def scenario(client, server):
        response = await client.get(path)
        text = await response.text()
        assert response.status == 200, f"{path} answered {response.status}"
        assert kind in response.headers["Content-Type"], response.headers["Content-Type"]
        assert has in text, f"{path} does not contain {has!r}"
        policy = response.headers.get("Content-Security-Policy", "")
        assert "default-src 'self'" in policy and "unsafe-inline" not in policy and "unsafe-eval" not in policy, policy
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert sink not in text, f"{path} uses {sink}, which can turn donation text into markup"
        if kind == "text/html":
            assert "<script>" not in text and "onclick" not in text and "style=" not in text, f"{path} has inline code the policy would block"

    serve(scenario)


def test_the_front_page_leads_to_the_dev_panel():
    async def scenario(client, server):
        response = await client.get("/", allow_redirects=False)
        assert (response.status, response.headers["Location"]) == (302, "/dev")

    serve(scenario)


def test_markup_in_a_donation_travels_as_plain_json_text():
    async def scenario(client, server):
        status, answer = await post(client, {**TIP, "user": "<img src=x onerror=alert(1)>", "message": SCRIPT})
        assert status == 200
        state = await (await client.get("/api/state")).json()
        entry = state["current"] or state["waiting"][0]
        assert entry["message"] == SCRIPT and entry["headline"] == "<img src=x onerror=alert(1)> tipped $5"
        response = await client.get("/api/state")
        assert response.headers["Content-Type"].startswith("application/json")
        assert response.headers["X-Content-Type-Options"] == "nosniff", "a browser must not guess that the state is a page"

    serve(scenario)


def test_the_state_says_which_rules_and_engine_are_in_effect(data_folder):
    async def scenario(client, server):
        state = await (await client.get("/api/state")).json()
        assert state["engine"] == {"setting": "auto", "active": "fake", "note": "Set by the caller."}
        assert [tier["name"] for tier in state["rules"]["tiers"]] == ["small", "medium", "big", "huge"]
        assert state["rules_file"]["path"] == str(data_folder / "alerts" / "rules.toml")
        assert state["rules_file"]["exists"] is False and state["rules_file"]["error"] == ""
        assert state["session"] is None and state["overlays"] == 0 and state["paused"] is False
        assert state["platform_kinds"]["twitch"] == ["tip", "bits", "sub", "gift"]

    serve(scenario)


def test_the_state_counts_obs_overlays_but_not_previews():
    async def scenario(client, server):
        panel = await client.ws_connect("/ws")
        preview = await client.ws_connect("/ws?role=preview")
        await until(panel, lambda s: s["overlays"] == 0, "no overlay is counted for a preview")
        overlay = await client.ws_connect("/ws?role=overlay")
        await until(panel, lambda s: s["overlays"] == 1, "one overlay is counted")
        await overlay.close()
        await until(panel, lambda s: s["overlays"] == 0, "the overlay count drops when it disconnects")
        await preview.close()

    serve(scenario)


# ---- rules while running ----


def test_a_saved_rules_file_applies_to_the_next_donation(write_rules):
    async def scenario(client, server):
        _, before = await post(client, {**TIP, "user": "ana"})
        assert before["tier"]["name"] == "medium"
        write_rules('[[tiers]]\nname = "everything"\nmin_usd = 0\neffect = "shake"\nseconds = 3\nspeak = false\n')
        _, after = await post(client, {**TIP, "user": "ben"})
        assert (after["tier"]["name"], after["tier"]["effect"], after["speak"]) == ("everything", "shake", False)
        assert after["reason"] == "the everything tier does not speak"

    serve(scenario)


def test_a_broken_rules_file_keeps_the_last_good_rules_and_says_why(write_rules):
    async def scenario(client, server):
        await post(client, {**TIP, "user": "ana"})
        write_rules("[speech]\nmin_usd = -4\n")
        status, answer = await post(client, {**TIP, "user": "ben"})
        assert status == 200 and answer["tier"]["name"] == "medium", "a typo in the rules must not stop alerts"
        state = await (await client.get("/api/state")).json()
        assert "speech.min_usd is -4" in state["rules_file"]["error"], state["rules_file"]
        write_rules("[speech]\nmin_usd = 100\n")
        _, fixed = await post(client, {**TIP, "user": "cy"})
        state = await (await client.get("/api/state")).json()
        assert state["rules_file"]["error"] == "" and fixed["speak"] is False, "a fixed file must be picked up"

    serve(scenario)


def test_a_rules_file_in_another_encoding_does_not_lose_a_donation(write_rules, data_folder):
    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        await post(client, {**TIP, "user": "ana"})
        await post(client, {**TIP, "user": "ben"})
        first = await until(overlay, playing("ana"), "ana's alert is current")
        write_rules("")
        (data_folder / "alerts" / "rules.toml").write_bytes("[speech]\nmin_usd = 3\n".encode("utf-16"))

        status, answer = await post(client, {**TIP, "user": "cy"})
        assert status == 200 and answer["tier"]["name"] == "medium", f"a file saved as UTF-16 must not refuse a donation: {status} {answer}"
        await post(client, {"action": "skip"}, "/api/control")
        moved = await until(overlay, playing("ben"), "ben's alert starts after the skip, with the unreadable file in place")
        assert "is not saved as UTF-8 text" in moved["rules_file"]["error"], moved["rules_file"]
        assert first["rules_file"]["error"] == ""

    serve(scenario)


def test_a_rules_folder_that_cannot_be_opened_does_not_stop_alerts(write_rules, data_folder):
    import os

    if os.name == "nt" or os.geteuid() == 0:
        pytest.skip("needs file permissions that this user cannot bypass")
    write_rules("[speech]\nmin_usd = 3\n")
    folder = data_folder / "alerts"

    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        folder.chmod(0)
        try:
            status, _ = await post(client, TIP)
            assert status == 200
            state = await until(overlay, playing("sam"), "the alert plays although the rules folder is locked")
            assert state["rules_file"]["exists"] is False
        finally:
            folder.chmod(0o700)

    serve(scenario)


def test_a_rules_file_that_is_broken_at_start_falls_back_to_the_defaults(write_rules):
    write_rules("tiers = 5\n")

    async def scenario(client, server):
        status, answer = await post(client, TIP)
        state = await (await client.get("/api/state")).json()
        assert status == 200 and answer["tier"]["name"] == "medium"
        assert "tiers is 5" in state["rules_file"]["error"]

    serve(scenario)


def test_the_cooldown_outlasts_the_short_history(write_rules):
    write_rules("[speech]\ncooldown_seconds = 600\n")
    now = [1000.0]

    async def scenario(client, server):
        _, first = await post(client, TIP)
        for number in range(60):
            await post(client, {**TIP, "user": f"viewer{number}", "amount": 1})
        await post(client, {"action": "clear"}, "/api/control")
        now[0] += 599
        _, again = await post(client, TIP)
        assert first["speak"] is True
        assert again["speak"] is False, f"sam was read aloud 599 s ago and 60 alerts came between; the 600 s cooldown must still hold: {again['reason']}"
        now[0] += 1
        _, later = await post(client, TIP)
        assert later["speak"] is True, f"at 600 s the cooldown is over: {later['reason']}"
        assert len(server._spoken) == 1, f"alerts past their cooldown must be forgotten, kept {len(server._spoken)}"

    serve(scenario, clock=lambda: now[0])


def test_the_speech_cooldown_holds_across_donations():
    async def scenario(client, server):
        _, first = await post(client, TIP)
        _, second = await post(client, TIP)
        _, other = await post(client, {**TIP, "user": "ana"})
        assert first["speak"] is True
        assert second["speak"] is False and "cooldown is 30 s" in second["reason"], second["reason"]
        assert other["speak"] is True, "the cooldown is per person"

    serve(scenario)


# ---- speech ----


def test_an_engine_that_makes_audio_gives_the_overlay_a_file(write_rules):
    write_rules('[speech]\nvoice = "Test Voice"\n')
    engine = FakeEngine()

    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        await post(client, {**TIP, "message": "hello there"})
        state = await until(overlay, playing("sam"), "sam's alert is current")
        assert engine.spoken == [("sam tipped $5. hello there", "Test Voice")]
        url = state["current"]["audio"]
        assert url == f"/audio/{state['current']['key']}.wav"
        response = await client.get(url)
        body = await response.read()
        assert response.status == 200 and body[:4] == b"RIFF" and body[8:12] == b"WAVE", f"{url} is not a WAV file: {body[:12]!r}"
        assert response.headers["Content-Type"] in ("audio/x-wav", "audio/wav", "audio/vnd.wave"), response.headers["Content-Type"]

        await done(overlay, state)
        await until(overlay, lambda s: s["current"] is None, "the alert is over")
        assert (await client.get(url)).status == 404, "audio of a finished alert must be gone"
        assert list(server._audio_dir.iterdir()) == [], "the audio file must be deleted with it"

    serve(scenario, engine=engine)


def test_without_engine_audio_the_overlay_is_told_to_speak_itself():
    engine = FakeEngine(makes_audio=False)

    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        await post(client, TIP)
        current = (await until(overlay, playing("sam"), "sam's alert is current"))["current"]
        assert current["audio"] is None and current["speak"] is True and current["spoken_text"] == "sam tipped $5. hi"
        assert engine.spoken == [("sam tipped $5. hi", "")]

    serve(scenario, engine=engine)


def test_an_alert_that_is_not_spoken_never_reaches_the_engine():
    engine = FakeEngine()

    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        await post(client, {**TIP, "amount": 1})
        current = (await until(overlay, playing("sam"), "sam's alert is current"))["current"]
        assert current["speak"] is False and current["audio"] is None
        assert engine.spoken == [], "nothing may be synthesized for a silent alert"

    serve(scenario, engine=engine)


def test_an_engine_that_breaks_does_not_stop_the_queue():
    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        await post(client, {**TIP, "user": "ana"})
        first = await until(overlay, playing("ana"), "ana's alert plays although the engine raised")
        assert first["current"]["audio"] is None
        await post(client, {**TIP, "user": "ben"})
        await done(overlay, first)
        await until(overlay, playing("ben"), "ben's alert plays too")

    serve(scenario, engine=FakeEngine(raises=True))


def test_no_audio_path_can_be_walked_out_of_the_folder():
    async def scenario(client, server):
        for path in ("/audio/..%2F..%2Fetc%2Fpasswd.wav", "/audio/nope.wav", "/audio/.wav"):
            response = await client.get(path)
            assert response.status == 404, f"{path} answered {response.status}"

    serve(scenario)


# ---- who decides that an alert is over ----


def test_a_preview_ends_alerts_only_when_obs_is_not_connected():
    async def scenario(client, server):
        preview = await client.ws_connect("/ws?role=preview")
        panel = await client.ws_connect("/ws?role=panel")
        await post(client, {**TIP, "user": "ana"})
        await post(client, {**TIP, "user": "ben"})
        await post(client, {**TIP, "user": "cy"})
        first = await until(preview, playing("ana"), "ana's alert is current")

        await done(panel, first)
        await asyncio.sleep(0.1)
        assert user_of(server.state()["current"]) == "ana", "the dev panel itself never ends an alert"

        await done(preview, first)
        second = await until(preview, playing("ben"), "with no OBS overlay, the preview's report counts")

        overlay = await client.ws_connect("/ws?role=overlay")
        await until(overlay, playing("ben"), "the overlay sees ben's alert")
        await done(preview, second)
        await asyncio.sleep(0.1)
        assert user_of(server.state()["current"]) == "ben", "with OBS connected, a muted preview must not cut the alert short"
        await done(overlay, second)
        await until(overlay, playing("cy"), "the overlay's report counts")

    serve(scenario)


# ---- the session log ----


def test_an_accepted_donation_is_written_to_the_open_session():
    made = session.new("Test stream", ["twitch"])

    async def scenario(client, server):
        await post(client, {**TIP, "id": "evt-9", "amount": 25, "message": SCRIPT})
        await post(client, {**TIP, "amount": -1})
        await post(client, {"platform": "twitch", "kind": "bits", "amount": 150, "user": "ana"})
        state = await (await client.get("/api/state")).json()
        assert state["session"] == made.id

    serve(scenario)
    events = session.load(made.id).read("events")
    assert len(events) == 2, f"two donations were accepted and one refused, but the log has {len(events)} lines: {events}"
    first, second = events
    assert first.pop("at"), "every line carries the time it was written"
    assert first == {
        "type": "donation", "id": "evt-9", "platform": "test", "kind": "tip", "amount": 25, "currency": "USD",
        "user": "sam", "message": SCRIPT, "count": 1, "value_usd": 25, "tier": "big", "spoken": True,
    }
    assert (second["platform"], second["kind"], second["amount"], second["currency"], second["value_usd"], second["tier"], second["spoken"]) == (
        "twitch", "bits", 150, "BITS", 1.5, "small", False,
    )


def test_donations_go_to_the_latest_session_only():
    from datetime import datetime, timezone

    older = session.new("Monday", when=datetime(2026, 1, 5, 20, 0, tzinfo=timezone.utc))
    newer = session.new("Tuesday", when=datetime(2026, 1, 6, 20, 0, tzinfo=timezone.utc))
    serve(lambda client, server: post(client, TIP))
    assert len(session.load(newer.id).read("events")) == 1
    assert session.load(older.id).read("events") == []


def test_without_a_session_nothing_is_written(data_folder):
    serve(lambda client, server: post(client, TIP))
    assert not data_folder.exists(), f"with no session the server must not create files in the data folder: {list(data_folder.rglob('*'))}"


def test_a_session_that_has_ended_gets_no_more_lines():
    made = session.new("Over")
    made.end()

    async def scenario(client, server):
        status, _ = await post(client, TIP)
        state = await (await client.get("/api/state")).json()
        assert status == 200 and state["session"] is None

    serve(scenario)
    assert session.load(made.id).read("events") == []


@pytest.mark.parametrize("damage", ["id is a number", "events is a folder"])
def test_a_session_log_that_cannot_be_written_does_not_cost_the_alert(damage):
    made = session.new("Damaged")
    if damage == "id is a number":
        path = made.folder / "session.json"
        path.write_text(path.read_text().replace(f'"{made.id}"', "5"))
    else:
        (made.folder / "events.jsonl").mkdir()

    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        status, answer = await post(client, TIP)
        assert status == 200, f"a log that cannot be written must not refuse the donation: {status} {answer}"
        await until(overlay, playing("sam"), "the alert plays although the log failed")

    serve(scenario)


def test_half_an_emoji_in_a_donation_is_logged_and_played():
    made = session.new("Emoji")

    async def scenario(client, server):
        overlay = await client.ws_connect("/ws?role=overlay")
        response = await client.post("/api/donations", data='{"platform":"test","kind":"tip","amount":5,"currency":"USD","user":"sam","message":"hi \\ud83d"}', headers={"Content-Type": "application/json"})
        assert response.status == 200, f"{response.status} {await response.text()}"
        state = await until(overlay, playing("sam"), "the alert plays")
        assert state["current"]["message"] == "hi ?"

    serve(scenario)
    assert [event["message"] for event in session.load(made.id).read("events")] == ["hi ?"]


def test_a_session_that_cannot_be_read_does_not_stop_alerts(data_folder):
    broken = data_folder / "sessions" / "2026-01-01_0000-broken"
    broken.mkdir(parents=True)
    (broken / "session.json").write_text("{not json")

    async def scenario(client, server):
        status, answer = await post(client, TIP)
        assert status == 200, f"a damaged session file must not refuse donations: {status} {answer}"

    serve(scenario)
