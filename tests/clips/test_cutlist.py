from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from clips import cutlist
from clips.cutlist import Clip
from hub import session as sessions


def clip(**changes) -> Clip:
    base = dict(id="a", kind="short", start=10.0, end=40.0, title="The robot throws coins", layout="pad")
    return Clip(**{**base, **changes})


def test_a_correct_cut_list_has_no_errors():
    clips = [clip(), clip(id="b", layout="stack"), clip(id="c", kind="long", layout="full", start=0, end=200)]
    errors = cutlist.validate(clips, duration=600)
    assert errors == [], f"a correct cut list was refused: {errors}"


# Each case breaks exactly one rule. `expected` is the part of the message that names the rule.
BROKEN = [
    ("end before start", dict(start=40.0, end=10.0), 600, True, "end 10.0 is not after start 40.0"),
    ("end equal to start", dict(start=10.0, end=10.0), 600, True, "end 10.0 is not after start 10.0"),
    ("starts before the recording", dict(start=-1.0, end=20.0), 600, True, "-1.0 to 20.0 is outside the recording"),
    ("ends after the recording", dict(start=580.0, end=600.2), 600, True, "580.0 to 600.2 is outside the recording, which runs from 0 to 600.00"),
    ("short over 180 s", dict(start=0.0, end=180.5), 600, True, "a short is at most 180 seconds, this one is 180.5"),
    ("long under 180 s", dict(kind="long", layout="full", start=0.0, end=179.5), 600, True, "a long is at least 180 seconds, this one is 179.5 and the recording is 600.0"),
    ("long under 180 s, recording exactly 180 s", dict(kind="long", layout="full", start=0.0, end=100.0), 180, True, "a long is at least 180 seconds"),
    ("unknown kind", dict(kind="medium"), 600, True, "kind 'medium' is not one of short, long"),
    ("unknown layout", dict(layout="split"), 600, True, "layout 'split' does not fit a short; use stack or pad"),
    ("full on a short", dict(layout="full"), 600, True, "layout 'full' does not fit a short"),
    ("stack on a long", dict(kind="long", layout="stack", start=0.0, end=300.0), 600, True, "layout 'stack' does not fit a long; use full"),
    ("stack without the separate recordings", dict(layout="stack"), 600, False, "needs avatar.mp4 and screen.mp4"),
    ("unknown status", dict(status="posted"), 600, True, "status 'posted' is not one of proposed, approved, rejected, rendered"),
    ("id that is not a file name", dict(id="../evil"), 600, True, "may only use letters, digits, - and _"),
    ("empty title", dict(title="  "), 600, True, "the title is empty"),
]


@pytest.mark.parametrize("label, changes, duration, can_stack, expected", BROKEN, ids=[case[0] for case in BROKEN])
def test_each_rule_gives_its_own_error(label, changes, duration, can_stack, expected):
    errors = cutlist.validate([clip(**changes)], duration=duration, can_stack=can_stack)
    assert len(errors) == 1, f"{label}: expected exactly one error, got {len(errors)}: {errors}"
    assert expected in errors[0], f"{label}: the error does not name the rule. Expected {expected!r} in {errors[0]!r}"
    assert repr(changes.get("id", "a")) in errors[0], f"{label}: the error does not name the clip: {errors[0]!r}"


def test_duplicate_ids_are_reported_once_with_the_count():
    errors = cutlist.validate([clip(), clip(start=50, end=60), clip(id="b")], duration=600)
    assert errors == ["clip id 'a' is used 2 times; every id must be unique"], f"got {errors}"


LIMITS = [
    ("a short of exactly 180 s", dict(start=0.0, end=180.0), 600),
    ("a long of exactly 180 s", dict(kind="long", layout="full", start=0.0, end=180.0), 600),
    ("a short long video when the recording is under 180 s", dict(kind="long", layout="full", start=0.0, end=28.0), 28.13),
    ("a clip that ends with the recording", dict(start=570.0, end=600.0), 600),
    ("a clip that ends a rounding error after the recording", dict(start=570.0, end=600.04), 600),
    ("a clip that starts at zero", dict(start=0.0, end=30.0), 600),
]


