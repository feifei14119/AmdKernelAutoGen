"""Spread data-dependent consumers ahead of the next source clobber."""

from collections import defaultdict
from ..analysis import cfg, register_edges
from ..depctr import DRAIN, _analyse
from ..frontend import _expand_program
from ..core import require
from . import generations as g, anchors as a, bridge as b


def targets(p):
    # True consumers on any incoming path, including backedges. An edge
    # is a suggestion only and cannot authorize a single modified wait.
    old = defaultdict(set)
    for e in register_edges(p.code, cfg(p)[0]):
        if e.kind == "RAW" and g.vector(p.code[e.src]) and g.vector(p.code[e.dst]):
            u = p.code[e.src]
            old[e.dst].update(set(u.reads) - set(u.writes))
    return old


def place(p, w, old, spread, lead):
    # Build event deadlines for complete consumers. Avoid using the
    # memory latency or any fixed register grouping to select a cut.
    deadlines = {}
    for i in w.ops:
        if not old.get(i):
            continue
        for k, j in enumerate(w.fixed):
            if (
                k >= w.lo[i]
                and p.code[j].memory
                and old[i].intersection(p.code[j].writes)
            ):
                deadlines[i] = k
                break
    if not deadlines:
        return None
    hi = w.hi.copy()
    for i, d in deadlines.items():
        hi[i] = min(d, hi[i])
    a._tighten(w.ops, hi, w.pred)
    if any(hi[i] < w.lo[i] for i in w.ops):
        return None
    by = defaultdict(list)
    for i in w.ops:
        by[hi[i]].append(i)
    at = {}
    prev = 0
    for k, batch in sorted(by.items()):
        for t, i in enumerate(batch):
            start = max(w.lo[i], prev)
            if spread:
                at[i] = start + (k - start) * (2 * t + 1) // (2 * len(batch))
            else:
                at[i] = max(start, k - lead)
        prev = k
    out = defaultdict(list)
    for i in w.ops:
        at[i] = max([at[i]] + [at[j] for j in w.pred[i] if j in at])
        if at[i] > hi[i]:
            return None
        out[at[i]].append(i)
    # Keep all existing guards at their event gap, after the chosen work.
    result = []
    for k in range(len(w.fixed) + 1):
        result.extend(out[k])
        result.extend(j for j, cut in zip(w.original, w.slots) if cut == k)
        if k < len(w.fixed):
            result.append(w.fixed[k])
    if w.original:
        i = w.original[-1]
        last = max(k for k, j in enumerate(result) if j in w.ops)
        if result.index(i) < last:
            result.remove(i)
            result.insert(last, i)
    return result


def variants(p, loops, *, allowed, scopes, extra):
    if not p.code or p.code[0].dep_mode != 2 or not a.f.sortable(p.code):
        return
    if not a.allocation.direct_versions(p):
        return
    if any(x.op == "s_waitcnt_depctr" and x.text != DRAIN for x in p.code):
        return
    loops, scopes, extra = (
        tuple(loops),
        tuple(tuple(sorted(s)) for s in scopes),
        tuple(extra),
    )
    old = targets(p)
    if not old:
        return
    pred = defaultdict(set)
    for e in extra:
        require(
            0 <= e.src < len(p.code)
            and 0 <= e.dst < len(p.code)
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid relay edge",
        )
        if not e.distance:
            pred[e.dst].add(e.src)
    waits = b.wait_view(p, fifo=True)
    _, segs = g.ranges(
        p, loops, allowed, [sorted(s) for s in scopes], include_fences=True
    )
    future = a.f.future_accesses(p)
    windows = [(s, w) for s in segs if (w := a.window(p, s, future, waits, pred))]
    seen = set()
    for spread, lead in ((False, 0), (True, 0), (False, 1), (False, 2)):
        order = list(range(len(p.code)))
        for s, w in windows:
            row = place(p, w, old, spread, lead)
            if row:
                order[s.start : s.stop] = row
        if tuple(order) in seen or order == list(range(len(p.code))):
            continue
        seen.add(tuple(order))
        raw = _expand_program(p.render(order, flat=True))
        guards = sorted(_analyse(raw, None, True))
        proof = dict(
            depctr=dict(
                merged_order=order,
                moves={},
                limits={},
                arithmetic=True,
                fifo=True,
                anchors=True,
                repair=True,
            ),
            guards=guards,
        )
        try:
            child = a.replay(
                p, loops, proof, allowed=allowed, scopes=scopes, extra=extra
            )
        except ValueError:
            continue
        yield f"relay_{int(spread)}_{lead}", child, proof
