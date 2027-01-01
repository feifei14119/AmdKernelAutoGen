"""Order consumers against inherited FIFO ranks, then retime ordinary waits.

Keep vector slot counts and the fixed stream unchanged in the first pass.
Wait-only changes in the second pass preserve each region's outgoing queues.
"""

from dataclasses import replace
from ..core import digest, require
from . import (
    braid,
    bridge,
    demand_wait as dw,
    duplex as d,
    edge_lead,
    generations as g,
    lead_cut,
    loan,
    ready_gap,
)


def _costs(p, s, seed):
    """How much of each incoming FIFO must retire before each instruction?"""
    body, _ = d.split(p.code, s)
    req = {i: [] for i in body}
    for j, q in enumerate(seed):
        done = 0
        n = len(q)
        for i, events in zip(body, d._before(p.code, s, {})):
            for pair in events:
                done = max(done, min(n - pair[j], len(q)))
            x = p.code[i]
            if x.counter == d.COUNTERS[j]:
                n += 1
            req[i].append(
                next(
                    (k + 1 for k in range(done - 1, -1, -1) if d.conflict(p, q[k], x)),
                    0,
                )
            )
    return req


def _place(p, win, req, prior, lat, axis):
    s, ops, fixed, pred, lo, hi = win
    cuts = [0] + [i - s.start - k for k, i in enumerate(fixed)] + [len(ops)]
    a = {v: cuts[lo[v]] for v in ops}
    b = {v: cuts[hi[v] + 1] - 1 for v in ops}
    for (r, i, _, kind), n in prior.items():
        if kind != "use" or i not in a:
            continue
        floor = ops.index(i) - max(0, n - lat.get(r, n))
        if floor <= 0:
            continue
        words = set(p.code[r].writes)
        for v in ops:
            if v >= i and words.intersection(p.code[v].reads):
                a[v] = max(a[v], floor)
    for v in ops:
        for u in pred[v]:
            a[v] = max(a[v], a[u] + 1)
    for v in reversed(ops):
        for u in pred[v]:
            b[u] = min(b[u], b[v] - 1)
    pool = set(ops)
    top = [0, 0]
    pos = s.start
    for i, at in enumerate(ops):
        for j in range(pos, at):
            if j in req:
                top = [max(x, y) for x, y in zip(top, req[j])]
        pos = at + 1
        # The first saturated deadline prefix must consume this slot.
        limit = next(
            (k for k, v in enumerate(sorted(b[x] for x in pool), i) if k >= v), None
        )
        require(limit is not None, "no deadline")

        def key(x):
            more = tuple(max(0, u - v) for u, v in zip(req[x], top))
            return (sum(more) if axis is None else more[axis], sum(more), x)

        v = min(
            (v for v in pool if a[v] <= i <= b[v] <= limit and not pred[v] & pool),
            key=key,
        )
        top = [max(x, y) for x, y in zip(top, req[v])]
        pool.remove(v)
        yield at, v


def _profile(p, s, seed, active, *, plan=None):
    """Ideal or realized opportunity count per active inherited rank."""
    body, _ = d.split(p.code, s)
    work = [0]
    for i in body:
        work.append(work[-1] + int(g.vector(p.code[i])))

    def actual(seq, changes):
        count = list(map(len, seed))
        for k, events in enumerate(d._before(p.code, seq, changes)):
            for pair in events:
                yield k, tuple(c - n for c, n in zip(count, pair))
            if k < len(body) and p.code[body[k]].memory:
                count[d.COUNTERS.index(p.code[body[k]].counter)] += 1

    dues = (
        ((k, need) for k, _, _, need in d.demands(p, s, seed))
        if plan is None
        else actual(*plan)
    )
    out = {}
    for k, need in dues:
        for j, q in enumerate(seed):
            for r in range(min(need[j], len(q))):
                if not q[r].isdisjoint(active):
                    out.setdefault((j, r), work[k])
    return out


