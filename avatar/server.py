"""The avatar page server: the engine's files, with each character's model served from the data folder."""
from __future__ import annotations

import http.server
import json
import posixpath
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from hub import config, paths

from . import characters, gestures, keys, language

STOP_NAME = "avatar.stop"
_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json", ".wasm": "application/wasm",
          ".task": "application/octet-stream", ".map": "application/json"}  # fmt: skip


def stop_file() -> Path:
    return paths.data_dir() / "cache" / STOP_NAME


def answers(host: str, port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((host, port)) == 0


class _Server(http.server.ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR lets a second server bind a port that is in use. One server per port.
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def model_list(engine: Path) -> list[dict[str, str]]:
    """What the page's model picker shows: characters from the data folder first, then the engine's samples."""
    listed = [{"name": name} for name in characters.names()]
    seen = {entry["name"] for entry in listed}
    try:
        samples = json.loads((engine / "models" / "index.json").read_text(encoding="utf-8")).get("models", [])
    except (OSError, ValueError, AttributeError):
        samples = []
    for sample in samples:
        if isinstance(sample, dict) and isinstance(sample.get("name"), str) and sample["name"] not in seen:
            if (engine / "models" / sample["name"] / "model.json").is_file():
                listed.append(sample)
    return listed


def make_handler(engine: Path, fired: gestures.Queue | None = None) -> type[http.server.SimpleHTTPRequestHandler]:
    fired = fired or gestures.Queue()

    class Handler(http.server.SimpleHTTPRequestHandler):
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **_TYPES}

        def __init__(self, *arguments, **options):
            super().__init__(*arguments, directory=str(engine), **options)

        def end_headers(self) -> None:
            # The engine's scripts and a rebuilt model must never come from the browser's cache.
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def _send(self, body: str | bytes, kind: str = "application/json", status: int = 200) -> None:
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _file(self, path: Path, kind: str, change=None) -> None:
            """A text file, changed on the way out if asked. A file that is missing or not text is a 404, not a crash."""
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, ValueError):
                self.send_error(404)
                return
            self._send(change(text) if change else text, kind)

        def _json(self, value, status: int = 200) -> None:
            self._send(json.dumps(value, ensure_ascii=False), status=status)

        def _gesture(self, url) -> bool:
            """The gesture addresses under /hub/. True when this request was one of them."""
            asked = parse_qs(url.query)
            first = lambda key: (asked.get(key) or [""])[0]  # noqa: E731
            if url.path == "/hub/gesture":
                # A plain GET fires too, for buttons that can only open an address. A web page on another site must
                # not be able to: browsers mark such a request, programs and buttons do not send the mark at all.
                if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
                    self._json({"error": "gestures are fired from this machine's own tools, not from another site"}, 403)
                elif first("name") not in gestures.names_anywhere():
                    self._json({"error": "no character has that gesture; `hub avatar gestures` lists them"}, 400)
                else:
                    self._json({"seq": fired.fire(first("name")), "name": first("name")})
            elif url.path == "/hub/gestures/poll":
                try:
                    self._json(fired.after(int(first("after") or -1), first("epoch")))
                except ValueError:
                    self._json({"error": "after must be a number"}, 400)
            elif url.path == "/hub/gestures.json":
                name = first("model")
                try:
                    self._json(gestures.known(name if name in characters.names() else None))
                except ValueError as error:
                    print(f"gestures of {name}: {error}", file=sys.stderr, flush=True)
                    self._json(gestures.known())
            elif url.path == "/hub/english.json":
                name = first("model")
                try:
                    self._json(language.table(name if name in characters.names() else None))
                except ValueError as error:
                    print(f"english of {name}: {error}", file=sys.stderr, flush=True)
                    self._json(language.table())
            elif url.path == "/hub/english.js":
                self._file(language.ADDON, "text/javascript")
            elif url.path == "/hub/gestures.js":
                self._file(gestures.ADDON, "text/javascript")
            else:
                return False
            return True

        def do_POST(self) -> None:
            if not self._gesture(urlsplit(self.path)):
                self.send_error(404)

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path == "/models/index.json":
                self._json({"models": model_list(engine)})
            elif self._gesture(url):
                pass
            elif url.path in ("/", "/index.html"):
                wanted = str(config.load_settings()["avatar"].get("language", "en"))
                self._file(engine / "index.html", "text/html", lambda page: language.with_script(gestures.with_addon(page), wanted))
            elif gestures.engine_file(url.path) in gestures.patched_files():
                file = gestures.engine_file(url.path)
                self._file(engine / file, "text/javascript", lambda text: gestures.patch(file, text)[0])
            else:
                super().do_GET()

        def translate_path(self, path: str) -> str:
            clean = posixpath.normpath(unquote(path.split("?", 1)[0].split("#", 1)[0]))
            parts = [part for part in clean.split("/") if part]
            if len(parts) >= 2 and parts[0] == "models" and characters.NAME.fullmatch(parts[1]):
                model = characters.model_dir(parts[1])
                if model.is_dir():
                    # The standard translation drops `..` and drive letters; run it with the model folder as the root.
                    self.directory = str(model)
                    try:
                        return super().translate_path("/" + "/".join(quote(part) for part in parts[2:]))
                    finally:
                        self.directory = str(engine)
            return super().translate_path(path)

        def log_message(self, format: str, *arguments) -> None:
            if len(arguments) > 1 and str(arguments[1])[:1] in "45":
                print(f"{arguments[1]} {arguments[0]}", file=sys.stderr, flush=True)

    return Handler


def serve(engine: Path, host: str, port: int, ready=None, bound: list[keys.Binding] | None = None, taken=None) -> None:
    """Serve until Ctrl+C or until the stop file appears. Raises OSError when the port is taken.

    `bound` are key bindings (`keys.bindings`): on Windows each key plays its gesture for as long as the server runs.
    """
    marker = stop_file()
    marker.unlink(missing_ok=True)
    fired = gestures.Queue()
    server = _Server((host, port), make_handler(engine, fired))
    listening = keys.start(bound or [], fired.fire, taken)

    def watch() -> None:
        while not marker.exists():
            time.sleep(0.2)
        marker.unlink(missing_ok=True)
        server.shutdown()

    threading.Thread(target=watch, daemon=True).start()
    try:
        if ready:
            ready()
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        if listening:
            listening.set()
        server.server_close()
