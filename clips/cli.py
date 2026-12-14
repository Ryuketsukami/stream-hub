"""`hub clips ...`: the steps from a recording to rendered clips. See clips/README.md."""
from __future__ import annotations

import argparse
import sys
from typing import Any, Callable

from hub import session as sessions
from hub.session import Session

from . import brief, cutlist, media, propose, render, settings, signals, transcribe
from .cutlist import Clip

Action = Callable[[Session, dict[str, Any], argparse.Namespace], int]


def _command(action: Action) -> Callable[[argparse.Namespace], int]:
    """Wrap a step: find the session, load the settings, and turn expected failures into one clear message."""
    def run(args: argparse.Namespace) -> int:
        try:
            current = sessions.load(args.session) if args.session else sessions.latest()
            if current is None:
                print("no session yet; start one with `hub session new <title>`", file=sys.stderr)
                return 1
            return action(current, settings.load(), args)
        except (media.MediaError, cutlist.CutlistError, FileNotFoundError, ValueError) as problem:
            print(problem, file=sys.stderr)
            return 1
    return run


def _checked(session: Session) -> list[Clip]:
    """The cut list, or CutlistError with every rule it breaks."""
    clips = cutlist.load(session)
    errors = cutlist.validate(clips, media.duration(media.program(session)), media.can_stack(session))
    if errors:
        raise cutlist.CutlistError(errors)
    return clips


def _transcribe(session: Session, config: dict[str, Any], _: argparse.Namespace) -> int:
    transcript = transcribe.transcribe(session, config)
    count = len(transcribe.words(transcript))
    print(f"{transcribe.TRANSCRIPT}: {count} words, model {transcript['model']} on {transcript['device']}")
    return 0


def _signals(session: Session, config: dict[str, Any], _: argparse.Namespace) -> int:
    found = signals.build(session, config)
    if not found["has_transcript"]:
        print("no transcript yet, so words per second is 0 everywhere; run `hub clips transcribe` first", file=sys.stderr)
    best = ", ".join(f"{found['windows'][index]['start']}s" for index in found["top"][:5])
    print(f"{signals.SIGNALS}: {len(found['windows'])} windows, best at {best}")
    return 0


def _inputs(session: Session) -> tuple[dict[str, Any], dict[str, Any]]:
    found, transcript = signals.load(session), transcribe.load(session)
    if transcript is None:
        raise FileNotFoundError(f"no {transcribe.TRANSCRIPT} in {session.folder}; run `hub clips transcribe` first")
    if found is None or not found["has_transcript"]:
        raise FileNotFoundError(f"no {signals.SIGNALS} made with the transcript in {session.folder}; run `hub clips signals`")
    return found, transcript


def _brief(session: Session, config: dict[str, Any], _: argparse.Namespace) -> int:
    print(brief.write(session, *_inputs(session), config))
    return 0


def _propose(session: Session, config: dict[str, Any], args: argparse.Namespace) -> int:
    if not args.auto:
        print(
            f"an agent editor writes {cutlist.CUTLIST} from the brief (`hub clips brief`). "
            "To propose without an agent, run `hub clips propose --auto`",
            file=sys.stderr,
        )
        return 1
    if (session.folder / cutlist.CUTLIST).exists() and not args.replace:
        print(f"{cutlist.CUTLIST} is already there; add --replace to overwrite it and lose its approvals", file=sys.stderr)
        return 1
    clips = propose.propose(session, *_inputs(session), config)
    cutlist.save(session, clips)
    print(f"{cutlist.CUTLIST}: {len(clips)} proposed")
    return _list(session, config, args)


def _list(session: Session, config: dict[str, Any], _: argparse.Namespace) -> int:
    clips = cutlist.load(session)
    for clip in clips:
        print(f"{clip.id}  {clip.kind}  {clip.layout}  {clip.status}  {clip.start:.1f}-{clip.end:.1f} ({clip.seconds:.1f} s)  {clip.title}")
    if cutlist.needs_approval(session.id, config):
        print(f"this is one of the first {config['approve_first_streams']} streams: approve clips before they are rendered and posted")
    else:
        print("proposed clips count as approved for this stream")
    errors = cutlist.validate(clips, media.duration(media.program(session)), media.can_stack(session))
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


