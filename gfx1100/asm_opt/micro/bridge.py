"""Coalesce independent vector work across stationary request and wait streams."""

from bisect import bisect_left
from collections import defaultdict
from functools import lru_cache
from ..analysis import cfg, requests
from ..core import require
from ..depctr import DRAIN, mask, validate
from . import generations as g, frontier as f, allocation, sync


def fence(x):
    return x.op in sync.FENCES


def blocked(p, waits, i, j):
    """A register payload may not become an early asynchronous consumer."""
    x = p.code[j]
    if not sync.can_cross(p.code[i], x):
        return True
    if j < i:
        return False
    w = waits[i]
    return w.get("opaque") or any(
        set(p.code[k].writes).intersection(x.reads + x.writes)
        or set(p.code[k].reads).intersection(x.writes)
        for k in w["possible"]
    )


def _partial_va(code):
    return any(x.op == "s_waitcnt_depctr" and x.text != DRAIN for x in code)


def wait_view(p, *, fifo=False):
    # Snapshot all CFG inputs, not just the assembly string. Analysis may
    # run on synthetic programs. No mutable collection escapes a cache hit.
    # A causal VA proof must see the actual source, descriptor and ABI.
    # Never substitute a source-free queue cache for this proof.
    if fifo and _partial_va(p.code) and allocation.direct_versions(p):
        validate(p, mandatory=True)
    rows = _snapshot(tuple(p.code), tuple(sorted(p.labels.items())),
                     frozenset(p.boundaries), fifo)
    return {i: dict(limits=dict(limits), possible=list(ids),
                    **({"opaque":opaque} if opaque else {}))
            for i, limits, ids, opaque in rows}


@lru_cache(maxsize=24)
def _snapshot(code, labels, boundaries, fifo):
    from ..frontend import Program

    p = Program("", [], code, dict(labels), boundaries)
    return tuple(
        (i, tuple(w["limits"].items()), tuple(w["possible"]), w.get("opaque", 0))
        for i, w in _view(p, fifo).items()
    )


def _view(p, fifo):
    """Only for a stationary non-vector skeleton. Never change the shared DAG.

    The queue is sampled *before* each fence. A partial wait can justify a
    later crossing, never a crossing of itself. Keep every unknown counter's
    may-set and every opaque bit, including on paths through a loop header.
    """
    waits = requests(p.code, cfg(p)[0])
    if not fifo or not allocation.direct_versions(p):
        return waits
    from .ladder import _incoming

    # Partial VA was already validated on the concrete source before lookup.
    if not _partial_va(p.code):
        validate(p, mandatory=True)
    for counter in ("vm", "lgkm"):
        incoming = _incoming(p, counter)
        for i, w in waits.items():
            if not fence(p.code[i]) or w.get("opaque") or incoming.get(i) is None:
                continue
            if any(n > 63 for n in w["limits"].values()):
                continue
            possible = set().union(*incoming[i])
            w["possible"] = [
                j for j in w["possible"]
                if p.code[j].counter != counter or j in possible
            ]
    return waits


def check(p, order, *, fifo=False):
    """Replay all inversions against unmodified all-path queue identities."""
    require(sorted(order) == list(range(len(p.code))), "invalid bridge order")
    waits = wait_view(p, fifo=fifo)
    pos = {i: j for j, i in enumerate(order)}
    require(
        [j for j in order if not g.vector(p.code[j])]
        == [i for i, x in enumerate(p.code) if not g.vector(x)],
        "moved fixed stream",
    )
    fences = [i for i in waits if fence(p.code[i])]
    moved = [pos[i] for i in fences]
    for j, x in enumerate(p.code):
        if not g.vector(x):
            continue
        a, b = sorted((bisect_left(fences, j), bisect_left(moved, pos[j])))
        for i in fences[a:b]:
            require(not blocked(p, waits, i, j), "unproved asynchronous crossing")


def plan(p, seg, future, waits, extra):
    code = p.code
    ops = [i for i in seg if g.vector(code[i])]
    fixed = [i for i in seg if not g.vector(code[i])]
    drains = [k for k, i in enumerate(fixed) if code[i].text == DRAIN]
    guards = [i for i in fixed if fence(code[i])]
    if not ops or not guards or not drains:
        return None
    pred = f.predecessors(code, seg)
    for i in seg:
        pred[i].update(j for j in extra[i] if j in seg)
    for i in guards:
        for j in ops:
            if blocked(p, waits, i, j):
                pred[max(i, j)].add(min(i, j))
    # A cut denotes the gap immediately before fixed[cut].
    slot = {i: k for k, i in enumerate(fixed)}
    lo = {j: 0 for j in ops}
    hi = {j: len(fixed) for j in ops}
    for i in ops:
        x = code[i]
        effect = mask(x.text.split(",")[0]) | (mask(x.text) << 256)
        if effect & future[seg.stop - 1]:
            hi[i] = drains[-1]
    for i in seg:
        for j in pred[i]:
            if i in lo:
                lo[i] = max(lo[i], slot[j] + 1 if j in slot else lo[j])
            elif j in hi:
                at = slot[i]
                if code[i].memory:
                    # Reuse needs a complete drain after the last conflicting ALU.
                    d = bisect_left(drains, at) - 1
                    if d < 0:
                        return None
                    at = drains[d]
                hi[j] = min(hi[j], at)
    for i in reversed(ops):
        if hi[i] < lo[i]:
            return None
        for j in pred[i]:
            if j in hi:
                hi[j] = min(hi[j], hi[i])
    return ops, fixed, drains, lo, hi, pred