@pytest.mark.parametrize("label, changes, duration", LIMITS, ids=[case[0] for case in LIMITS])
def test_the_limits_themselves_are_allowed(label, changes, duration):
    errors = cutlist.validate([clip(**changes)], duration=duration)
    assert errors == [], f"{label} must be allowed, got {errors}"


def test_every_problem_of_a_bad_list_is_reported_together():
    bad = [clip(id="x", start=30, end=20), clip(id="y", kind="long", layout="pad", start=0, end=50), clip(id="x")]
    errors = cutlist.validate(bad, duration=600)
    text = "\n".join(errors)
    for expected in ("'x' is used 2 times", "end 20 is not after start 30", "layout 'pad' does not fit a long", "a long is at least 180"):
        assert expected in text, f"missing {expected!r} in:\n{text}"


SHAPES = [
    ("not a list", {"clips": []}, "the cut list must be a JSON list of clips, got dict"),
    ("a clip that is not an object", ["short-01"], "clip number 1: must be a JSON object, got str"),
    ("missing fields", [{"id": "a", "kind": "short"}], "clip 'a': missing start, end, title, layout"),
    ("missing id", [{"kind": "short", "start": 1, "end": 2, "title": "t", "layout": "pad"}], "clip number 1: missing id"),
    ("unknown field", [{"id": "a", "kind": "short", "start": 1, "end": 2, "title": "t", "layout": "pad", "begin": 3}], "clip 'a': unknown fields begin"),
    ("time as text", [{"id": "a", "kind": "short", "start": "0:10", "end": 20, "title": "t", "layout": "pad"}], "clip 'a': start must be seconds as a number, got '0:10'"),
    ("tags as text", [{"id": "a", "kind": "short", "start": 1, "end": 2, "title": "t", "layout": "pad", "tags": "robot"}], "clip 'a': tags must be a list of text, got 'robot'"),
    ("title as number", [{"id": "a", "kind": "short", "start": 1, "end": 2, "title": 7, "layout": "pad"}], "clip 'a': title must be text, got 7"),
]


@pytest.mark.parametrize("label, data, expected", SHAPES, ids=[case[0] for case in SHAPES])
def test_a_wrong_shape_is_refused_with_a_clear_error(label, data, expected):
    with pytest.raises(cutlist.CutlistError) as caught:
        cutlist.parse(data)
    assert caught.value.errors == [expected], f"{label}: got {caught.value.errors}"


def test_optional_fields_get_defaults_and_whole_seconds_become_floats():
    [parsed] = cutlist.parse([{"id": "a", "kind": "short", "start": 1, "end": 20, "title": "t", "layout": "pad"}])
    assert (parsed.description, parsed.tags, parsed.reason, parsed.status) == ("", [], "", "proposed"), f"got {parsed}"
    assert isinstance(parsed.start, float) and parsed.seconds == 19.0, f"got start {parsed.start!r}, seconds {parsed.seconds!r}"


@pytest.fixture
def session_with_cutlist():
    session = sessions.new("First stream")
    cutlist.save(session, [
        clip(id="one"), clip(id="two"), clip(id="gone", status="rejected"), clip(id="done", status="rendered"),
    ])
    return session


def statuses(session) -> dict[str, str]:
    return {c.id: c.status for c in cutlist.load(session)}


def test_save_writes_a_json_list_with_every_field(session_with_cutlist):
    data = json.loads((session_with_cutlist.folder / "cutlist.json").read_text())
    assert isinstance(data, list) and len(data) == 4, f"cutlist.json must be a list of 4 clips, got {data!r}"
    expected = {"id", "kind", "start", "end", "title", "description", "tags", "reason", "layout", "status"}
    assert set(data[0]) == expected, f"fields differ: {sorted(set(data[0]) ^ expected)}"