def _approve(session: Session, _: dict[str, Any], args: argparse.Namespace) -> int:
    if bool(args.ids) == args.all:
        print("name the clips to approve, or pass --all", file=sys.stderr)
        return 1
    _checked(session)
    changed = cutlist.approve_all(session) if args.all else cutlist.approve(session, args.ids)
    print(f"approved: {', '.join(clip.id for clip in changed) or 'nothing new'}")
    return 0


def _reject(session: Session, _: dict[str, Any], args: argparse.Namespace) -> int:
    changed = cutlist.reject(session, args.ids)
    print(f"rejected: {', '.join(clip.id for clip in changed) or 'nothing new'}")
    return 0


def _render(session: Session, config: dict[str, Any], args: argparse.Namespace) -> int:
    if args.ids and args.all:
        print("name the clips to render, or pass --all, not both", file=sys.stderr)
        return 1
    clips = _checked(session)
    approval = cutlist.needs_approval(session.id, config)
    if args.ids:
        by_id = {clip.id: clip for clip in clips}
        unknown = [clip_id for clip_id in args.ids if clip_id not in by_id]
        if unknown:
            raise cutlist.CutlistError([f"no clip {', '.join(map(repr, unknown))} in the cut list; it has: {', '.join(by_id)}"])
        chosen = [by_id[clip_id] for clip_id in args.ids]
        blocked = [clip for clip in chosen if clip.status != "rendered" and not cutlist.may_render(clip, approval)]
        if blocked:
            states = ", ".join(f"{clip.id} is {clip.status}" for clip in blocked)
            raise cutlist.CutlistError([f"only approved clips are rendered: {states}. Run `hub clips approve <id>` first"])
    else:
        chosen = [clip for clip in clips if cutlist.may_render(clip, approval)]
    if not chosen:
        waiting = [clip.id for clip in clips if clip.status == "proposed"]
        if waiting:
            print(f"nothing to render: {', '.join(waiting)} wait for `hub clips approve`", file=sys.stderr)
        else:
            print("nothing to render: no approved clips left")
        return 1 if waiting else 0
    for clip in chosen:
        path = render.render(session, clip, config)
        clip.status = "rendered"
        cutlist.save(session, clips)
        print(path)
    return 0


def register(commands: argparse._SubParsersAction) -> None:
    clips = commands.add_parser("clips", help="turn a session's recording into shorts and long videos")
    steps = clips.add_subparsers(dest="action", required=True)

    def step(name: str, action: Action, help: str) -> argparse.ArgumentParser:
        parser = steps.add_parser(name, help=help)
        parser.add_argument("--session", help="session id; the latest session when left out")
        parser.set_defaults(run=_command(action))
        return parser

    step("transcribe", _transcribe, "speech to text with word times")
    step("signals", _signals, "score the stream in 10-second windows")
    step("brief", _brief, "write the brief for the agent editor")
    proposer = step("propose", _propose, "write a cut list without an agent")
    proposer.add_argument("--auto", action="store_true", help="propose from the top windows")
    proposer.add_argument("--replace", action="store_true", help="overwrite an existing cut list")
    step("list", _list, "show the cut list and check it")
    approver = step("approve", _approve, "approve clips")
    approver.add_argument("ids", nargs="*", metavar="id")
    approver.add_argument("--all", action="store_true", help="every clip that is still proposed")
    step("reject", _reject, "reject clips").add_argument("ids", nargs="+", metavar="id")
    renderer = step("render", _render, "render approved clips")
    renderer.add_argument("ids", nargs="*", metavar="id")
    renderer.add_argument("--all", action="store_true", help="every approved clip (the default)")
