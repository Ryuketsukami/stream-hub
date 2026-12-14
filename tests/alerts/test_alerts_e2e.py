"""The overlay and the dev panel in a real browser. Screenshots land in tests/alerts/screenshots/."""
import time
from pathlib import Path

import pytest
from playwright.sync_api import Error, expect, sync_playwright

pytestmark = pytest.mark.e2e

SHOTS = Path(__file__).with_name("screenshots")
PAYLOAD = "<script>window.pwned=1</script>"
IMAGE_PAYLOAD = "<img src=x onerror=window.pwned=2>"
# Stands in for the game behind the overlay, so a screenshot shows whether the text reads on a busy picture.
BACKDROP = "linear-gradient(135deg, #7fb7d6 0%, #3c6e57 45%, #c9a15b 100%)"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        try:
            chromium = playwright.chromium.launch()
        except Error as error:
            pytest.fail(f"Chromium for Playwright did not start. Install it with: uv run playwright install chromium\n{error}")
        yield chromium
        chromium.close()


@pytest.fixture
def open_page(browser):
    """Opens pages and fails the test afterwards if any page logged an error, such as a blocked script."""
    problems: list[str] = []
    context = browser.new_context(viewport={"width": 1920, "height": 1080})

    def note_console(message) -> None:
        # The browser logs every refused request. A 400 is the server refusing bad input, which some tests ask for.
        if message.type == "error" and "status of 400" not in message.text:
            problems.append(f"console error: {message.text}")

    def open_at(url: str):
        page = context.new_page()
        page.on("pageerror", lambda error: problems.append(f"page error: {error}"))
        page.on("console", lambda message: note_console(message))
        page.goto(url)
        return page

    yield open_at
    context.close()
    assert not problems, f"the pages logged errors: {problems}"


