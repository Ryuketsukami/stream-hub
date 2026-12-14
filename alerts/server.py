"""The alerts server: the overlay page for OBS, the dev panel, and the small API behind them.

It listens on this PC only. Every client gets the whole state over the WebSocket after each change;
the overlay shows `current` and reports `done` with its key so the queue moves on.
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

from aiohttp import WSMsgType, web

from hub import session

from . import model, rules as rules_module, tts
from .queue import AlertQueue, Entry
from .settings import LOCAL_HOST, AlertSettings

log = logging.getLogger(__name__)

WEB = Path(__file__).with_name("web")
MAX_BODY_BYTES = 16 * 1024
MAX_SOCKET_MESSAGE_BYTES = 1024
# How long past its expected end an alert may run before the server moves on without the overlay.
FINISH_GRACE_SECONDS = 4.0
# For the timeout when the browser speaks and there is no audio file to measure.
BROWSER_CHARS_PER_SECOND = 10
CONTROLS = ("skip", "clear", "pause", "resume", "stop")
ROLES = ("overlay", "preview", "panel")
LOCAL_NAMES = ("127.0.0.1", "localhost")
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'self'; require-trusted-types-for 'script'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-cache",
}


class Refused(Exception):
    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


class AlertServer:
    def __init__(
        self,
        settings: AlertSettings,
        engine: tts.Engine | None = None,
        finish_grace: float = FINISH_GRACE_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.settings = settings
        self.engine, self.engine_note = (engine, "Set by the caller.") if engine else tts.pick(settings.tts_engine)
        self.finish_grace = finish_grace
        self.clock = clock
        self.queue = AlertQueue(prefix=f"{uuid.uuid4().hex[:8]}-")
        self.rules_error = ""
        self._rules: rules_module.Rules | None = None
        self._rules_stamp: tuple[int, int] | None | str = "never read"
        self._clients: dict[web.WebSocketResponse, str] = {}
        self._audio: dict[str, Path | None] = {}  # entry key -> the file an engine made, or None
        self._audio_dir = Path()
        self._spoken: list[rules_module.Alert] = []  # alerts read aloud within the cooldown, oldest first
        self._advancing = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()

    def app(self) -> web.Application:
        app = web.Application(client_max_size=MAX_BODY_BYTES, middlewares=[self._guard])
        app.add_routes(
            [
                web.get("/", self._home),
                web.get("/overlay", self._page("overlay.html")),
                web.get("/dev", self._page("dev.html")),
                web.static("/static", WEB),
                web.get("/api/state", self._get_state),
                web.post("/api/donations", self._post_donation),
                web.post("/api/control", self._post_control),
                web.get("/ws", self._socket),
                web.get("/audio/{key}.wav", self._get_audio),
            ]
        )
        app.cleanup_ctx.append(self._audio_folder)
        app.on_shutdown.append(self._close)
        return app

    async def _audio_folder(self, _: web.Application) -> AsyncIterator[None]:
        self._audio_dir = Path(tempfile.mkdtemp(prefix="hub-alerts-"))
        yield
        shutil.rmtree(self._audio_dir, ignore_errors=True)

    # The rules are read again when the file changes, so an edit shows on the next donation.
    def rules(self) -> rules_module.Rules:
        path = rules_module.personal_path()
        try:
            stat = path.stat()
            stamp: tuple[int, int] | None = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            stamp = None
        if stamp != self._rules_stamp:
            self._rules_stamp = stamp
            try:
                self._rules = rules_module.load()
                self.rules_error = ""
            except (ValueError, OSError) as error:
                self.rules_error = str(error)
        if self._rules is None:
            self._rules = rules_module.default()
        return self._rules

    def accept(self, donation: model.Donation) -> Entry:
        rules, now = self.rules(), self.clock()
        self._spoken = [earlier for earlier in self._spoken if now - earlier.at < rules.cooldown_seconds]
        alert = rules_module.decide(donation, rules, now, self._spoken, self.settings)
        if alert.speak:
            self._spoken.append(alert)
        entry = self.queue.add(alert)
        self._soon(self._refresh())
        self._log_to_session(entry)
        return entry

    def control(self, action: str) -> None:
        if action == "skip":
            self.queue.skip()
        elif action == "clear":
            self.queue.clear()
        elif action == "pause":
            self.queue.pause()
        elif action == "resume":
            self.queue.resume()
        elif action == "stop":
            # Ends `hub alerts serve` from another terminal. The answer goes out before the server closes.
            asyncio.get_running_loop().call_later(0.2, _stop_serving)
            return
        else:
            raise Refused(400, f"action is {action!r}; expected one of {', '.join(CONTROLS)}")
        self._soon(self._refresh())

    def state(self) -> dict[str, Any]:
        rules = self.rules()
        latest = _open_session()
        return {
            "type": "state",
            "paused": self.queue.paused,
            "current": self._entry_json(self.queue.current) if self.queue.current else None,
            "waiting": [self._entry_json(entry) for entry in self.queue.waiting],
            "history": [self._entry_json(entry) for entry in reversed(self.queue.history)],
            "overlays": sum(role == "overlay" for role in self._clients.values()),
            "engine": {"setting": self.settings.tts_engine, "active": self.engine.name, "note": self.engine_note},
            "rules": rules.to_dict(),
            "rules_file": {
                "path": str(rules_module.personal_path()),
                "exists": self._rules_stamp is not None,
                "default": str(rules_module.DEFAULT_RULES),
                "error": self.rules_error,
            },
            "session": latest.id if latest else None,
            "platform_kinds": model.PLATFORM_KINDS,
            "unit_kinds": model.UNIT_KINDS,
        }

    def _entry_json(self, entry: Entry) -> dict[str, Any]:
        audio = self._audio.get(entry.key)
        return {"key": entry.key, "state": entry.state, "audio": f"/audio/{entry.key}.wav" if audio else None, **entry.alert.to_dict()}

    def _log_to_session(self, entry: Entry) -> None:
        latest = _open_session()
        if latest is None:
            return
        alert = entry.alert
        record = {"type": "donation", **alert.donation.to_dict(), "value_usd": alert.value_usd, "tier": alert.tier.name, "spoken": alert.speak}
        try:
            latest.append("events", record)
        except (OSError, ValueError, TypeError) as error:  # the log must never cost an alert
            log.warning("could not write the donation to the session log: %s", error)

    def _soon(self, work: Awaitable[None]) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _refresh(self) -> None:
        """Tell every client what changed, then start the next alert if one may start."""
        await self._broadcast()
        async with self._advancing:
            started = False
            while (entry := self.queue.next_up()) is not None:
                if entry.alert.speak and entry.key not in self._audio:
                    # Audio is made before the alert starts, so the overlay gets both together.
                    self._audio[entry.key] = await self._synthesize(entry)
                    continue  # the queue may have changed while the engine worked
                self.queue.start_next()
                asyncio.get_running_loop().call_later(self._timeout_for(entry), self._timed_out, entry.key)
                started = True
                break
            self._drop_old_audio()
        if started:
            await self._broadcast()

    async def _synthesize(self, entry: Entry) -> Path | None:
        out_path = self._audio_dir / f"{entry.key}.wav"
        alert = entry.alert
        try:
            made = await asyncio.get_running_loop().run_in_executor(None, self.engine.synthesize, alert.spoken_text, alert.voice, out_path)
        except Exception as error:  # an engine must never stop the queue
            log.warning("speech engine %s failed: %s", self.engine.name, error)
            made = False
        return out_path if made else None

    def _timeout_for(self, entry: Entry) -> float:
        alert = entry.alert
        speech = 0.0
        if alert.speak:
            audio = self._audio.get(entry.key)
            measured = tts.wav_seconds(audio) if audio else None
            speech = measured if measured is not None else len(alert.spoken_text) / BROWSER_CHARS_PER_SECOND
        return max(alert.tier.seconds, speech) + self.finish_grace

    def _timed_out(self, key: str) -> None:
        if self.queue.finish(key, "timeout"):
            self._soon(self._refresh())

    def _drop_old_audio(self) -> None:
        live = {entry.key for entry in self.queue.waiting}
        if self.queue.current:
            live.add(self.queue.current.key)
        for key in [key for key in self._audio if key not in live]:
            path = self._audio.pop(key)
            try:
                if path:
                    path.unlink(missing_ok=True)
            except OSError:
                pass  # Windows keeps a file that is still being read; the folder goes when the server stops

    async def _broadcast(self) -> None:
        state = self.state()
        for client in list(self._clients):
            try:
                await client.send_json(state)
            except (ConnectionError, RuntimeError):
                pass  # the client is closing; its own handler removes it

    async def _close(self, _: web.Application) -> None:
        for client in list(self._clients):
            await client.close()
        for task in list(self._tasks):
            task.cancel()

    @web.middleware
    async def _guard(self, request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> web.StreamResponse:
        """Answer only pages on this PC. Another website must not be able to post donations or read them."""
        try:
            host = request.host.rsplit(":", 1)[0]
            if host not in LOCAL_NAMES:
                raise Refused(403, f"host is {request.host!r}; this server answers on {LOCAL_HOST} only")
            origin = request.headers.get("Origin")
            if origin is not None and origin != f"{request.scheme}://{request.host}":
                raise Refused(403, f"origin {origin!r} is another site; only this server's own pages may call it")
            response = await handler(request)
        except Refused as refused:
            response = web.json_response({"error": refused.reason}, status=refused.status)
        if not response.prepared:
            response.headers.update(SECURITY_HEADERS)
        return response

    async def _home(self, _: web.Request) -> web.StreamResponse:
        raise web.HTTPFound("/dev")

    def _page(self, name: str) -> Callable[[web.Request], Awaitable[web.StreamResponse]]:
        async def page(_: web.Request) -> web.StreamResponse:
            return web.FileResponse(WEB / name)

        return page

    async def _get_state(self, _: web.Request) -> web.StreamResponse:
        return web.json_response(self.state())

    async def _post_donation(self, request: web.Request) -> web.StreamResponse:
        body = await _json_body(request)
        try:
            donation = model.from_dict(body)
        except model.DonationError as error:
            raise Refused(400, str(error)) from error
        entry = self.accept(donation)
        return web.json_response({"accepted": True, **self._entry_json(entry)})

    async def _post_control(self, request: web.Request) -> web.StreamResponse:
        body = await _json_body(request)
        if not isinstance(body, dict) or not isinstance(body.get("action"), str):
            raise Refused(400, f'expected an object such as {{"action": "skip"}}; the actions are {", ".join(CONTROLS)}')
        self.control(body["action"])
        return web.json_response({"done": body["action"], "paused": self.queue.paused})

    async def _get_audio(self, request: web.Request) -> web.StreamResponse:
        path = self._audio.get(request.match_info["key"])
        if not path or not path.exists():
            raise Refused(404, "no audio for that alert")
        return web.FileResponse(path)

    async def _socket(self, request: web.Request) -> web.StreamResponse:
        role = request.query.get("role", "panel")
        if role not in ROLES:
            raise Refused(400, f"role is {role!r}; expected one of {', '.join(ROLES)}")
        client = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_SOCKET_MESSAGE_BYTES)
        await client.prepare(request)
        self._clients[client] = role
        try:
            await self._broadcast()
            async for message in client:
                if message.type == WSMsgType.TEXT:
                    self._heard(role, message.data)
        finally:
            del self._clients[client]
            await self._broadcast()
        return client

    def _heard(self, role: str, text: str) -> None:
        try:
            report = json.loads(text)
        except ValueError:
            return
        if not isinstance(report, dict) or report.get("type") != "done" or not isinstance(report.get("key"), str):
            return
        # The page OBS shows decides when an alert is over. A preview decides only when OBS is not connected.
        overlays = [r for r in self._clients.values() if r == "overlay"]
        if role == "overlay" or (role == "preview" and not overlays):
            if self.queue.finish(report["key"]):
                self._soon(self._refresh())


def _open_session() -> session.Session | None:
    """The latest session, unless it has ended or cannot be read."""
    try:
        latest = session.latest()
    except (OSError, ValueError, TypeError) as error:
        log.warning("could not read the latest session: %s", error)
        return None
    return latest if latest is not None and latest.ended_at is None else None


async def _json_body(request: web.Request) -> Any:
    if request.content_type != "application/json":
        raise Refused(415, f"content type is {request.content_type!r}; send application/json")
    try:
        raw = await request.read()
    except web.HTTPRequestEntityTooLarge as error:
        raise Refused(413, f"the body is larger than the limit of {MAX_BODY_BYTES} bytes") from error
    try:
        return json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise Refused(400, f"the body is not valid JSON: {error}") from error


def _stop_serving() -> None:
    raise web.GracefulExit()


def run(settings: AlertSettings) -> None:
    server = AlertServer(settings)
    address = f"http://{LOCAL_HOST}:{settings.port}"
    started = (
        f"alerts server on {address}\n"
        f"  dev panel:  {address}/dev\n"
        f"  overlay:    {address}/overlay   (add this to OBS as a browser source, 1920x1080)\n"
        f"  speech:     {server.engine_note}\n"
        "stop with Ctrl+C, or `hub alerts stop` from another terminal"
    )
    # aiohttp calls `print` once the port is open, so nothing claims to run before it does.
    web.run_app(server.app(), host=LOCAL_HOST, port=settings.port, print=lambda *_: print(started, flush=True))
