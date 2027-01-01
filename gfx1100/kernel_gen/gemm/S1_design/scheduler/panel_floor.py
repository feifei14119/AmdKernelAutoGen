"""Post-search GL2 relaxation for packed FP16 RCR products.

This module has no search-space input and returns no tile identifiers.
It assumes independent same-SA panels and no neighboring K-line retention.
The bound applies only to uninterrupted math, not to arbitrary scored rows.
"""

from functools import lru_cache
from math import ceil, inf

from gemm_types import divup, instruction_mnk, FRAGMENT_VGPRS


def direct_slots(staged, direct, capacity, latency, gap):
    """Minimum total banks on the direct side of a complete outer product.

    Each direct fragment is used by all opposite fragments. In the order
    in which the direct fragments first appear, at most capacity*i cells
    can precede the first use of fragment i: no opposite fragment could
    have finished yet. Apply the symmetric argument after each last use.
    Counting the cells between uses gives a lower bound on live time,
    even with multiple K slices interleaved. Sum across a whole period.
    """
    cells = staged * direct
    period = cells * gap
    # Even one column can have at most S*(n-1) cells outside
    # either end of its lifetime.
    each = latency + max(staged - 1, cells - 1 - 2 * capacity * (direct - 1)) * gap
    average = latency + (cells - 1 - capacity * (direct - 1)) * gap
    return max(
        direct * ceil(each / period - 1e-12),
        ceil(direct * average / period - 1e-12),
    )


@lru_cache(128)
def independent_floor(
    waves, limit, gap, latency, read_span, line, byte_cost, compact=False, scalar=False
):
    """Relax all storage except accumulators, operands and minimum staging."""
    im, inn, ik = instruction_mnk("fp16")
    fragments = FRAGMENT_VGPRS["fp16"]
    acc = im * inn // 32
    lanes = waves * 32
    paths = {}
    checked = {}

    def stage(rows, slots, slices):
        # One full copy, one source vector per pack and one read
        # address per eight K values. A translated store needs at
        # least one base, even with ideal displacement sharing.
        chunks = slices * ik // 8
        packs = divup(rows * chunks, lanes)
        # Relax address sharing completely when whole-row stride is available.
        return (
            slots * fragments
            + chunks
            + 4 * packs
            + (1 if scalar else packs)
            + (1 if compact else packs)
        )

    def direct(m, n, capacity):
        return n + fragments * direct_slots(m, n, capacity, latency, gap)

    def record(path, storage):
        if storage <= remaining:
            checked[path] = checked.get(path, 0) + 1
            paths[path] = min(paths.get(path, inf), pressure)

    # Once a row spans a line, payload alone bounds traffic. Larger
    # panels can only increase minimum staging for this relaxation.
    for wm in range(1, waves + 1):
        if waves % wm:
            continue
        wn = waves // wm
        for m in range(1, limit // acc + 1):
            for n in range(1, limit // (m * acc) + 1):
                remaining = limit - m * n * acc
                if remaining < fragments * (min(m, n) + 1):
                    continue
                a, b = m * im * wm, n * inn * wn
                for slices in range(1, divup(line, ik * 2) + 1):
                    payload = (a + b) * max(line, slices * ik * 2)
                    pressure = payload * byte_cost / (slices * m * n * gap)
                    record("", direct(m, n, m) + direct(n, m, n))
                    minimum = 1 if read_span <= gap else 2
                    for size in range(min(m, minimum), m + 1):
                        left = stage(a, size, slices)
                        record("A", left + direct(m, n, size))
                        record("AB", left + stage(b, n, slices))
                    for size in range(min(n, minimum), n + 1):
                        right = stage(b, size, slices)
                        record("B", right + direct(n, m, size))
                        if size < n:
                            record("AB", right + stage(a, m, slices))
    if not paths:
        return None
    return dict(
        minimum=min(paths.values()),
        paths={k: dict(pressure=v, relaxed_cases=checked[k]) for k, v in paths.items()},
        line_bytes=line,
        cycles_per_byte=byte_cost,
        assumptions="continuous-shared-bases-independent-lines-v1"
        if scalar
        else "continuous-shared-store-independent-lines-v1"
        if compact
        else "continuous-whole-copy-independent-lines-v1",
    )
