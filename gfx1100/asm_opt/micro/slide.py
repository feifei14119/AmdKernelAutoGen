"""One-instruction edits on a measured, stationary event stream."""

from collections import defaultdict
from random import Random
from ..core import require
from ..depctr import validate
from ..isa import resource
from . import bridge, frontier, generations as g, allocation


def _parts(p, loops, allowed, scopes):
    require(
        p.code
        and p.code[0].dep_mode == 2
        and frontier.sortable(p.code)
        and allocation.direct_versions(p),
        "unsupported post-schedule motion",
    )
    validate(p, mandatory=True)
    return g.ranges(
        p, loops, allowed, tuple(tuple(sorted(s)) for s in scopes), include_fences=True
    )[1]


def _edit(seq, start, end):
    require(
        0 <= start < len(seq) and 0 <= end < len(seq) and start != end,
        "bad slide endpoints",
    )
    dst = list(seq)
    dst.insert(end, dst.pop(start))
    return dst


def _prove(p, segments, seq, extra):
    bridge.check(p, seq, fifo=True)
    child = g.replay(p, segments, seq, extra, arithmetic=True, bridge=True)
    return child, dict(
        depctr=dict(
            moves={},
            limits={},
            merged_order=seq,
            merge_width="slide",
            arithmetic=True,
            bridge=True,
            fifo=True,
        )
    )


def _repeat(p, segments, seq, a, b):
    """Try disjoint copies of one insertion. This is only a proposal.

    A local footprint may match across different instruction and register
    names. Each site stays in its own segment, and the entire edit must pass
    the same whole-program checks as the original single-site proposal.
    """
    lo, hi = sorted((a, b))
    require(a != b and any(lo in s and hi in s for s in segments), "bad repeated move")

    def shape(x):
        return (resource(x) or x.op, len(x.reads), len(x.writes), x.counter)

    tokens = [shape(p.code[j]) for j in seq]
    width = hi - lo + 1
    needle = tokens[lo : hi + 1]
    order = _edit(seq, a, b)
    count = 1
    for span in segments:
        at = span.start
        while at + width <= span.stop:
            if (at + width <= lo or at > hi) and tokens[at : at + width] == needle:
                order = _edit(order, at + a - lo, at + b - lo)
                count += 1
                at += width
            else:
                at += 1
    require(count > 1, "no matching insertion")
    return order


def replay(p, loops, allowed, scopes, extra, seq, steps):
    segments = _parts(p, loops, allowed, scopes)
    require(steps and sorted(seq) == list(range(len(p.code))), "bad slide parent")
    extra = tuple(extra)
    for step in steps:
        require(
            len(step) == 2 or (len(step) == 3 and step[2] is True), "invalid slide kind"
        )
        start, end = step[:2]
        require(
            any(start in span and end in span for span in segments),
            "slide crossed scope",
        )
        seq = (
            _repeat(p, segments, seq, start, end)
            if len(step) == 3
            else _edit(seq, start, end)
        )
        child, proof = _prove(p, segments, seq, extra)
    return child, proof


def candidates(
    p, loops, allowed, scopes, extra, seq, seed, limit=12, *, repeated=False, weights=None
):
    """Stop at register conflicts. Keep a mixture of short and long moves."""
    if limit <= 0:
        return
    segments = _parts(p, loops, allowed, scopes)
    code = p.code
    require(sorted(seq) == list(range(len(code))), "bad slide parent")
    extra = tuple(extra)
    rng = Random(seed)
    blocks = set((e.src, e.dst) for e in extra if not e.distance)
    lanes = defaultdict(list)
    visited = set()
    waits = bridge.wait_view(p, fifo=True)
    for span in segments:
        for a in span:
            i = seq[a]
            x = code[i]
            for direction in (-1, 1):
                b = a + direction
                while b in span:
                    j = seq[b]
                    y = code[j]
                    left, right = (i, j) if direction > 0 else (j, i)
                    if not (g.vector(x) or g.vector(y)) or (left, right) in blocks:
                        break
                    if set(x.writes).intersection(y.reads + y.writes) or set(
                        x.reads
                    ).intersection(y.writes):
                        break
                    if (
                        bridge.fence(code[right])
                        and right < left
                        and bridge.blocked(p, waits, right, left)
                    ):
                        break
                    if (
                        bridge.fence(code[left])
                        and left < right
                        and bridge.blocked(p, waits, left, right)
                    ):
                        break
                    adjacent = abs(a - b) == 1
                    if not adjacent or a < b:
                        key = (resource(x) != resource(y), adjacent, direction)
                        lanes[key].append((a, b))
                    b += direction
    def changed_weight(pair):
        # An insertion changes only the moved instruction's predecessor,
        # its old successor's predecessor and the new successor's.
        a, b = pair
        affected = (a, a + 1, b + (b > a))
        return sum(weights.get(seq[i], 0) for i in affected if i < len(seq))

    for rows in lanes.values():
        rng.shuffle(rows)
        if weights:
            rows.sort(key=changed_weight)  # pop highest first within each lane
    keys = sorted(lanes, reverse=True)
    emitted = tried = 0
    while keys:
        for key in keys:
            a, b = lanes[key].pop()
            if repeated:
                tried += 1
                if tried > 8 * limit:
                    return
                try:
                    order = _repeat(p, segments, seq, a, b)
                except ValueError:
                    continue
            else:
                order = _edit(seq, a, b)
            if tuple(order) in visited:
                continue
            visited.add(tuple(order))
            tried += 1
            try:
                child, proof = _prove(p, segments, order, extra)
            except ValueError:
                if tried >= limit * 4:
                    return
                continue
            yield ((a, b, True) if repeated else (a, b)), child, proof
            emitted += 1
            if emitted >= limit or tried >= limit * 4:
                return
        keys = [k for k in keys if lanes[k]]
