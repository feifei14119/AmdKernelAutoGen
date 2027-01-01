from random import Random
from math import isclose
from scheduler.service_windows import tightest, demand, sensitivity
from scheduler.service_schedule import construct
from scheduler.model import Node


def test_periodic_density_including_wrap_and_slower_than_period_deadlines():
    rng = Random(319)
    for period in range(2, 14):
        for _ in range(20):
            jobs = []
            for i in range(rng.randrange(1, 9)):
                at = rng.randrange(period)
                jobs.append(
                    (
                        at,
                        at + rng.randrange(1, 3 * period),
                        rng.randrange(1, 6) / 4,
                        (i,),
                    )
                )
            found = tightest(jobs, period)
            arrivals = [
                (r + i * period, d + i * period, w)
                for r, d, w, _ in jobs
                for i in range(4)
            ]
            brute = max(
                sum(w for r, d, w in arrivals if a <= r and d <= b) / (b - a)
                for a in range(period)
                for b in range(a + 1, a + 3 * period + 1)
            )
            average = sum(w for _, _, w, _ in jobs) / period
            assert isclose(found["fraction"], max(average, brute))
            if found["start"] is not None:
                assert isclose(found["work"], sum(jobs[k][2] for (k,) in found["jobs"]))


def test_average_can_hide_local_overload():
    jobs = [(8, 12, 3, ("a",)), (0, 2, 2, ("b",))]
    result = tightest(jobs, 10)
    assert result["fraction"] == 1.25
    assert result["start"] == 8 and result["span"] == 4


def test_stress_keeps_source_and_can_slide_waits():
    read = ("r", 0, 0)
    wait = ("w", 0, 0)
    ops = [
        Node(read, "ds_read", 1, {}, 1, 3, 0, {"LDS": 2, "发射": 1}),
        Node(wait, "wait_lds", 0, {read: False}, 1, 1, 0, {"发射": 1}),
        Node(("a", 0, 0), "wmma", 1, {wait: False}, 4, 4, 0, {"发射": 1, "计算": 4}),
    ]
    plan = construct(ops, 1, 10, ordered=True)
    assert plan["status"] == "constructed"
    assert demand(ops, 1, 10)["LDS"]["fraction"] == 2 / 5
    probe = sensitivity(ops, 1, 10, plan, 1)["operations"]["ds_read"]
    assert probe["extra_quantum"] == "constructed"
    assert probe["extra_service_quantum"] == "constructed"
    assert ops[0].ready == 3 and ops[0].costs["LDS"] == 2
