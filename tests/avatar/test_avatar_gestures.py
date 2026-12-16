import json
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from avatar import characters, gestures
from hub import cli

pytestmark = pytest.mark.timeout(40)

ENGINE_LINES = {
    "js/render.js": (
        "  function render(time, dt) {\n"
        "    for (const p of PARAMS) F[p.key] = cur[p.key];\n"
        "      const byT = (pY + Math.max(dip, shake) + nod + brY) * USER.body;\n"
        "      const a = (d.alpha ? d.alpha() : p.alpha() * (L.hidden && !p.diff ? 0 : 1)) * L.opacity;\n"
    ),
    "js/physics.js": "      s.phi2 = clamp(s.phi2, ex - s.max * 1.6, ex + s.max * 1.6);\n",
}


@pytest.fixture
def hooked_engine(fake_engine):
    """The stand-in engine with the four lines the gesture patches look for."""
    for file, text in ENGINE_LINES.items():
        (fake_engine / file).write_text(text, encoding="utf-8")
    (fake_engine / "index.html").write_text("<html><body>engine page</body></html>", encoding="utf-8")
    return fake_engine


def test_every_patch_fits_its_line_once_and_calls_the_addon(hooked_engine):
    assert gestures.engine_fit(hooked_engine) == (4, 4)
    render, fitted, meant = gestures.patch("js/render.js", ENGINE_LINES["js/render.js"])
    assert (fitted, meant) == (3, 3)
    assert render.count("window.__hubGesture") == 4 and "__hubGesture.frame(F, body, time)" in render and "* hubF) * L.opacity" in render
    assert "window.__hubGesture.angle[s.id]" in gestures.patch("js/physics.js", ENGINE_LINES["js/physics.js"])[0]
    assert gestures.patch("js/avatar.js", "untouched")[0] == "untouched"


def test_a_changed_engine_line_is_left_alone_and_counted(hooked_engine):
    (hooked_engine / "js" / "physics.js").write_text("s.phi2 = somethingElse;\n", encoding="utf-8")
    assert gestures.engine_fit(hooked_engine) == (3, 4)
    twice = ENGINE_LINES["js/physics.js"] * 2
    assert gestures.patch("js/physics.js", twice) == (twice, 0, 1), "a line found twice is not the known engine; patch nothing"
    windows = ENGINE_LINES["js/physics.js"].replace("\n", "\r\n")
    assert gestures.patch("js/physics.js", windows)[1] == 1, "a checkout with Windows line ends must still fit"


def test_the_addon_tag_goes_in_once_before_the_end_of_the_page():
    page = gestures.with_addon("<html><body>x<script type=\"module\">start()</script>\n</body></html>")
    assert page.index(gestures.SCRIPT_TAG) < page.index("</body>") and page.count(gestures.SCRIPT_TAG) == 1
    assert gestures.with_addon(page) == page
    assert gestures.with_addon("bare").endswith(gestures.SCRIPT_TAG)


def test_the_queue_gives_a_new_page_no_old_gestures():
    queue = gestures.Queue(keep=3)
    start = queue.epoch
    assert queue.after(-1) == {"seq": 0, "epoch": start, "fired": []}
    assert [queue.fire(name) for name in ("nod", "wave", "nod")] == [1, 2, 3]
    assert queue.after(-1)["fired"] == [], "a page that just opened must not replay what was fired before"
    assert queue.after(1, start) == {"seq": 3, "epoch": start, "fired": ["wave", "nod"]}
    queue.fire("bounce")
    assert queue.after(0)["fired"] == ["wave", "nod", "bounce"], "only the newest three are kept"


def test_a_page_that_counted_under_an_earlier_server_gets_what_the_new_one_fired():
    old, new = gestures.Queue(), gestures.Queue()
    assert old.epoch != new.epoch
    for name in ("nod", "nod", "nod"):
        old.fire(name)
    new.fire("wave")
    new.fire("bounce")
    assert new.after(3, old.epoch)["fired"] == ["wave", "bounce"], "the page's number 3 is from the old server; nothing of the new one may be lost"
    assert new.after(2, new.epoch)["fired"] == []


