"""Jointly reserve distinct live successors for full-wait epochs.

Only a generator of full-D0 parents. No timing, ordering or retirement
inference. Child edits require independent witness replay on the new CFG.
"""

from bisect import bisect_left
from collections import defaultdict
from dataclasses import replace

from ..causal_war import _check, independent
from ..core import require
from ..depctr import DRAIN, validate
from . import anchors, bridge, coverage, frontier
from . import generations as g


def match(edges):
    """Maximum cardinality on the proposal graph via alternating paths."""
    owner = {}
    for start in sorted(edges, key=lambda j: (len(edges[j]), j)):
        trace = {start: None}
        todo = [start]
        for d in todo:
            for i in edges[d]:
                if i not in owner:
                    while True:
                        owner[i] = d
                        if d == start:
                            break
                        d, i = trace[d]
                    break
                old = owner[i]
                if old not in trace:
                    trace[old] = d, i
                    todo.append(old)
            else:
                continue
            break
    return {d: i for i, d in owner.items()}


def ready_order(code, groups, fixed, pred, reserved):
    """Delay first use of new memory words, never invent a gap.

    Only choose among tasks assigned to the same gap. Treat incoming
    definitions as equally old and exclude destination-only dependencies.
    """
    age = {}
    result = []
    for t in range(len(fixed) + 1):
        pool = set(groups[t])
        while pool:

            def rank(i, t=t):
                active = [
                    age.get(r, -1)
                    for r in code[i].reads
                    if r not in code[i].writes
                    and r != "exec"
                    and age.get(r, -1) is not None
                ]
                return (reserved.get(t) == i, len(active), max(active, default=-1), i)

            ready = [i for i in pool if not pred[i] & pool]
            i = min(ready, key=rank)
            result.append(i)
            pool.remove(i)
            for r in code[i].reads + code[i].writes:
                age[r] = None
        if t < len(fixed):
            j = fixed[t]
            result.append(j)
            for r in code[j].writes:
                age[r] = t if code[j].memory else None
    return result


def schedule(p, w, future, decoded, style, reverse):
    # Preserve the original D0 sequence. A tail with no local full wait
    # has to rely on a successor in both the input and output. Replay
    # independently rejects any invalid change at exits or loop edges.
    w = replace(
        w,
        due={i: k for i, k in w.due.items() if k < len(w.fixed) or i < w.original[-1]},
    )
    row = coverage.layout(w, "pinned")
    if not row:
        return
    fixed, lo, hi = row
    pos = {i: k for k, i in enumerate(fixed)}
    drains = [pos[i] for i in w.original]
    home = {i: bisect_left(fixed, i) for i in w.ops}
    target = home.copy() if style == "reuse" else hi.copy()
    if style in ("pack", "spread"):
        # Earliest outstanding deadline defines a shared assignment
        # point for every job already live at that boundary.
        cut = -1
        for i in sorted(w.ops, key=hi.get):
            if lo[i] > cut:
                cut = hi[i]
            target[i] = cut
    epochs = defaultdict(list)
    for i in w.ops:
        t = bisect_left(drains, target[i])
        if t < len(drains):
            epochs[drains[t]].append(i)
    edges = {}
    for d, group in epochs.items():
        need = future[fixed[d]]

        def clean(v, need=need):
            _, dst, src = decoded[v]
            return not need & (dst | ((src | dst) << 256))

        users = [i for i in group if i in decoded and not clean(i)]
        if not users:
            continue
        # Borrow from a later epoch, or rearrange within this one.
        # Keep jobs incident to a true consumer if the successor
        # cannot also be moved safely; replay rejects such conflicts.
        candidates = [
            i
            for i in w.ops
            if i in decoded
            and lo[i] <= d <= hi[i]
            and (target[i] >= d or i in group)
            and clean(i)
            and all(independent(p.code, u, i, decoded) for u in users)
        ]
        if candidates:
            edges[d] = sorted(
                candidates,
                key=lambda i: ((-1 if reverse else 1) * hi[i], abs(home[i] - d), i),
            )
    reserved = match(edges)
    if not reserved:
        return
    for d, i in reserved.items():
        target[i] = d
    # Move necessary predecessors with the reserved operations. Preserve
    # topological order inside ties and do not separate a dependent pair.
    anchors._tighten(w.ops, target, w.pred)
    if style == "spread":
        # Fill empty stationary gaps while retaining matched epochs.
        points = {}
        for i, t in target.items():
            k = bisect_left(drains, t)
            first = max(lo[i], drains[k - 1] + 1) if k else lo[i]
            last = min(hi[i], drains[k]) if k < len(drains) else hi[i]
            points[i] = (t, t) if reserved.get(t) == i else (first, last)
        target = coverage.fill(points, len(fixed), {}, True)
        anchors._tighten(w.ops, target, w.pred)
    groups = defaultdict(list)
    for i in w.ops:
        groups[target[i]].append(i)
    return ready_order(p.code, groups, fixed, w.pred, reserved)


def variants(p, loops, *, allowed=None, scopes=(), extra=(), limit=6):
    if (
        limit <= 0
        or not p.code
        or p.code[0].dep_mode != 2
        or not frontier.sortable(p.code)
    ):
        return
    if any(x.op == "s_waitcnt_depctr" and x.text != DRAIN for x in p.code):
        return
    validate(p, mandatory=True)
    try:
        decoded = _check(p, None)
    except ValueError:
        return
    if not decoded:
        return
    loops = tuple(loops)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    extra = tuple(extra)
    _, segs = g.ranges(p, loops, allowed, scopes, include_fences=True)
    pred = defaultdict(set)
    for e in extra:
        require(
            0 <= e.src < len(p.code)
            and 0 <= e.dst < len(p.code)
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid matching edge",
        )
        if not e.distance:
            pred[e.dst].add(e.src)
    future = frontier.future_accesses(p)
    waits = bridge.wait_view(p, fifo=True)
    windows = [
        (s, w)
        for s in segs
        if (w := anchors.window(p, s, future, waits, pred)) and w.original
    ]
    ids = list(range(len(p.code)))
    seen = {tuple(ids)}
    for reverse in (False, True):
        for style in ("reuse", "spread", "pack"):
            order = ids.copy()
            for s, w in windows:
                row = schedule(p, w, future, decoded, style, reverse)
                if row:
                    order[s.start : s.stop] = row
            if tuple(order) in seen:
                continue
            z = {
                "depctr": {
                    "merged_order": order,
                    "moves": {},
                    "limits": {},
                    "arithmetic": True,
                    "fifo": True,
                    "anchors": True,
                }
            }
            try:
                q = anchors.replay(
                    p, loops, z, allowed=allowed, scopes=scopes, extra=extra
                )
            except ValueError:
                continue
            seen.add(tuple(order))
            yield f"matching_{style}_{int(reverse)}", q, z
            if len(seen) > limit:
                return