def _gain(base, new):
    if base.keys() != new.keys() or any(x > new[i] for i, x in base.items()):
        return -1
    return sum(new.values()) - sum(base.values())


def _context(p, loops, model, kw):
    ranges, old, lat, _ = ready_gap._context(p, loops, kw, model)
    active = {i for path in loops for i in path["positions"]}
    parts = []
    req = {}
    regs = []
    deficit = 0
    for s, seed in d.regions(p, loops, kw["allowed"], kw["scopes"]):
        if not any(not r.isdisjoint(active) for q in seed for r in q):
            continue
        body, tokens = d.split(p.code, s)
        if not tokens:
            continue
        require(len(s) <= 512, "long inherited region")
        # Every untouched region still counts against the whole-program
        # fixed-payload reference. Reclaiming its debt alone never qualifies.
        base = _profile(p, s, seed, active)
        debt = _gain(_profile(p, s, seed, active, plan=(s, {})), base)
        require(debt >= 0, "invalid inherited profile")
        deficit += debt
        if not base or sum(g.vector(p.code[i]) for i in body) < 2:
            continue
        if sum(1 for _ in d.demands(p, s, seed)) > 64:
            continue
        for r in ranges:
            piece = range(max(r.start, s.start), min(r.stop, s.stop))
            if piece:
                parts.append(piece)
        req.update(_costs(p, s, seed))
        regs.append((s, seed, base, debt))
    wins = (
        list(ready_gap._windows(p, parts, kw["extra"], lead_cut._Budget(None)))
        if regs
        else []
    )
    return active, parts, req, regs, wins, old, lat, deficit


def _motion(p, seq, parts, kw):
    require(
        all(
            i == v or g.vector(p.code[i]) and i in kw["allowed"]
            for i, v in enumerate(seq)
        ),
        "invalid vector slot",
    )
    for scope in kw["scopes"]:
        require({seq[i] for i in scope} == set(scope), "entry scope drift")
    bridge.check(p, seq, fifo=True)
    mid = g.replay(
        p, parts, seq, kw["extra"], arithmetic=True, bridge=True, partial=True
    )
    braid._queue_proof(
        p, mid, seq, {i for s in parts if seq[s.start : s.stop] != list(s) for i in s}
    )
    loan.verify_async(mid, range(256))
    return mid


def _audit(p, child, order, parts, prior, lat, paths, scopes):
    group = {i: s.start for s in parts for i in s if g.vector(p.code[i])}

    def uses(events, ids):
        out = {}
        for (r, i, cut, kind), n in events.items():
            if kind != "use":
                continue
            j = ids[i]
            key = (ids[r], (group[j],) if j in group else j, cut)
            require(key not in out, "ambiguous first use")
            out[key] = n
        return out

    before = uses(prior, range(len(p.code)))
    after = uses(edge_lead.audit(child, paths, scopes), order)
    require(
        before.keys() == after.keys()
        and all(after[k] >= min(n, lat.get(k[0], n)) for k, n in before.items()),
        "first use regression",
    )


