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
from urllib.parse import quote, unquote

from hub import paths

from . import characters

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


def make_handler(engine: Path) -> type[http.server.SimpleHTTPRequestHandler]:
    class Handler(http.server.SimpleHTTPRequestHandler):
        extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **_TYPES}

        def __init__(self, *arguments, **options):
            super().__init__(*arguments, directory=str(engine), **options)

        def end_headers(self) -> None:
            # The engine's scripts and a rebuilt model must never come from the browser's cache.
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def do_GET(self) -> None:
            if self.path.split("?", 1)[0] == "/models/index.json":
                body = json.dumps({"models": model_list(engine)}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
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


def serve(engine: Path, host: str, port: int, ready=None) -> None:
    """Serve until Ctrl+C or until the stop file appears. Raises OSError when the port is taken."""
    marker = stop_file()
    marker.unlink(missing_ok=True)
    server = _Server((host, port), make_handler(engine))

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
        server.server_close()
