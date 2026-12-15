"""`hub avatar`: the camera-driven avatar as a web page for OBS."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from hub import config

from . import characters, engine, gestures, keys, rig, server


def _settings_and_engine() -> tuple[dict, Path]:
    settings = config.load_settings()
    return settings, engine.engine_dir(settings)


def _install(_: argparse.Namespace) -> int:
    _, folder = _settings_and_engine()
    try:
        engine.install(folder)
    except RuntimeError as error:
        print(f"the avatar engine was not installed: {error}", file=sys.stderr)
        return 1
    print(f"Keshin2D-Unlimited at commit {engine.COMMIT[:7]} is in {folder}")
    return 0


def _character(settings: dict, asked: str | None) -> str | None:
    """The character to show: the one asked for, the one in the settings, or the only one there is."""
    known = characters.names()
    name = asked or str(settings["avatar"].get("character", "")).strip()
    if not name and len(known) == 1:
        name = known[0]
    if not name:
        print("no character is chosen: set `character` under [avatar] in data/config.toml, or pass --character"
              f" (characters here: {', '.join(known) or 'none; add one with `hub avatar add`'})", file=sys.stderr)  # fmt: skip
        return None
    if name not in known:
        print(f"there is no character {name!r} in the data folder (characters here: {', '.join(known) or 'none'})", file=sys.stderr)
        return None
    return name


def _characters(_: argparse.Namespace) -> int:
    settings = config.load_settings()
    chosen = str(settings["avatar"].get("character", "")).strip()
    known = characters.names()
    if not known:
        print("no characters yet; add a built model with `hub avatar add <name> <model folder>`")
        return 0
    broken = 0
    for name in known:
        try:
            views = ", ".join(["default", *characters.options(name).get("views", {})])
        except ValueError as error:
            broken += 1
            print(f"{name}: {error}", file=sys.stderr)
            continue
        print(f"{name}{'  (chosen)' if name == chosen else ''}  views: {views}")
    return 1 if broken else 0


def _add(args: argparse.Namespace) -> int:
    try:
        target = characters.add(args.name, Path(args.model_folder).expanduser(), replace=args.replace)
    except (ValueError, OSError) as error:
        print(f"not added: {error}", file=sys.stderr)
        return 1
    print(f"character {args.name} is in {target}")
    return 0


def _rig(args: argparse.Namespace) -> int:
    folder = Path(args.engine).expanduser() if args.engine else _settings_and_engine()[1]
    work = Path(args.work).expanduser() if args.work else None
    try:
        if args.action == "save":
            done = rig.save(args.name, folder, work)
        else:
            done = rig.restore(args.name, folder, work, replace=args.replace)
    except (ValueError, OSError) as error:
        print(f"not {args.action}d: {error}", file=sys.stderr)
        return 1
    for path in done:
        print(f"{args.action}d: {path}")
    return 0


def _gestures(args: argparse.Namespace) -> int:
    settings = config.load_settings()
    name = _character(settings, args.character) if characters.names() else None
    try:
        found = gestures.known(name)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    for gesture, definition in found.items():
        own = "" if gesture in gestures.BUILTIN and definition == gestures.BUILTIN[gesture] else f"  (from {name}'s character.toml)"
        print(f"{gesture}  {definition['seconds']:g} s  {definition['about']}{own}")
    folder = engine.engine_dir(settings)
    if engine.installed(folder):
        fitted, total = gestures.engine_fit(folder)
        print(f"engine: {fitted} of {total} hook points found" + ("" if fitted == total else "; this engine copy differs from the fixed commit, so some gestures do nothing"))
    return 0


def _keys(_: argparse.Namespace) -> int:
    try:
        bound = keys.bindings(config.load_settings())
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    if not bound:
        print('no keys are bound; add them under [avatar.keys] in data/config.toml, for example "ctrl+alt+w" = "wave"')
        return 0
    playable = gestures.names_anywhere()
    for text, _, _, gesture in bound:
        print(f"{text}  {gesture}" + ("" if gesture in playable else "  (no character has this gesture)"))
    if sys.platform != "win32":
        print("global hotkeys need Windows; on this system the keys are not taken")
    return 0


def _gesture(args: argparse.Namespace) -> int:
    settings = config.load_settings()
    host, port = str(settings["avatar"]["host"]), int(settings["avatar"]["port"])
    name = _character(settings, args.character) if characters.names() else None
    try:
        found = gestures.known(name)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    if args.name not in found:
        print(f"there is no gesture {args.name!r} (gestures: {', '.join(found)})", file=sys.stderr)
        return 1
    try:
        gestures.fire({"": "127.0.0.1", "0.0.0.0": "127.0.0.1"}.get(host, host), port, args.name)
    except OSError as error:
        print(f"the gesture was not sent; is `hub avatar serve` running? ({error})", file=sys.stderr)
        return 1
    print(f"gesture {args.name} sent to the avatar pages on {host}:{port}")
    return 0


def _url(args: argparse.Namespace) -> int:
    settings = config.load_settings()
    name = _character(settings, args.character)
    if name is None:
        return 1
    try:
        print(characters.page_url(settings, name, view=args.view, mode=args.mode, background=args.background))
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


def _serve(_: argparse.Namespace) -> int:
    settings, folder = _settings_and_engine()
    if not engine.installed(folder):
        print(f"the avatar engine is not in {folder}; run `hub avatar install`", file=sys.stderr)
        return 1
    host, port = str(settings["avatar"]["host"]), int(settings["avatar"]["port"])
    try:
        bound = keys.bindings(settings)
    except ValueError as error:
        print(f"the key bindings in the settings are wrong: {error}", file=sys.stderr)
        return 1

    def ready() -> None:
        print(f"avatar page server listens on http://{host}:{port}/ (stop: Ctrl+C or `hub avatar stop`)", flush=True)
        for name in characters.names():
            try:
                print(f"{name}: {characters.page_url(settings, name)}", flush=True)
            except ValueError as error:
                print(f"{name}: {error}", flush=True)
        if bound and sys.platform != "win32":
            print("keys: global hotkeys need Windows; here a gesture is played by `hub avatar gesture <name>`", flush=True)

    def taken(got: list[str], refused: list[str]) -> None:
        print(f"keys: {', '.join(got) or 'none'}", flush=True)
        if refused and not keys.has_desktop():
            print("no keys were taken: this process is not in a desktop session (started over SSH, or by a task that runs in the background?). "
                  "Start `hub avatar serve` in the session you sit in.", file=sys.stderr, flush=True)  # fmt: skip
        elif refused:
            print(f"keys another program already holds, not taken: {', '.join(refused)}", file=sys.stderr, flush=True)

    try:
        server.serve(folder, host, port, ready, bound, taken)
    except OSError as error:
        print(f"could not listen on {host}:{port} ({error}); is the avatar server already running?", file=sys.stderr)
        return 1
    print("avatar page server stopped", flush=True)
    return 0


def _stop(_: argparse.Namespace) -> int:
    settings = config.load_settings()
    host, port = str(settings["avatar"]["host"]), int(settings["avatar"]["port"])
    if not server.answers(host, port):
        print(f"nothing listens on {host}:{port}; nothing to stop")
        return 0
    marker = server.stop_file()
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("stop\n", encoding="utf-8")
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if not server.answers(host, port):
            print("avatar page server stopped")
            return 0
        time.sleep(0.2)
    marker.unlink(missing_ok=True)
    print(f"{host}:{port} still answers after 10 seconds; whatever listens there was not started by `hub avatar serve`", file=sys.stderr)
    return 1


def register(commands: argparse._SubParsersAction) -> None:
    avatar = commands.add_parser("avatar", help="the camera-driven avatar page for OBS").add_subparsers(dest="action", required=True)
    avatar.add_parser("install", help="fetch the avatar engine into data/cache/keshin2d").set_defaults(run=_install)
    avatar.add_parser("characters", help="list the characters in the data folder").set_defaults(run=_characters)
    add = avatar.add_parser("add", help="copy a built model into the data folder as a character")
    add.add_argument("name")
    add.add_argument("model_folder", help="the folder that holds model.json")
    add.add_argument("--replace", action="store_true", help="overwrite the character's model")
    add.set_defaults(run=_add)
    for action, text in (("save", "copy a rig (model, build settings, work folder) from the engine into the character's folder"),
                         ("restore", "copy a saved rig back into the engine, to fix or rebuild it")):  # fmt: skip
        keep = avatar.add_parser(action, help=text)
        keep.add_argument("name")
        keep.add_argument("--engine", help="the engine folder the character was built in (default: the engine from the settings)")
        keep.add_argument("--work", help="the character's work folder (default: the engine's own place for it)")
        if action == "restore":
            keep.add_argument("--replace", action="store_true", help="overwrite what is in the engine")
        keep.set_defaults(run=_rig)
    listed = avatar.add_parser("gestures", help="list the gestures the character can play")
    listed.add_argument("--character")
    listed.set_defaults(run=_gestures)
    avatar.add_parser("keys", help="list the keys that play gestures while the server runs").set_defaults(run=_keys)
    gesture = avatar.add_parser("gesture", help="play a gesture on every open avatar page")
    gesture.add_argument("name")
    gesture.add_argument("--character")
    gesture.set_defaults(run=_gesture)
    url = avatar.add_parser("url", help="print the page address for an OBS browser source")
    url.add_argument("--character")
    url.add_argument("--view", help="a view from the character's character.toml, or `default`")
    url.add_argument("--mode", choices=characters.MODES)
    url.add_argument("--background", choices=characters.BACKGROUNDS)
    url.set_defaults(run=_url)
    avatar.add_parser("serve", help="serve the avatar page until Ctrl+C or `hub avatar stop`").set_defaults(run=_serve)
    avatar.add_parser("stop", help="stop a running avatar page server").set_defaults(run=_stop)
