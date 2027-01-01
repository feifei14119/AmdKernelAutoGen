"""Compare ratio witnesses with independent full-interval bisection."""

from random import Random
from scheduler.constraints import Period
from math import isclose


def test_ratio_bound_differential():
    rng = Random(1023)
    for size in (1, 2, 4, 9, 17, 32):
        for _ in range(60):
            spans = [rng.randrange(25) / 3 for _ in range(size)]
            edges = []
            for i in range(size):
                for j in range(size):
                    if rng.random() < 3 / size:
                        d = rng.randrange(int(i >= j), 4)
                        edges.append((i, j, rng.randrange(700) / 11, d))
            jobs = {"issue": [(j, span) for j, span in enumerate(spans) if span]}
            solver = Period(spans, edges, jobs)
            baseline = solver.minimum()
            floor = max(sum(spans), baseline)
            reference = solver.minimum(floor, resources=True)
            bound = solver.recurrence_bound()
            rec, ii, early, late = solver.solve(sum(spans))
            assert bound <= baseline + 1e-6
            assert isclose(rec, baseline, abs_tol=1e-6)
            assert isclose(ii, reference, abs_tol=1e-6)
            assert all(lo <= hi + 1e-6 for lo, hi in zip(early, late))


def test_steady_ranks_compare_against_leader():
    from scheduler.scenarios import steady_ranks

    rows = [
        dict(id=k, rates=dict(nominal=rate), bound=dict(transfer_pressure=pressure))
        for k, rate, pressure in [
            ("a", 100.0, 0.6),
            ("b", 100.0 - 6e-9, 0.6 - 1e-12),
            ("c", 100.0 - 1.1e-8, 0.1),
            ("d", 100.0, 0.4),
        ]
    ]
    expected = {"a": (1, 2), "b": (1, 2), "c": (4, 1), "d": (1, 1)}
    assert steady_ranks(rows) == steady_ranks(rows[::-1]) == expected
