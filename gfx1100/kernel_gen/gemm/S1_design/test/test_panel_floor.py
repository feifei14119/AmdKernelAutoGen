"""Independent lower bounds must survive arbitrary small outer-product orders."""

from itertools import permutations
from math import ceil

import pytest

from scheduler.panel_floor import direct_slots, independent_floor


@pytest.mark.parametrize("m,n", [(1, 4), (3, 2), (2, 3), (4, 2)])
def test_live_interval_bound_by_exhaustive_orders(m, n):
    latency, gap = 12, 5
    for order in permutations(range(m * n)):
        rows = [tuple(i for i, k in enumerate(order) if k // n == r) for r in range(m)]
        cols = [tuple(i for i, k in enumerate(order) if k % n == c) for c in range(n)]
        capacity = max(sum(r[0] <= i <= r[-1] for r in rows) for i in range(m * n))
        live = [latency + (col[-1] - col[0]) * gap for col in cols]
        # No rounding per fragment: phases could redistribute live spans.
        needed = ceil(sum(live) / (m * n * gap))
        per_column = n * ceil((latency + (m - 1) * gap) / (m * n * gap))
        assert direct_slots(m, n, capacity, latency, gap) <= max(needed, per_column)


def test_shared_pool_forces_more_direct_banks():
    # All three input rows must reach both columns. Under serial row
    # storage the first-use and last-use edges constrain both columns.
    assert direct_slots(3, 2, 1, 3, 1) == 3
    assert direct_slots(3, 2, 3, 3, 1) == 2


@pytest.mark.parametrize("waves", [1, 2, 4, 6])
def test_traffic_relaxation_monotone_and_symmetric(waves):
    def floor(limit=160, line=128, cost=0.1, latency=260):
        return independent_floor(waves, limit, 16, latency, 31, line, cost)

    small = floor()
    assert floor(limit=2) is None
    assert small["paths"]["A"] == small["paths"]["B"]
    assert small["minimum"] == min(row["pressure"] for row in small["paths"].values())
    assert floor(cost=0.2)["minimum"] == 2 * small["minimum"]
    assert floor(limit=240)["minimum"] <= small["minimum"]
    assert floor(line=64)["minimum"] <= small["minimum"]
    assert floor(latency=120)["minimum"] <= small["minimum"]


def test_lower_envelope_scales_with_the_memory_path():
    # Small cache lines can reduce row wastage but do not change the
    # mathematical minimum volume of the panel. With the same throughput
    # and payload the envelope is stationary once each slice spans a line.
    def floor(line):
        return independent_floor(4, 176, 18, 267, 35, line, .04)
    assert floor(16)["paths"] == floor(32)["paths"]


def test_full_group_release_and_shared_address_relaxations():
    # A later release cannot admit a smaller reservation. Sharing store
    # addresses cannot increase the relaxed traffic lower bound.
    for waves in (2, 4, 6):
        for limit in (128, 192, 256):
            def floor(compact, delay):
                return independent_floor(
                    waves, limit, 32, 411 + delay, 35 + delay, 128, .04, compact
                )
            full = floor(True, 32)
            shared = floor(True, 0)
            dedicated = floor(False, 0)
            for other in (full, dedicated):
                for path, item in other["paths"].items():
                    assert item["pressure"] >= shared["paths"][path]["pressure"]