def test_built_in_gestures_are_valid_and_a_character_adds_its_own(built_model):
    for name, gesture in gestures.BUILTIN.items():
        assert gestures._checked(name, gesture, "built in")["seconds"] == gesture["seconds"]
    characters.add("mira", built_model)
    toml = characters.characters_dir() / "mira" / "character.toml"
    toml.write_text(
        '[gestures.wave]\nabout = "waves"\nseconds = 2.5\n'
        'moves = [{move = "show", layers = ["arm up"]}, {move = "hide", layers = ["arm"]}, {move = "swing", part = "waveArm", degrees = 12, times = 4, start = 0.3, end = 2.2}]\n'
        '[gestures.nod]\nseconds = 0.5\nmoves = [{move = "nod", degrees = 5}]\n',
        encoding="utf-8",
    )
    found = gestures.known("mira")
    assert found["wave"]["moves"][2]["part"] == "waveArm" and found["nod"]["seconds"] == 0.5, "the character's own gesture wins over a built-in one"
    assert gestures.known()["nod"] == gestures.BUILTIN["nod"]


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ('[gestures.wave]\nseconds = 2\nmoves = []\n', "at least one move"),
        ('[gestures.wave]\nmoves = [{move = "nod"}]\n', "seconds"),
        ('[gestures.wave]\nseconds = 2\nmoves = [{move = "fly"}]\n', "moves are"),
        ('[gestures.wave]\nseconds = 2\nmoves = [{move = "nod", height = 3}]\n', "does not take height"),
        ('[gestures.wave]\nseconds = 2\nmoves = [{move = "show"}]\n', "needs `layers`"),
        ('[gestures.wave]\nseconds = 2\nmoves = [{move = "swing", degrees = 3}]\n', "needs `part`"),
        ('[gestures."a b"]\nseconds = 2\nmoves = [{move = "nod"}]\n', "gesture name"),
        ('[gestures.wave]\nseconds = 2\nmoves = [{move = "nod", degrees = "deep"}]\n', "`degrees` of move `nod`.*must be a number"),
        ('[gestures.wave]\nseconds = 2\nmoves = [{move = "face"}]\n', "needs `expression`"),
        ('[gestures.wave]\nseconds = 2\nmoves = [{move = "face", expression = 3}]\n', "needs `expression`"),
        ('[gestures.wave]\nseconds = 2\nmoves = [{move = "bounce", pixels = 5, start = true}]\n', "`start` of move `bounce`.*must be a number"),
    ],
)
def test_a_bad_gesture_definition_is_named(built_model, text, says):
    characters.add("mira", built_model)
    (characters.characters_dir() / "mira" / "character.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=says):
        gestures.known("mira")


def test_the_commands_list_and_refuse(data_folder, built_model, capsys):
    import socket

    with socket.socket() as probe:  # a port nothing listens on, even on a PC where the real avatar server runs
        probe.bind(("127.0.0.1", 0))
        free = probe.getsockname()[1]
    (data_folder / "config.toml").write_text(f"[avatar]\nport = {free}\n", encoding="utf-8")
    assert cli.main(["avatar", "gestures"]) == 0
    assert "bounce" in capsys.readouterr().out
    assert cli.main(["avatar", "gesture", "moonwalk"]) == 1
    assert "no gesture 'moonwalk'" in capsys.readouterr().err
    assert cli.main(["avatar", "gesture", "nod"]) == 1, "no server runs in this test"
    assert "is `hub avatar serve` running" in capsys.readouterr().err


def run_addon(script: str, before: str = "") -> dict:
    """Run the add-on in Node with a stand-in page, then the test's own script, and return what it prints as JSON."""
    code = (
        "globalThis.window = globalThis; globalThis.location = { search: '?model=mira', protocol: 'file:' };\n"
        + before
        + gestures.ADDON.read_text(encoding="utf-8")
        + "\nconst G = window.__hubGesture; const F = () => ({ yaw: 0, pitch: 0, roll: 0, bodyX: 0 });\n"
        + script
    )
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page add-on")
def test_the_addon_plays_a_gesture_and_leaves_nothing_behind():
    definitions = json.dumps({**gestures.BUILTIN, "wave": {"seconds": 2.0, "moves": [
        {"move": "show", "layers": ["arm up"]}, {"move": "hide", "layers": ["arm"]},
        {"move": "swing", "part": "waveArm", "degrees": 10, "times": 2, "offset": 5, "start": 0.5, "end": 1.5}]}})  # fmt: skip
    out = run_addon(
        f"G.defs = {definitions}; const body = {{ act: 0 }}; const seen = [];\n"
        "const step = (ms) => { const f = F(); G.frame(f, body, ms); seen.push({ ms, pitch: f.pitch, by: G.by, up: G.layer['arm up'], arm: G.fade['arm'], angle: G.angle.waveArm, act: body.act }); };\n"
        "const unknown = G.fire('moonwalk'); G.fire('nod'); G.fire('wave'); G.fire('bounce');\n"
        "for (let ms = 1000; ms <= 3400; ms += 50) step(ms);\n"
        "console.log(JSON.stringify({ unknown, seen, left: G.active.length }));"
    )
    seen = {frame["ms"]: frame for frame in out["seen"]}
    assert out["unknown"] is False and out["left"] == 0
    assert seen[1000]["pitch"] == 0 and min(frame["pitch"] for frame in out["seen"]) < -10, "the nod should start from rest and reach its depth"
    assert max(frame["by"] for frame in out["seen"]) > 100, "the bounce should push the body down"
    assert seen[2000]["up"] == 1 and seen[2000]["arm"] == 0, "in the middle of the wave the raised arm replaces the hanging one"
    assert 0 < seen[1050]["up"] < 1 and 0 < seen[2950]["up"] < 1, "the two arms cross-fade at both ends"
    assert seen[1250].get("angle") is None and seen[2000]["angle"] == pytest.approx(5 * 3.14159265 / 180, abs=1e-3), "the swing runs only inside its own span, around its offset"
    assert seen[3400] == {"ms": 3400, "pitch": 0, "by": 0, "act": 0}, "after the last gesture every value is back at rest"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page add-on")
def test_the_addon_adds_to_the_shoulder_lift_without_piling_up():
    out = run_addon(
        "G.defs = { up: { seconds: 1, moves: [{ move: 'shrug', pixels: 10, times: 1 }] } }; const body = { act: 0 }; const acts = [];\n"
        "G.fire('up');\n"
        "for (let ms = 0; ms <= 1200; ms += 100) { if (ms >= 600) body.act = 3; G.frame(F(), body, ms); acts.push(+body.act.toFixed(2)); }\n"
        "console.log(JSON.stringify({ acts }));"
    )
    acts = out["acts"]
    assert max(acts[:6]) == pytest.approx(10, abs=0.6), "alone, the lift follows the gesture"
    assert all(3 <= value <= 13.1 for value in acts[6:]) and acts[-1] == 3, "with the engine writing its own value each frame, the gesture adds to it and then lets go"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page add-on")
def test_the_addon_handles_the_same_gesture_twice_and_two_gestures_on_one_layer():
    out = run_addon(
        "G.defs = { a: { seconds: 1, moves: [{ move: 'show', layers: ['up'] }, { move: 'hide', layers: ['arm'] }, { move: 'bounce', pixels: 10 }] },\n"
        "           b: { seconds: 1, moves: [{ move: 'show', layers: ['up'] }, { move: 'hide', layers: ['arm'] }] } }; const body = { act: 0 }; const rows = [];\n"
        "G.fire('a'); G.frame(F(), body, 0); G.frame(F(), body, 500); const once = G.by;\n"
        "G.fire('a'); G.frame(F(), body, 600); rows.push({ active: G.active.length, by: G.by });\n"
        "G.fire('b'); G.frame(F(), body, 700); G.frame(F(), body, 1100); rows.push({ active: G.active.length, up: G.layer.up, arm: G.fade.arm });\n"
        "console.log(JSON.stringify({ once, rows }));"
    )
    assert out["once"] == pytest.approx(10, abs=0.01), "half way through one bounce the body is fully down"
    assert out["rows"][0] == {"active": 1, "by": 0}, "the same gesture fired again starts over; it must not run twice at once"
    assert out["rows"][1]["active"] == 2 and out["rows"][1]["up"] == 1 and out["rows"][1]["arm"] == 0, "two gestures sharing a layer: it stays shown, and the other stays hidden"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page add-on")
def test_the_addon_polls_the_server_and_plays_what_was_fired():
    """A stand-in server: the definitions, then one answer per poll. The page must send back the number and the start it was given."""
    out = run_addon(
        "(async () => { await new Promise((r) => setTimeout(r, 20));\n"
        "  for (let i = 0; i < 4; i++) { await G.poll(); played.push(G.active.map((a) => a.name).join('+')); G.active = []; }\n"
        "  console.log(JSON.stringify({ asked, played })); })();",
        before=(
            "const asked = [], played = []; globalThis.location.protocol = 'http:'; globalThis.setInterval = () => 0;\n"
            "const answers = [{ seq: 4, epoch: 'aa', fired: [] }, { seq: 5, epoch: 'aa', fired: ['nod'] }, { seq: 2, epoch: 'bb', fired: ['wave', 'nod'] }, { seq: 2, epoch: 'bb', fired: ['moonwalk'] }];\n"
            "globalThis.fetch = async (path) => { asked.push(path); const body = path.startsWith('/hub/gestures.json') ? { nod: { seconds: 1, moves: [] }, wave: { seconds: 1, moves: [] } } : answers.shift();\n"
            "  return { ok: true, json: async () => body }; };\n"
        ),
    )
    polls = [path for path in out["asked"] if "poll" in path]
    assert out["asked"][0] == "/hub/gestures.json?model=mira", "the page asks for its character's gestures first"
    assert polls == ["/hub/gestures/poll?after=-1&epoch=", "/hub/gestures/poll?after=4&epoch=aa", "/hub/gestures/poll?after=5&epoch=aa", "/hub/gestures/poll?after=2&epoch=bb"]
    assert out["played"] == ["", "nod", "wave+nod", ""], "fired gestures play, an unknown name is skipped"
    assert out["asked"].count("/hub/gestures.json?model=mira") == 2, "an unknown name makes the page read the definitions once more"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page add-on")
def test_a_face_is_set_for_its_span_and_the_earlier_one_comes_back():
    """A stand-in page: expression buttons that record their clicks, and the engine's state hook."""
    out = run_addon(
        "(async () => { G.defs = { grin: { seconds: 2, moves: [{ move: 'face', expression: 'smirk', start: 0.5, end: 1.5 }] },\n"
        "    cry: { seconds: 1, moves: [{ move: 'face', expression: 'sad' }] }, odd: { seconds: 1, moves: [{ move: 'face', expression: 'missing' }] } };\n"
        "  const body = { act: 0 }; const at = async (ms) => { G.frame(F(), body, ms); await null; await null; return current; };\n"
        "  const seen = []; G.fire('grin');\n"
        "  for (const ms of [0, 400, 600, 1400, 1600, 2100]) seen.push(await at(ms));\n"
        "  G.fire('grin'); await at(3000); seen.push(await at(3600)); G.fire('cry'); seen.push(await at(3700)); seen.push(await at(4600)); seen.push(await at(5100));\n"
        "  G.fire('odd'); seen.push(await at(6000)); seen.push(await at(7100));\n"
        "  console.log(JSON.stringify({ seen, clicks })); })();",
        before=(
            "let current = 'neutral'; const clicks = [];\n"
            "const button = (name) => ({ dataset: { name }, click: () => { clicks.push(name); current = name; } });\n"
            "globalThis.document = { querySelectorAll: () => ['neutral', 'smirk', 'sad'].map(button) }; globalThis.__state = () => ({ expr: current });\n"
        ),
    )
    assert out["seen"][:6] == ["neutral", "neutral", "smirk", "smirk", "neutral", "neutral"], "the face is on only inside its move's span"
    assert out["seen"][6:10] == ["smirk", "sad", "sad", "neutral"], "a gesture fired later takes the face over, and the face from before the first one comes back"
    assert out["seen"][10:] == ["neutral", "neutral"] and "missing" not in out["clicks"], "an expression the character does not have changes nothing"
    assert out["clicks"] == ["smirk", "neutral", "smirk", "sad", "neutral"]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page add-on")
def test_still_holds_the_head_at_one_pose_whatever_the_camera_says():
    out = run_addon(
        "G.defs = { hold: { seconds: 2, moves: [{ move: 'still', yaw: 0, pitch: -10, roll: 0 }] } }; const body = { act: 0 }; const rows = [];\n"
        "G.fire('hold');\n"
        "for (const ms of [0, 100, 1000, 1900, 2100]) { const f = { yaw: 20, pitch: 5, roll: -8, bodyX: 0.4 }; G.frame(f, body, ms); rows.push([f.yaw, f.pitch, f.roll, f.bodyX].map((v) => +v.toFixed(2))); }\n"
        "console.log(JSON.stringify({ rows }));"
    )
    rows = out["rows"]
    assert rows[0] == [20, 5, -8, 0.4] and rows[4] == [20, 5, -8, 0.4], "outside the move the camera's pose is untouched"
    assert rows[2] == [0, -10, 0, 0], "in the middle the head is at the fixed pose, not where the camera points"
    assert 0 < rows[1][0] < 20 and 0 < rows[3][0] < 20, "it eases in and out"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page add-on")
def test_brows_fade_to_the_amount_and_back():
    out = run_addon(
        "G.defs = { cover: { seconds: 2, moves: [{ move: 'brows', amount: 0 }] } }; const body = { act: 0 }; const rows = [];\n"
        "G.fire('cover');\n"
        "for (const ms of [0, 100, 1000, 1900, 2100]) { const f = { yaw: 0, pitch: 0, roll: 0, bodyX: 0, browShow: 0.55 }; G.frame(f, body, ms); rows.push(+f.browShow.toFixed(3)); }\n"
        "console.log(JSON.stringify({ rows }));"
    )
    rows = out["rows"]
    assert rows[0] == 0.55 and rows[4] == 0.55 and rows[2] == 0, f"brows at the model's own value outside, hidden in the middle: {rows}"
    assert 0 < rows[1] < 0.55 and 0 < rows[3] < 0.55, "eased in and out"


def test_the_server_hands_out_the_addon_the_definitions_and_the_fired_gestures(data_folder, hooked_engine, built_model):
    import threading

    from avatar import server

    characters.add("mira", built_model)
    (characters.characters_dir() / "mira" / "character.toml").write_text('[gestures.wave]\nseconds = 2\nmoves = [{move = "tilt", degrees = 5}]\n', encoding="utf-8")
    httpd = server._Server(("127.0.0.1", 0), server.make_handler(hooked_engine))
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def get(path, method="GET"):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, data=b"" if method == "POST" else None)
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.read().decode("utf-8"), response.headers

    try:
        page, headers = get("/index.html?model=mira&ui=0")
        assert gestures.SCRIPT_TAG in page and headers["Cache-Control"] == "no-store"
        assert "window.__hubGesture" in get("/hub/gestures.js")[0]
        assert "__hubGesture.frame(F, body, time)" in get("/js/render.js?v=123")[0], "the engine asks for its scripts with a version mark"
        assert get("/js/avatar.js")[0] == "// engine script", "a script with no patch is served as it is"
        assert "wave" in json.loads(get("/hub/gestures.json?model=mira")[0]) and "wave" not in json.loads(get("/hub/gestures.json?model=ghost")[0])
        assert "__hubGesture.frame(F, body, time)" in get("/js/../js/render%2ejs")[0], "another spelling of the path must not get the engine's own, unpatched file"
        first = json.loads(get("/hub/gestures/poll?after=-1")[0])
        assert (first["seq"], first["fired"]) == (0, [])
        assert json.loads(get("/hub/gesture?name=wave", "POST")[0]) == {"seq": 1, "name": "wave"}
        assert gestures.fire("127.0.0.1", port, "nod") == 2
        assert json.loads(get("/hub/gesture?name=bounce")[0])["seq"] == 3, "a plain GET fires too, for a button that can only open an address"
        assert json.loads(get(f"/hub/gestures/poll?after=0&epoch={first['epoch']}")[0])["fired"] == ["wave", "nod", "bounce"]
        assert json.loads(get("/hub/gestures/poll?after=9&epoch=earlier")[0])["fired"] == ["wave", "nod", "bounce"], "a page left over from an earlier server start gets everything of this one"
        for path, code in (("/hub/gesture?name=../x", 400), ("/hub/gesture?name=moonwalk", 400), ("/hub/gestures/poll?after=abc", 400)):
            with pytest.raises(urllib.error.HTTPError) as refused:
                get(path)
            assert refused.value.code == code, path
        from_a_website = urllib.request.Request(f"http://127.0.0.1:{port}/hub/gesture?name=nod", headers={"Sec-Fetch-Site": "cross-site"})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(from_a_website, timeout=5)
        assert refused.value.code == 403, "a page on another site must not be able to fire a gesture"
        (hooked_engine / "js" / "physics.js").write_bytes(b"\xff\xfe not text")
        with pytest.raises(urllib.error.HTTPError) as refused:
            get("/js/physics.js")
        assert refused.value.code == 404, "an engine file that cannot be read as text is an error answer, not a dropped connection"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_addon_file_ships_with_the_package():
    assert gestures.ADDON.is_file() and Path(gestures.ADDON).suffix == ".js"
