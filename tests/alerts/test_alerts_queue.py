import pytest

from alerts import rules
from alerts.queue import AlertQueue


@pytest.fixture
def alert(donation):
    loaded = rules.default()

    def make(user: str) -> rules.Alert:
        return rules.decide(donation(user=user), loaded, 0, [])

    return make


def users(entries) -> list[str]:
    return [entry.alert.donation.user for entry in entries]


def filled(alert, *names) -> AlertQueue:
    queue = AlertQueue()
    for name in names:
        queue.add(alert(name))
    return queue


def test_alerts_play_one_at_a_time_in_the_order_they_arrived(alert):
    queue = filled(alert, "a", "b", "c")
    first = queue.start_next()
    assert first.alert.donation.user == "a" and first.state == "playing"
    assert queue.start_next() is None, "nothing may start while an alert is playing"
    assert queue.current is first and users(queue.waiting) == ["b", "c"]

    assert queue.finish(first.key)
    assert queue.current is None, "finishing does not start the next one by itself"
    assert users([queue.start_next()]) == ["b"]
    queue.finish(queue.current.key)
    assert users([queue.start_next()]) == ["c"]
    queue.finish(queue.current.key)
    assert queue.start_next() is None and queue.current is None
    assert [(e.alert.donation.user, e.state) for e in queue.history] == [("a", "played"), ("b", "played"), ("c", "played")]


def test_every_entry_gets_its_own_key(alert):
    queue = AlertQueue(prefix="run-")
    keys = [queue.add(alert("a")).key for _ in range(3)]
    assert keys == ["run-1", "run-2", "run-3"]


def test_a_report_for_another_alert_changes_nothing(alert):
    queue = filled(alert, "a", "b")
    first = queue.start_next()
    waiting_key = queue.waiting[0].key
    assert not queue.finish(waiting_key), "an alert that is not playing cannot finish"
    assert not queue.finish("nonsense")
    assert queue.current is first and users(queue.waiting) == ["b"] and len(queue.history) == 0

    queue.finish(first.key)
    assert not queue.finish(first.key), "a second report for the same alert must not finish anything"
    second = queue.start_next()
    assert not queue.finish(first.key), "a late report for the first alert must not end the second"
    assert queue.current is second


def test_finish_before_anything_started_is_refused(alert):
    queue = filled(alert, "a")
    assert not queue.finish(queue.waiting[0].key)
    assert users(queue.waiting) == ["a"]


def test_an_unknown_outcome_is_an_error(alert):
    queue = filled(alert, "a")
    with pytest.raises(ValueError, match="unknown outcome 'exploded'"):
        queue.finish(queue.start_next().key, "exploded")


def test_skip_ends_the_playing_alert_and_keeps_the_rest(alert):
    queue = filled(alert, "a", "b", "c")
    queue.start_next()
    assert queue.skip()
    assert queue.current is None and users(queue.waiting) == ["b", "c"]
    assert [(e.alert.donation.user, e.state) for e in queue.history] == [("a", "skipped")]
    assert users([queue.start_next()]) == ["b"]


def test_skip_with_nothing_playing_does_nothing(alert):
    queue = filled(alert, "a")
    assert not queue.skip(), "skip must not drop a waiting alert"
    assert users(queue.waiting) == ["a"] and len(queue.history) == 0
    assert not AlertQueue().skip()


def test_clear_drops_the_playing_alert_and_everything_waiting(alert):
    queue = filled(alert, "a", "b", "c")
    playing = queue.start_next()
    assert queue.clear() == 3
    assert queue.current is None and len(queue.waiting) == 0
    assert [(e.alert.donation.user, e.state) for e in queue.history] == [("a", "cleared"), ("b", "cleared"), ("c", "cleared")]
    assert not queue.finish(playing.key), "a report for a cleared alert must change nothing"
    assert queue.clear() == 0

    queue.add(alert("d"))
    assert users([queue.start_next()]) == ["d"], "the queue works again after a clear"


def test_pause_lets_the_playing_alert_end_and_starts_nothing_after_it(alert):
    queue = filled(alert, "a", "b")
    first = queue.start_next()
    queue.pause()
    assert queue.paused and queue.current is first, "pausing does not cut the alert on screen"
    assert queue.finish(first.key)
    assert queue.next_up() is None and queue.start_next() is None, "nothing starts while paused"

    queue.add(alert("c"))
    assert users(queue.waiting) == ["b", "c"], "donations still queue up while paused"
    queue.resume()
    assert not queue.paused
    assert users([queue.start_next()]) == ["b"]


def test_skip_and_clear_work_while_paused(alert):
    queue = filled(alert, "a", "b", "c")
    queue.start_next()
    queue.pause()
    assert queue.skip()
    assert queue.start_next() is None and users(queue.waiting) == ["b", "c"]
    assert queue.clear() == 2
    assert queue.paused, "clearing does not resume"


def test_history_is_short_and_keeps_the_newest(alert):
    queue = AlertQueue(history_size=3)
    for name in "abcde":
        queue.add(alert(name))
        queue.finish(queue.start_next().key)
    assert users(queue.history) == ["c", "d", "e"]