def drain_groups(layout):
    ops, fixed, drains, lo, hi, pred = layout
    # Minimum stabbing set of closed intervals between consecutive drains.
    ends = drains + [len(fixed)]
    groups = []
    slot = {}
    for j in sorted(ops, key=hi.get):
        left, right = (bisect_left(drains, x) for x in (lo[j], hi[j]))
        if not groups or groups[-1] < left:
            groups.append(right)
        slot[j] = groups[-1]
    return slot, ends


def place(layout, style):
    ops, fixed, drains, lo, hi, pred = layout
    slot, ends = drain_groups(layout)
    buckets = defaultdict(list)
    assigned = {}
    for i in ops:
        k = slot[i] if style != "ready" else bisect_left(drains, lo[i])
        a = max(lo[i], drains[k - 1] + 1 if k else 0)
        b = min(hi[i], ends[k])
        at = a if style != "late" else b
        at = max([at] + [assigned[j] for j in pred[i] if j in assigned])
        if at > b:
            return None
        assigned[i] = at
        buckets[at].append(i)
    out = []
    for k, i in enumerate(fixed):
        out.extend(buckets[k])
        out.append(i)
    return out + buckets[len(fixed)]


def variants(p, loops, *, allowed=None, scopes=(), extra=(), limit=24, fifo=False, model=None, fixed_only=False, rotation=False, shelter=False, scheduler=None):
    if (
        limit <= 0
        or (rotation or shelter) and fixed_only
        or rotation and shelter
        or not p.code
        or p.code[0].dep_mode != 2
        or not f.sortable(p.code)
        or not allocation.direct_versions(p)
    ):
        return
    validate(p, mandatory=True)
    extra = tuple(extra)
    preds = defaultdict(set)
    for edge in extra:
        require(
            0 <= edge.src < len(p.code)
            and 0 <= edge.dst < len(p.code)
            and (edge.distance > 0 or edge.distance == 0 and edge.src < edge.dst),
            "invalid bridge edge",
        )
        if not edge.distance:
            preds[edge.dst].add(edge.src)
    loops = tuple(loops)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    active, segments = g.ranges(p, loops, allowed, scopes, include_fences=True)
    emitted = 0
    seen = set()

    def assignments():
        if shelter:
            from .shelter import plans

            yield "plain", []
            yield from plans(p, loops, segments)
            return
        if rotation:
            from .rotation import plans

            yield from plans(p, loops, segments)
            return
        yield "fixed", []
        if not fixed_only:
            for kind in ("fresh", "flex"):
                yield kind, g.split(p, loops, active, segments, scopes, prefer_bank=kind == "flex")

    for kind, runs in assignments():
        if kind not in ("fixed", "plain") and not runs:
            continue
        try:
            if rotation or shelter and runs:
                from .rotation import targets
                if shelter:
                    from .shelter import prove
                else:
                    from .rotation import prove
                from .loan import verify_async

                base, change = prove(p, loops, segments, runs)
            else:
                base, change = g.recolor(p, runs)
                validate(base, mandatory=True)
        except ValueError:
            continue
        if base.source in seen:
            continue
        seen.add(base.source)
        for name, child, proof in _orders(base, segments, extra, preds, loops, model, fifo=fifo, sheltered=shelter, scheduler=scheduler):
            if change:
                order = proof["depctr"]["merged_order"]
                try:
                    check(p, order, fifo=fifo)
                    f.verify_arithmetic(p.code, order, bridge=True)
                    if rotation or shelter:
                        verify_async(child, targets(runs))
                except ValueError:
                    continue
                proof["allocation"] = change
                name += "_" + kind
                proof["depctr"]["merge_width"] = name
            if fifo:
                name = name.replace("frontier_bridge_", "frontier_bridge_fifo_", 1)
                proof["depctr"].update(fifo=True, merge_width=name)
            yield name, child, proof
            emitted += 1
            if emitted >= limit:
                return


def _orders(p, segments, extra, preds, loops, model, *, fifo=False, sheltered=False, scheduler=None):
    future = f.future_accesses(p)
    waits = wait_view(p, fifo=fifo)
    plans = [(s, v) for s in segments if (v := plan(p, s, future, waits, preds))]
    seen = set()
    def orders():
        from .cadence import proposals

        if scheduler:
            yield from scheduler(p, loops, plans, model)
            return
        if sheltered:
            from .shelter import place as cover

            for front in (True, False):
                order = list(range(len(p.code)))
                for s, v in plans:
                    seq = cover(v, p.code, front)
                    if seq:
                        order[s.start:s.stop] = seq
                yield f"cover_{int(front)}", order
            return

        for style in ("early", "late", "ready"):
            order = list(range(len(p.code)))
            for s, v in plans:
                seq = place(v, style)
                if seq:
                    order[s.start : s.stop] = seq
            yield style, order
        yield from proposals(p, loops, plans, model)

    for style, order in orders():
        if tuple(order) in seen or all(i == j for i, j in enumerate(order)):
            continue
        seen.add(tuple(order))
        try:
            check(p, order, fifo=fifo)
            child = g.replay(p, segments, order, extra, arithmetic=True, bridge=True)
        except ValueError:
            continue
        name = "frontier_bridge_" + style
        yield name, child, dict(
            depctr=dict(
                moves={},
                limits={},
                merged_order=order,
                merge_width=name,
                arithmetic=True,
                bridge=True,
            )
        )
