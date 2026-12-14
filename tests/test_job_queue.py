import threading

import pytest
from fastapi import HTTPException

from server.app import Limiter
from server.job_queue import ACTIVE, BUSY, JobQueue


class Gate:
    """A job that waits until the test lets it finish."""

    def __init__(self, result=None):
        self.started, self.release, self.result = threading.Event(), threading.Event(), result or {"workouts": []}

    def __call__(self):
        self.started.set()
        assert self.release.wait(5)
        return self.result


def make(daily=5, waiting=5, clock=None):
    limiter = Limiter(daily, **({"clock": clock} if clock else {}))
    return limiter, JobQueue(limiter, max_running=1, max_waiting=waiting, **({"clock": clock} if clock else {}))


def test_jobs_run_one_at_a_time_in_the_order_they_came():
    _, queue = make()
    order, first, second, third = [], Gate(), Gate(), Gate()
    for gate, name in ((first, "a"), (second, "b"), (third, "c")):
        gate.result = {"name": name}
    a = queue.submit("u1", first)
    b = queue.submit("u2", second)
    c = queue.submit("u3", third)
    assert first.started.wait(5)
    assert [queue.position(j) for j in (a, b, c)] == [0, 1, 2]
    assert not second.started.is_set()  # b waits while a runs
    for gate, job in ((first, a), (second, b), (third, c)):
        gate.release.set()
        assert job.done.wait(5)
        order.append(job.result["name"])
    assert order == ["a", "b", "c"] and a.status == b.status == c.status == "done"


def test_a_request_counts_only_when_it_starts_running():
    limiter, queue = make()
    first, second = Gate(), Gate()
    a = queue.submit("u1", first)
    assert first.started.wait(5)
    b = queue.submit("u2", second)
    assert limiter.usage("u1")["used"] == 1 and limiter.usage("u2")["used"] == 0  # b is still waiting
    first.release.set()
    assert second.started.wait(5) and limiter.usage("u2")["used"] == 1
    second.release.set()
    assert a.done.wait(5) and b.done.wait(5)


def test_a_full_line_turns_people_away_without_using_a_request():
    limiter, queue = make(waiting=1)
    gates = [Gate(), Gate()]
    queue.submit("u1", gates[0])
    assert gates[0].started.wait(5)
    queue.submit("u2", gates[1])
    with pytest.raises(HTTPException) as full:
        queue.submit("u3", Gate())
    assert full.value.status_code == 429 and full.value.detail == BUSY
    assert limiter.usage("u3")["used"] == 0
    for gate in gates:
        gate.release.set()


def test_one_request_in_line_per_person():
    _, queue = make()
    gate = Gate()
    queue.submit("u1", gate)
    with pytest.raises(HTTPException) as again:
        queue.submit("u1", Gate())
    assert again.value.detail == ACTIVE
    gate.release.set()


def test_the_daily_limit_is_checked_when_asking_and_again_when_starting():
    limiter, queue = make(daily=1)
    gate = Gate()
    job = queue.submit("u1", gate)
    gate.release.set()
    assert job.done.wait(5)
    with pytest.raises(HTTPException) as over:
        queue.submit("u1", Gate())
    assert over.value.status_code == 429 and "Daily limit of 1" in over.value.detail
    # A person who asked with one left, but used it elsewhere before their turn, is told when their turn comes.
    limiter2, queue2 = make(daily=1)
    blocker, late = Gate(), Gate()
    queue2.submit("u1", blocker)
    assert blocker.started.wait(5)
    waiting = queue2.submit("u2", late)
    limiter2.start("u2"), limiter2.finish("u2")
    blocker.release.set()
    assert waiting.done.wait(5) and waiting.status == "failed" and waiting.error[0] == 429


def test_cancelling_while_waiting_is_free_and_while_running_drops_the_result():
    limiter, queue = make()
    first, second = Gate({"x": 1}), Gate()
    a = queue.submit("u1", first)
    assert first.started.wait(5)
    b = queue.submit("u2", second)
    assert queue.cancel(b.id, "u2").status == "cancelled" and queue.position(b) == 0
    assert limiter.usage("u2")["used"] == 0 and not second.started.is_set()
    queue.cancel(a.id, "u1")
    first.release.set()
    assert a.done.wait(5) and a.status == "cancelled" and a.result is None
    assert limiter.usage("u1")["used"] == 1  # it did run


def test_a_failed_run_is_reported_and_frees_the_person():
    limiter, queue = make()

    def boom():
        raise RuntimeError("model down")

    job = queue.submit("u1", boom)
    assert job.done.wait(5) and job.status == "failed" and job.error[0] == 500
    assert "model down" not in job.error[1] and limiter.busy == set()
    ok = queue.submit("u1", lambda: {"workouts": []})
    assert ok.done.wait(5) and ok.status == "done"


def test_only_the_owner_can_read_or_cancel_and_old_jobs_are_forgotten():
    now = [1000.0]
    _, queue = make(clock=lambda: now[0])
    job = queue.submit("u1", lambda: {"workouts": []})
    assert job.done.wait(5)
    assert queue.get(job.id, "u1") is job
    assert queue.get(job.id, "u2") is None and queue.cancel(job.id, "u2") is None
    now[0] += 601
    assert queue.get(job.id, "u1") is None
