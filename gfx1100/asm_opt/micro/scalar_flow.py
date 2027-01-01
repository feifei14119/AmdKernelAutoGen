"""Re-time a fixed scalar stream against a fixed stream of other events."""

from collections import defaultdict
from ..analysis import cfg
from ..core import digest, require
from ..depctr import validate
from ..frontend import parse
from ..reorder import versions
from . import address, allocation, bridge, frontier, generations as g


def windows(p, loops, allowed, scopes):
    _, parts = g.ranges(p, loops, allowed, scopes, include_fences=True)
    for s in parts:
        start = s.start
        for i in s:
            if g.scalar(p.code[i]) and not address.scalar(p.code[i]):
                if i > start:
                    yield range(start, i)
                start = i + 1
        if start < s.stop:
            yield range(start, s.stop)


def bounds(p, span, waits, extra):
    # Projection onto each of the two streams must be the identity.
    # Allocate scalar instructions to gaps in the other stream, subject
    # to a closed interval per instruction. All edge directions refer
    # to the concrete, already-proved immediate parent.
    code = p.code
    scalar = [i for i in span if address.scalar(code[i])]
    fixed = [i for i in span if not address.scalar(code[i])]
    index = {i: k for k, i in enumerate(fixed)}
    lo = dict.fromkeys(scalar, 0)
    hi = dict.fromkeys(scalar, len(fixed))
    pred = frontier.predecessors(code, span)
    for i in span:
        for j in pred[i] | extra.get(i, set()):
            if i in lo and j in index:
                lo[i] = max(lo[i], index[j] + 1)
            if j in hi and i in index:
                hi[j] = min(hi[j], index[i])
    for k, i in enumerate(fixed):
        if bridge.fence(code[i]):
            for j in scalar:
                if bridge.blocked(p, waits, i, j):
                    if j > i:
                        lo[j] = max(lo[j], k + 1)
                    else:
                        hi[j] = min(hi[j], k)
    for j, i in zip(scalar, scalar[1:]):
        lo[i] = max(lo[i], lo[j])
    for i, j in reversed(list(zip(scalar, scalar[1:]))):
        hi[i] = min(hi[i], hi[j])
    require(all(lo[i] <= hi[i] for i in scalar), "empty scalar interval")
    return scalar, fixed, lo, hi


def _layout(code, window, style):
    scalar, fixed, lo, hi = window
    groups = defaultdict(list)
    # Within a set of overlapping intervals, distribute work across the
    # gaps, or fill gaps directly behind vector producers preferentially.
    # Never assume a latency here. Explicit proof follows every proposal.
    k = 0
    while k < len(scalar):
        left, right = lo[scalar[k]], hi[scalar[k]]
        stop = k + 1
        while stop < len(scalar) and lo[scalar[stop]] <= right:
            stop += 1
        if style == "ahead":
            slots = [left]
        elif style == "behind":
            slots = [right]
        else:
            slots = [
                i
                for i in range(left, right + 1)
                if i and g.vector(code[fixed[i - 1]]) and style == "cover"
            ]
            if not slots:
                slots = range(left, right + 1)
        for n, i in enumerate(scalar[k:stop]):
            at = slots[(2 * n + 1) * len(slots) // (2 * (stop - k))]
            at = max(at, lo[i], left)
            groups[at].append(i)
            left = at
        k = stop
    seq = []
    for k, i in enumerate(fixed):
        seq.extend(groups[k])
        seq.append(i)
    return seq + groups[len(fixed)]


def _inputs(p, loops, allowed, scopes, extra):
    validate(p, mandatory=True)
    require(
        allocation.direct_versions(p) and frontier.sortable(p.code),
        "unsupported scalar flow",
    )
    pred = defaultdict(set)
    for e in extra:
        require(
            0 <= e.src < len(p.code)
            and 0 <= e.dst < len(p.code)
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "bad scalar flow edge",
        )
        if not e.distance:
            pred[e.dst].add(e.src)
    waits = bridge.wait_view(p)
    for s in windows(p, loops, allowed, [sorted(s) for s in scopes]):
        if any(address.scalar(p.code[i]) for i in s):
            yield s, bounds(p, s, waits, pred)


def replay(p, loops, proof, *, allowed, scopes, extra=()):
    require(
        isinstance(proof, dict)
        and set(proof) == {"parent", "order"}
        and proof["parent"] == digest(p.source),
        "bad scalar parent",
    )
    order = proof["order"]
    ids = list(range(len(p.code)))
    require(
        isinstance(order, list)
        and all(type(i) is int for i in order)
        and sorted(order) == ids
        and order != ids,
        "bad scalar order",
    )
    pending = {i for i, j in enumerate(order) if i != j}
    scopes = tuple(tuple(s) for s in scopes)
    for s in scopes:
        require(
            all(0 <= i < len(ids) for i in s) and {order[i] for i in s} == set(s),
            "scalar scope drift",
        )
    for span, (scalar, fixed, lo, hi) in _inputs(p, loops, allowed, scopes, extra):
        if pending.isdisjoint(span):
            continue
        seq = order[span.start : span.stop]
        require(
            [i for i in seq if i in lo] == scalar
            and [i for i in seq if i not in lo] == fixed,
            "scalar stream drift",
        )
        k = 0
        for i in seq:
            if i in lo:
                require(lo[i] <= k <= hi[i], "scalar hazard")
            else:
                k += 1
        require(versions(p.code, span) == versions(p.code, seq), "scalar binding drift")
        pending.difference_update(span)
    require(not pending, "illegal scalar boundary")
    child = parse(p.render(order, flat=True))
    require(
        cfg(p) == cfg(child)
        and child.labels == p.labels
        and child.boundaries == p.boundaries
        and [x.text for x in child.code] == [p.code[i].text for i in order],
        "scalar control drift",
    )
    validate(child, mandatory=True)
    return child


def variants(p, loops, *, allowed, scopes, extra=()):
    scopes, loops, extra = tuple(tuple(s) for s in scopes), tuple(loops), tuple(extra)
    inputs = list(_inputs(p, loops, allowed, scopes, extra))
    ids = list(range(len(p.code)))
    seen = {tuple(ids)}
    for style in ("cover", "spread", "ahead", "behind"):
        order = ids.copy()
        for s, window in inputs:
            order[s.start : s.stop] = _layout(p.code, window, style)
        if tuple(order) in seen:
            continue
        seen.add(tuple(order))
        proof = dict(parent=digest(p.source), order=order)
        try:
            q = replay(p, loops, proof, allowed=allowed, scopes=scopes, extra=extra)
        except ValueError:
            continue
        yield "scalarflow_" + style, q, proof
