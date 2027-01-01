"""Necessary WAR windows for saturated, K-major outer products.

This diagnostic is independent of any proposed ordering within each K slice.
No assertion about interleaved K slices or actual instruction completion.
"""

from functools import lru_cache
from itertools import product
from gemm_ops import OperationContext
from .model import nodes, MATH


@lru_cache(maxsize=2048)
def prefix_bound(left, right, gap, release):
    """Each side lists (depth, read latency) pairs in arbitrary order."""
    m, n = len(left), len(right)
    count = m * n
    classes = []
    for d, latency in sorted(set(left + right)):
        # Other vertices may be chosen for free. Remaining required rows
        # and columns must come from this depth and be at least this slow.
        a, b = (sum(k != d or t < latency for k, t in side) for side in (left, right))
        classes.append((d, latency, a, b))
    worst = None
    for r in range(1, count + 1):
        best = None
        for i, j in product(range(1, min(m, r) + 1), range(1, min(n, r) + 1)):
            if i * j < r:
                continue
            bound = None
            for d, latency, a, b in classes:
                u, v = max(0, i - a), max(0, j - b)
                old = u * n + v * m - u * v
                if not old:
                    continue
                # At least 'old' earlier cells must have been issued before
                # the r-th new cell, with room left for release and refill.
                margin = (d * count + r - old) * gap - release - latency
                trial = (margin, r, i, j, d, old, latency)
                if bound is None or trial < bound:
                    bound = trial
            if bound is None:
                # Not enough information to force any single class.
                best = None
                break
            if best is None or bound > best:
                best = bound
        if best is not None and (worst is None or best < worst):
            worst = best
    if worst is None:
        return None
    return dict(
        zip(
            ("margin", "prefix", "rows", "cols", "depth", "prior_cells", "read_cycles"),
            worst,
        )
    )


def diagnose(ir, problem, hw):
    if "rings" not in ir or ir.get("fragment_pools"):
        return None
    ctx = OperationContext(ir, problem, hw)
    steps = ir["phases"]["coreloop"]
    group = nodes(steps, ctx)
    ready = {x.key: x.ready for x in group}
    reads = {}
    for op in steps:
        if "fragment" in op:
            key = op["operand"], op["fragment"]
            t = ready[tuple(op["id"])]
            reads[key] = min(reads.get(key, t), t)
    gaps = {x.span / x.count for x in group if x.op in MATH}
    if len(gaps) != 1:
        return None
    gap = gaps.pop()
    left, right = (
        tuple(sorted((d, reads[x, i]) for i, d in enumerate(ir["fragment_depths"][x])))
        for x in "AB"
    )
    result = {}
    for name, release in (("last_issue", ctx.slots), ("full_group", gap)):
        witness = prefix_bound(left, right, gap, release)
        if witness is not None:
            result[name] = dict(witness, gap=gap, release=release)
    return result or None