def test_approve_changes_only_the_named_clips(session_with_cutlist):
    changed = cutlist.approve(session_with_cutlist, ["one"])
    assert [c.id for c in changed] == ["one"], f"approve returned {[c.id for c in changed]}"
    assert statuses(session_with_cutlist) == {"one": "approved", "two": "proposed", "gone": "rejected", "done": "rendered"}


def test_approve_keeps_a_rendered_clip_rendered_and_can_take_back_a_rejection(session_with_cutlist):
    cutlist.approve(session_with_cutlist, ["done", "gone"])
    got = statuses(session_with_cutlist)
    assert got["done"] == "rendered", f"approving a rendered clip must not lose that it is rendered, got {got['done']!r}"
    assert got["gone"] == "approved", f"approving a rejected clip by name must approve it, got {got['gone']!r}"


def test_approve_all_takes_proposed_clips_only(session_with_cutlist):
    changed = cutlist.approve_all(session_with_cutlist)
    assert sorted(c.id for c in changed) == ["one", "two"], f"approve_all changed {[c.id for c in changed]}"
    assert statuses(session_with_cutlist) == {"one": "approved", "two": "approved", "gone": "rejected", "done": "rendered"}


def test_reject_changes_the_named_clips(session_with_cutlist):
    cutlist.reject(session_with_cutlist, ["two", "done"])
    assert statuses(session_with_cutlist) == {"one": "proposed", "two": "rejected", "gone": "rejected", "done": "rejected"}


@pytest.mark.parametrize("change", [cutlist.approve, cutlist.reject])
def test_an_unknown_id_is_an_error_and_changes_nothing(session_with_cutlist, change):
    before = statuses(session_with_cutlist)
    with pytest.raises(cutlist.CutlistError, match="no clip 'nope' in the cut list; it has: one, two, gone, done"):
        change(session_with_cutlist, ["one", "nope"])
    assert statuses(session_with_cutlist) == before, "a failed call must not change any clip"


def test_a_missing_cut_list_says_how_to_make_one():
    session = sessions.new("Empty")
    with pytest.raises(cutlist.CutlistError, match="hub clips propose --auto"):
        cutlist.load(session)


def test_broken_json_is_reported_as_such():
    session = sessions.new("Broken")
    (session.folder / "cutlist.json").write_text("[{]")
    with pytest.raises(cutlist.CutlistError, match="is not valid JSON"):
        cutlist.load(session)


def make_streams(count: int) -> list[str]:
    return [sessions.new(f"Stream {n}", when=datetime(2026, 12, n, 18, 0, tzinfo=timezone.utc)).id for n in range(1, count + 1)]


def test_the_first_three_streams_need_approval_and_the_fourth_does_not():
    ids = make_streams(5)
    answers = [cutlist.needs_approval(session_id, {"approve_first_streams": 3}) for session_id in ids]
    assert answers == [True, True, True, False, False], f"streams 1 to 5 need approval: {answers}"


def test_the_approval_setting_moves_the_line():
    ids = make_streams(2)
    assert [cutlist.needs_approval(i, {"approve_first_streams": 0}) for i in ids] == [False, False], "0 means never"
    assert [cutlist.needs_approval(i, {"approve_first_streams": 1}) for i in ids] == [True, False], "1 means the first only"


def test_approval_for_an_unknown_session_is_an_error():
    make_streams(1)
    with pytest.raises(FileNotFoundError, match="no session 'nope'"):
        cutlist.needs_approval("nope", {"approve_first_streams": 3})


@pytest.mark.parametrize("status, needed, expected", [
    ("proposed", True, False),
    ("proposed", False, True),
    ("approved", True, True),
    ("approved", False, True),
    ("rejected", False, False),
    ("rendered", False, False),
])
def test_what_may_be_rendered(status, needed, expected):
    got = cutlist.may_render(clip(status=status), approval_needed=needed)
    assert got is expected, f"a {status} clip with approval {'needed' if needed else 'not needed'}: expected {expected}, got {got}"