def _build(p, loops, kw, ctx, seq, options, split):
    _, parts, _, _, _, prior, lat, debt = ctx
    selected = {}
    sites = []
    for s, base, n, fixed, cost in options:
        extra = n if split and len(sites) + n <= 256 else 0
        if not extra and not fixed:
            seq[s.start : s.stop] = s
            continue
        debt -= cost
        selected[s.start + len(sites)] = base
        sites.extend(s[:extra])
    require(selected, "no strict improvement")
    mid = _motion(p, seq, parts, kw)
    loc = {j: i for i, j in enumerate(seq)}
    args = dict(
        kw, extra=tuple(replace(e, src=loc[e.src], dst=loc[e.dst]) for e in kw["extra"])
    )
    neutral, paths, args = (
        dw.expand(mid, loops, sites, **args) if sites else (mid, loops, args)
    )
    order = list(range(len(neutral.code)))
    changes = {}
    gain = -debt
    lifted = {i for path in paths for i in path["positions"]}
    for s, seed in d.regions(neutral, paths, args["allowed"], args["scopes"]):
        if s.start not in selected:
            continue
        plan = d.plan(neutral, s, seed, (1, 1))
        require(plan is not None, "missing entry plan")
        delta = _gain(
            selected.pop(s.start), _profile(neutral, s, seed, lifted, plan=plan)
        )
        require(delta > 0, "entry rank regression")
        gain += delta
        order[s.start : s.stop], edits = plan
        changes.update(edits)
    require(not selected and gain > 0, "no net entry improvement")
    schedule = d._record(neutral, order, changes)
    child = d.replay(neutral, paths, schedule, **args)
    loan.verify_async(child, range(256))
    edit = dict(
        parent=digest(p.source), order=seq, sites=sites, schedule=schedule, gain=gain
    )
    ids = dw.insertion_order(mid, edit)
    projected = [seq[ids[i]] if ids[i] >= 0 else -1 for i in order]
    _audit(p, child, projected, parts, prior, lat, paths, args["scopes"])
    return child, edit, (mid, neutral, paths)


def _options(p, ctx, seq, mid):
    active, _, _, regs, _, _, _, _ = ctx
    for s, seed, base, debt in regs:
        if seq[s.start : s.stop] == list(s):
            continue
        jobs = list(d.demands(mid, s, seed))
        if len(jobs) <= 64:
            ideal = _gain(base, _profile(mid, s, seed, active))
            if ideal > 0:
                plan = d.plan(mid, s, seed, (1, 1))
                fixed = (
                    _gain(base, _profile(mid, s, seed, active, plan=plan))
                    if plan
                    else -1
                )
                extra = (
                    max(0, len(jobs) - len(d.split(p.code, s)[1]))
                    if fixed < ideal
                    else 0
                )
                if fixed > 0 or extra:
                    yield s, base, extra, fixed > 0, debt
                    continue
        seq[s.start : s.stop] = s


def _candidates(p, loops, model, allowed, scopes, extra):
    if allowed is None or not scopes:
        return
    loops = tuple(loops)
    kw = ready_gap._args(allowed, scopes, extra)
    if not kw["scopes"]:
        return
    try:
        ctx = _context(p, loops, model, kw)
    except (ValueError, KeyError, lead_cut._Stop, OverflowError):
        return
    _, parts, req, _, wins, old, lat, _ = ctx
    tried = set()
    seen = set()
    for name, axis in (("even", None), ("vm", 0), ("lgkm", 1)):
        seq = list(range(len(p.code)))
        try:
            for win in wins:
                for i, v in _place(p, win, req, old, lat, axis):
                    seq[i] = v
            if tuple(seq) in tried or seq == list(range(len(seq))):
                continue
            tried.add(tuple(seq))
            mid = _motion(p, seq, parts, kw)
            options = list(_options(p, ctx, seq, mid))
        except (ValueError, lead_cut._Stop):
            continue
        for split in (False, True):
            if not options or split and not any(x[2] for x in options):
                continue
            try:
                child, z, stages = _build(p, loops, kw, ctx, seq.copy(), options, split)
            except (ValueError, lead_cut._Stop):
                continue
            if child.source in seen:
                continue
            seen.add(child.source)
            yield name + ("_split" if split else "_reuse"), child, z, stages


def variants(p, loops, model, *, allowed, scopes, extra=(), limit=2):
    if limit <= 0:
        return
    for name, q, z, (_, _, paths) in _candidates(
        p, loops, model, allowed, scopes, extra
    ):
        yield name, q, z, paths
        limit -= 1
        if limit <= 0:
            break


def replay(p, loops, model, edit, *, allowed, scopes, extra=()):
    for _, child, z, stages in _candidates(p, loops, model, allowed, scopes, extra):
        if edit == z and digest(edit) == digest(z):
            return child, stages
    raise ValueError("entry proof drift")
