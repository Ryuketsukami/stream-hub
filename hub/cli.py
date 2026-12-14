"""The `hub` command. Each project adds its own sub-commands through a `cli.register` function."""
from __future__ import annotations

import argparse
import importlib
import shutil
import sys

from . import config, doctor, paths, session

PROJECTS = ("avatar", "live", "alerts", "clips", "publish")


def _data_init(_: argparse.Namespace) -> int:
    data = paths.data_dir()
    data.mkdir(parents=True, exist_ok=True)
    for name in paths.DATA_LAYOUT:
        (data / name).mkdir(exist_ok=True)
    for source in paths.example_dir().rglob("*"):
        if source.is_dir():
            continue
        relative = source.relative_to(paths.example_dir())
        target = data / (relative.parent / relative.name.removesuffix(".example"))
        if relative.name == "README.md" or target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        print(f"created {target}")
    print(f"data folder ready: {data}")
    return 0


def _data_path(_: argparse.Namespace) -> int:
    print(paths.data_dir())
    return 0


def _session_new(args: argparse.Namespace) -> int:
    settings = config.load_settings()
    made = session.new(args.title, settings["stream"]["platforms"])
    print(made.id)
    return 0


def _session_list(_: argparse.Namespace) -> int:
    ids = session.all_ids()
    if not ids:
        print("no session yet; start one with `hub session new <title>`", file=sys.stderr)
    for session_id in ids:
        print(session_id)
    return 0


def _session_mark(args: argparse.Namespace) -> int:
    current = session.load(args.session) if args.session else session.latest()
    if current is None:
        print("no session yet; start one with `hub session new <title>`", file=sys.stderr)
        return 1
    current.append("markers", {"note": args.note, "source": "cli"})
    print(f"marked in {current.id}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hub", description="Run a stream from avatar to posted clips.")
    commands = parser.add_subparsers(dest="command", required=True)

    data = commands.add_parser("data", help="the personal data folder").add_subparsers(dest="action", required=True)
    data.add_parser("init", help="create the data folder from data.example").set_defaults(run=_data_init)
    data.add_parser("path", help="print where the data folder is").set_defaults(run=_data_path)

    commands.add_parser("doctor", help="check that this machine is ready").set_defaults(run=doctor.run)

    sessions = commands.add_parser("session", help="stream records").add_subparsers(dest="action", required=True)
    new = sessions.add_parser("new", help="start a session record")
    new.add_argument("title")
    new.set_defaults(run=_session_new)
    sessions.add_parser("list", help="list sessions").set_defaults(run=_session_list)
    mark = sessions.add_parser("mark", help="mark a moment in the latest session")
    mark.add_argument("note", nargs="?", default="")
    mark.add_argument("--session")
    mark.set_defaults(run=_session_mark)

    for name in PROJECTS:
        try:
            module = importlib.import_module(f"{name}.cli")
        except ModuleNotFoundError as missing:
            if missing.name not in (name, f"{name}.cli"):
                # The project exists but one of its libraries is not installed. Say so when it is used.
                stub = commands.add_parser(name, help=f"needs: uv sync --extra {name}")
                stub.set_defaults(run=lambda _, n=name, m=missing: _needs_extra(n, m))
            continue
        module.register(commands)
    return parser


def _needs_extra(name: str, missing: ModuleNotFoundError) -> int:
    print(f"`hub {name}` needs a library that is not installed ({missing.name}). Run: uv sync --extra {name}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
