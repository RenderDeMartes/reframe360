import threading
import time

import pytest

from reframe360.jobs import Jobs


def test_lanes_do_not_wait_for_each_other():
    jobs, go = Jobs(), threading.Event()
    slow = jobs.add("export", "a", lambda j: go.wait(5), lane="export")
    quick = jobs.add("people", "a", lambda j: "found")
    assert jobs.wait(quick.id, 3).result == "found" and slow.state == "working"
    go.set()
    assert jobs.wait(slow.id, 3).state == "done"


def test_the_same_work_is_not_started_twice():
    jobs, go = Jobs(), threading.Event()
    a, b = (jobs.add("people", "a", lambda j: go.wait(5), key="people a") for _ in range(2))
    assert a is b
    go.set()
    jobs.wait(a.id, 3)
    assert jobs.add("people", "a", lambda j: 1, key="people a") is not a


def test_stopping_and_failing():
    jobs = Jobs()

    def forever(j):
        while True:
            j.report(0.5)
            time.sleep(0.01)

    def broken(j):
        raise ValueError("no such thing")

    a, b, c = jobs.add("x", "", forever), jobs.add("y", "", lambda j: 1), jobs.add("z", "", broken, lane="export")
    jobs.halt(b.id)                                      # still waiting: never runs
    jobs.halt(a.id)
    assert jobs.wait(a.id, 3).state == "stopped" and b.state == "stopped" and a.error == ""
    assert jobs.wait(c.id, 3).state == "failed" and c.error == "no such thing"
    with pytest.raises(ValueError):
        jobs.halt(999)
