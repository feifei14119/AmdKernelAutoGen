"""Model periodic shared-issue reservations inside a multi-product group."""

from bisect import bisect_left
from .model import MATH
from .service_schedule import EPS


POLICY = "periodic-math-reservations-v1"


def conflicts(group, starts):
    # For unit-count groups the issue lane already reserves this slot.
    occupied = []
    for i, x in enumerate(group):
        if x.op not in MATH or x.count < 2:
            continue
        gap = x.span / x.count
        width = x.costs["发射"] / x.count
        for j in range(1, x.count):
            occupied.append((starts[i] + j * gap, i, j * gap + width))
    if not occupied:
        return
    occupied.sort()
    times = [x[0] for x in occupied]
    for i, x in enumerate(group):
        if x.op in MATH or not x.costs.get("发射"):
            continue
        end = starts[i] + x.costs["发射"]
        j = bisect_left(times, end - EPS) - 1
        if j >= 0:
            _, u, offset = occupied[j]
            if starts[u] + offset > starts[i] + EPS:
                yield u, i, offset, 0