def wait_for(check, what: str, seconds: float = 8.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    pytest.fail(f"gave up after {seconds} s waiting until {what}")


def open_overlay(open_page, server):
    page = open_page(f"{server.address}/overlay")
    wait_for(lambda: server.state()["overlays"] == 1, "the overlay page connected its WebSocket")
    return page


def tip(server, **fields):
    return server.post("/api/donations", {"platform": "test", "kind": "tip", "amount": 5, "currency": "USD", "user": "sam", "message": "hi", **fields})


def inside_the_picture(page, selector: str) -> None:
    box = page.locator(selector).bounding_box()
    assert box is not None, f"{selector} is not on the page"
    right, bottom = box["x"] + box["width"], box["y"] + box["height"]
    assert box["x"] >= 0 and box["y"] >= 0 and right <= 1920 and bottom <= 1080, f"{selector} leaves the 1920x1080 picture: {box}"


def settle(page) -> None:
    """Wait for the entrance animation to end, so the screenshot shows the alert at rest."""
    page.wait_for_timeout(1300)


def test_the_overlay_shows_donation_markup_as_text(open_page, running_server):
    page = open_overlay(open_page, running_server)
    assert page.evaluate("getComputedStyle(document.documentElement).backgroundColor + getComputedStyle(document.body).backgroundColor") == "rgba(0, 0, 0, 0)rgba(0, 0, 0, 0)", "the page must be see-through for OBS"
    assert page.locator(".alert").count() == 0, "nothing shows before a donation"

    tip(running_server, user="sam", message=PAYLOAD)
    headline = page.locator(".alert .headline")
    expect(headline).to_be_visible()
    assert headline.inner_text() == "sam tipped $5"
    assert page.locator(".alert .message").inner_text() == PAYLOAD, "the message must show exactly as typed"
    assert page.locator(".alert .message").evaluate("node => node.children.length") == 0, "the message must hold text, not elements"
    assert page.locator("#stage script, #stage img").count() == 0
    assert page.evaluate("typeof window.pwned") == "undefined", "the script in the message ran"
    assert page.locator(".alert").get_attribute("data-effect") == "confetti"

    settle(page)
    assert page.evaluate("typeof window.pwned") == "undefined", "the script in the message ran after a moment"
    inside_the_picture(page, ".alert .card")
    page.evaluate(f"document.documentElement.style.background = {BACKDROP!r}")
    page.screenshot(path=SHOTS / "overlay.png")
    assert (SHOTS / "overlay.png").stat().st_size > 10_000


def test_markup_in_the_name_and_image_tags_stay_text(open_page, running_server):
    page = open_overlay(open_page, running_server)
    tip(running_server, user=IMAGE_PAYLOAD, message=IMAGE_PAYLOAD + "<b>bold</b>&amp;")
    expect(page.locator(".alert .headline")).to_have_text(f"{IMAGE_PAYLOAD} tipped $5")
    assert page.locator(".alert .message").inner_text() == IMAGE_PAYLOAD + "<b>bold</b>&amp;"
    page.wait_for_timeout(500)
    assert page.locator("#stage img, #stage b").count() == 0
    assert page.evaluate("typeof window.pwned") == "undefined", "the onerror handler in the donation ran"


@pytest.mark.parametrize(
    ("amount", "tier", "effect", "extra"),
    [(2, "small", "banner", None), (5, "medium", "confetti", ".confetti .piece"), (20, "big", "shake", None), (50, "huge", "spotlight", ".dim")],
)
def test_each_tier_has_its_own_effect(open_page, running_server, amount, tier, effect, extra):
    page = open_overlay(open_page, running_server)
    tip(running_server, amount=amount, message="that last round was amazing, this one is for the pizza fund")
    alert = page.locator(".alert")
    expect(alert).to_have_attribute("data-effect", effect)
    expect(page.locator(".alert .tier")).to_have_text(tier)
    expect(page.locator(".alert .platform")).to_have_text("test")
    if extra:
        assert page.locator(extra).count() > 0, f"the {effect} effect should add {extra}"
    assert page.locator(".confetti").count() == (1 if effect == "confetti" else 0)
    assert page.locator(".dim").count() == (1 if effect == "spotlight" else 0)
    settle(page)
    inside_the_picture(page, ".alert .card")
    page.evaluate(f"document.documentElement.style.background = {BACKDROP!r}")
    page.screenshot(path=SHOTS / f"overlay-{tier}.png")


def test_the_longest_name_and_message_stay_inside_the_card(open_page, running_server):
    page = open_overlay(open_page, running_server)
    name = "W" * 64
    words = ("the quick brown fox jumps over the lazy dog " * 12)[:500]
    tip(running_server, amount=50, user=name, message=words)
    expect(page.locator(".alert .headline")).to_be_visible()
    settle(page)
    inside_the_picture(page, ".alert .card")
    for selector in (".alert .headline", ".alert .message"):
        clipped = page.locator(selector).evaluate("node => [node.scrollHeight, node.clientHeight, node.scrollWidth, node.clientWidth]")
        assert clipped[0] <= clipped[1] + 1 and clipped[2] <= clipped[3] + 1, f"{selector} is cut off: content {clipped[0]}x{clipped[2]}, box {clipped[1]}x{clipped[3]}"
    page.evaluate(f"document.documentElement.style.background = {BACKDROP!r}")
    page.screenshot(path=SHOTS / "overlay-longest.png")

    running_server.post("/api/control", {"action": "clear"})
    tip(running_server, amount=2, user="sam", message="A" * 500)
    expect(page.locator(".alert .headline")).to_have_text("sam tipped $2")
    settle(page)
    inside_the_picture(page, ".alert .card")
    box = page.locator(".alert .message").evaluate("node => [node.scrollWidth, node.clientWidth]")
    assert box[0] <= box[1] + 1, f"a message with no spaces runs out of the card: content {box[0]} px wide, box {box[1]} px"


def test_the_overlay_reports_the_end_and_the_next_alert_plays(open_page, running_server, write_rules):
    write_rules('[[tiers]]\nname = "quick"\nmin_usd = 0\neffect = "banner"\nseconds = 1\nspeak = false\n')
    page = open_overlay(open_page, running_server)
    tip(running_server, user="ana")
    tip(running_server, user="ben")
    expect(page.locator(".alert .headline")).to_have_text("ana tipped $5")
    expect(page.locator(".alert .headline")).to_have_text("ben tipped $5", timeout=4000)
    history = running_server.state()["history"]
    assert [(e["donation"]["user"], e["state"]) for e in history] == [("ana", "played")], f"the overlay itself must report the end, not the server timeout: {history}"
    wait_for(lambda: running_server.state()["current"] is None, "the second alert ended")
    assert page.locator(".alert").count() == 0, "the alert must leave the page when it is over"


def test_the_whole_spotlight_fades_out_when_the_alert_leaves(open_page, running_server):
    page = open_overlay(open_page, running_server)
    tip(running_server, amount=50)
    expect(page.locator(".dim")).to_be_visible()
    settle(page)
    page.evaluate("document.querySelector('.alert').classList.add('leaving')")
    page.wait_for_timeout(200)
    midway = float(page.evaluate("getComputedStyle(document.querySelector('.alert')).opacity"))
    assert 0 < midway < 1, f"200 ms into leaving, the alert and its dark backdrop should be part faded; opacity is {midway}"
    page.wait_for_timeout(450)
    assert page.evaluate("getComputedStyle(document.querySelector('.alert')).opacity") == "0", "the backdrop must be gone at the end, not snap off"


def test_skip_removes_the_alert_from_the_overlay(open_page, running_server):
    page = open_overlay(open_page, running_server)
    tip(running_server, user="ana", amount=50)
    tip(running_server, user="ben")
    expect(page.locator(".alert .headline")).to_have_text("ana tipped $50")
    running_server.post("/api/control", {"action": "skip"})
    expect(page.locator(".alert .headline")).to_have_text("ben tipped $5")
    assert page.locator(".alert").count() == 1 and page.locator(".dim").count() == 0, "the skipped alert left something behind"
    running_server.post("/api/control", {"action": "clear"})
    expect(page.locator(".alert")).to_have_count(0)


def test_the_dev_panel_fires_a_preset_into_the_preview(open_page, running_server):
    page = open_page(f"{running_server.address}/dev")
    page.set_viewport_size({"width": 1500, "height": 1250})
    expect(page.locator("#connection")).to_have_text("connected")
    expect(page.locator("#presets button")).to_have_count(4)
    assert page.locator("#presets button").all_inner_texts() == ["small · $2", "medium · $5", "big · $20", "huge · $50"]
    expect(page.locator("#engine-name")).to_have_text("none")
    assert "browser" in page.locator("#engine-note").inner_text()
    assert page.locator("#rules-path").inner_text().endswith("alerts/rules.toml")
    assert page.locator("#tiers tbody tr").count() == 4

    preview = page.frame_locator("#overlay-frame")
    assert preview.locator(".alert").count() == 0
    page.locator('#presets button[data-tier="big"]').click()
    expect(preview.locator(".alert .headline")).to_have_text("jo tipped $20")
    expect(preview.locator(".alert")).to_have_attribute("data-effect", "shake")
    expect(page.locator("#result")).to_contain_text("Queued: jo tipped $20. Tier big, shake.")
    expect(page.locator("#queue .entry.playing strong")).to_have_text("jo tipped $20")

    frame = page.locator("#overlay-frame").bounding_box()
    holder = page.locator("#preview").bounding_box()
    assert abs(frame["width"] - holder["width"]) <= 2 and abs(frame["height"] - holder["height"]) <= 2, f"the preview should fill its box: frame {frame}, box {holder}"
    assert "conic-gradient" in page.locator("#preview").evaluate("node => getComputedStyle(node).backgroundImage"), "the preview needs the checkerboard behind it"
    settle(page)
    page.screenshot(path=SHOTS / "dev.png", full_page=True)


def test_the_dev_panel_form_controls_and_text_safety(open_page, running_server):
    page = open_page(f"{running_server.address}/dev")
    page.set_viewport_size({"width": 1500, "height": 1250})
    expect(page.locator("#connection")).to_have_text("connected")
    page.locator('button[data-action="pause"]').click()
    expect(page.locator("#pause")).to_have_text("Resume")

    expect(page.locator('select[name="platform"]')).to_have_value("test")
    page.fill('input[name="user"]', IMAGE_PAYLOAD)
    page.fill('textarea[name="message"]', PAYLOAD)
    page.fill('input[name="amount"]', "50")
    page.locator("#donation-form button[type=submit]").click()
    expect(page.locator("#queue .entry")).to_have_count(1)
    assert page.locator("#queue .entry strong").inner_text() == f"{IMAGE_PAYLOAD} tipped $50"
    assert page.locator("#queue .entry-message").inner_text() == PAYLOAD
    assert page.locator("#queue img, #queue script, #result img").count() == 0
    assert page.evaluate("typeof window.pwned") == "undefined", "donation text ran as script in the dev panel"

    page.select_option('select[name="platform"]', "twitch")
    assert page.locator('select[name="kind"] option').all_inner_texts() == ["tip", "bits", "sub", "gift"]
    page.select_option('select[name="kind"]', "bits")
    expect(page.locator('input[name="currency"]')).to_be_disabled()
    page.fill('input[name="user"]', "ana")
    page.fill('input[name="amount"]', "1.5")
    page.locator("#donation-form button[type=submit]").click()
    expect(page.locator("#result")).to_have_text("Refused: amount is 1.5; bits come in whole numbers")
    expect(page.locator("#queue .entry")).to_have_count(1)

    page.fill('input[name="amount"]', "2000")
    page.locator("#donation-form button[type=submit]").click()
    expect(page.locator("#queue .entry")).to_have_count(2)
    expect(page.locator("#queue .entry strong").nth(1)).to_have_text("ana cheered 2000 bits")
    assert page.frame_locator("#overlay-frame").locator(".alert").count() == 0, "nothing plays while paused"
    page.screenshot(path=SHOTS / "dev-queue.png", full_page=True)

    page.locator("#pause").click()
    expect(page.frame_locator("#overlay-frame").locator(".alert .headline")).to_have_text(f"{IMAGE_PAYLOAD} tipped $50")
    page.locator('button[data-action="skip"]').click()
    expect(page.frame_locator("#overlay-frame").locator(".alert .headline")).to_have_text("ana cheered 2000 bits")
    expect(page.locator("#history .entry .badge").first).to_have_text("skipped")
    page.locator('button[data-action="clear"]').click()
    expect(page.locator("#queue .empty")).to_have_text("Nothing is playing or waiting.")
    assert page.evaluate("typeof window.pwned") == "undefined"
    assert page.frame_locator("#overlay-frame").locator("body").evaluate("() => typeof window.pwned") == "undefined", "donation text ran as script in the preview"
