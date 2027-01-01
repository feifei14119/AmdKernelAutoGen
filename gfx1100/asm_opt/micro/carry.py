"""Assign real arithmetic successors across consecutive release points.

All original waits survive in every proposal. Only the separate full-CFG
witness verifier can authorise narrower waits. No timing assumptions.
"""

from bisect import bisect_left
from collections import defaultdict
from dataclasses import replace

from ..causal_war import _check, independent
from ..core import require
from ..depctr import DRAIN, _effects, validate
from . import anchors, bridge, coverage, frontier, lead_cut, matching
from . import generations as g


def assignment(rows):
    """Cover every row at minimum cost, returning the row per column or -1."""
    n = len(rows)
    m = max((j + 1 for row in rows for j in row), default=0)
    u = [0] * (n + 1)
    v = [0] * (m + 1)
    owners = [0] * (m + 1)
    path = [0] * (m + 1)
    for i in range(1, n + 1):
        owners[0] = i
        j = 0
        free = {}
        seen = set()
        while owners[j]:
            seen.add(j)
            a = owners[j]
            for b, cost in rows[a - 1].items():
                if b + 1 in seen:
                    continue
                alt = cost - u[a] - v[b + 1]
                if b + 1 not in free or alt < free[b + 1]:
                    free[b + 1] = alt
                    path[b + 1] = j
            if not free:
                return None
            j = min(free, key=free.get)
            delta = free.pop(j)
            for x in seen:
                u[owners[x]] += delta
                v[x] -= delta
            for x in free:
                free[x] -= delta
        while j:
            prev = path[j]
            owners[j] = owners[prev]
            j = prev
    return [x - 1 for x in owners[1:]]


def path(cuts, lo, hi, candidates):
    # A skipped interval between adjacent active guards cannot contain
    # any trapped arithmetic. A carry can cross if its source operands are
    # safe through the next active guard, including intermediate requests.
    n = len(cuts)
    L = {i: bisect_left(cuts, lo[i]) for i in lo}
    H = {i: bisect_left(cuts, hi[i]) for i in hi}
    best = {-1: (0, 0, ())}
    for endpoint in range(n + 1):
        choices = []
        for prev, (drain, count, chain) in best.items():
            if prev < 0 and endpoint > 0:
                continue
            if any(L[i] > prev and H[i] < endpoint for i in lo):
                continue
            missing = prev >= 0 and not candidates(prev, endpoint)
            choices.append((drain + int(missing), count + 1, chain + (endpoint,)))
        if choices:
            best[endpoint] = min(choices)
    return best[n][2][:-1]


def first_reads(code, s, loaded):
    # Penalize earlier first uses for every incoming or locally
    # produced memory word. An intervening definition starts a new version.
    first = {}
    floors = {}
    for i in s:
        x = code[i]
        if g.vector(x):
            floors[i] = max(
                (first.setdefault(r, i) for r in x.reads if r in loaded), default=-1
            )
        for r in x.writes:
            if x.memory:
                first.pop(r, None)
            else:
                first[r] = -1
    return floors


def pinned(w):
    # A tail with no local full guard can rely on an external successor
    # only if the full CFG replay verifies the actual schedule.

    w = replace(
        w,
        due={i: k for i, k in w.due.items() if k < len(w.fixed) or i < w.original[-1]},
    )
    return coverage.layout(w, "pinned")


def restrict(fixed, gaps, lo, hi, protected):
    """Keep a contributing job between each known request/wait pair.

    Out-of-span or wrapped intervals have a single local endpoint.
    A separate global rank test checks the rendered permutation.
    """
    partners, requests = protected
    pos = {j: i for i, j in enumerate(fixed)}
    for j, t in pos.items():
        bounds = [pos.get(k, -1) for k in partners.get(j, ())]
        if not bounds:
            continue
        # If j is a request, its successors come from the wait table.
        # If j is a wait, its predecessors are the contributing requests.
        if j in requests:
            stop = max((b if b > t else len(fixed)) for b in bounds)
            for i, gap in gaps.items():
                if t < gap <= stop:
                    lo[i] = max(lo[i], t + 1)
        else:
            start = min((a if a < t else -1) for a in bounds)
            for i, gap in gaps.items():
                if start < gap <= t:
                    hi[i] = min(hi[i], t)


def proposal(p, w, needs, decoded, effects, floors, style, protected=None):
    layout = pinned(w)
    if not layout:
        return
    fixed, lo, hi = layout
    jobs = [i for i in w.ops if i in decoded]
    if len(jobs) < 2 or len(jobs) > 128:
        return
    pos = {i: k for k, i in enumerate(fixed)}
    drains = [pos[d] for d in w.original]
    gaps = {i: bisect_left(fixed, i) for i in w.ops}
    if protected is not None:
        restrict(fixed, gaps, lo, hi, protected)
        anchors._tighten(w.ops, hi, w.pred)
    target = gaps.copy()
    m = len(drains)
    if m > 64:
        return
    # Distinct costs ensure a single missed reservation costs more than
    # any movement. Earlier first use dominates all displacement costs.
    scale = m * len(fixed) + 1
    miss = scale * (m * len(p.code) + 1)

    def successor(u, i):
        kind, dst, _ = decoded[u]
        other, out, src = decoded[i]
        return u != i and (
            (kind == other and (bool(src & dst) if kind == "word" else dst == out))
            or independent(p.code, u, i, decoded)
        )

    prior = {i: {u for u in jobs if successor(u, i)} for i in jobs}
    table = {}

    def candidates(j, k):
        # Consecutive D1s without a fresh operation cannot release a
        # residual reader. Include every memory effect through the next
        # selected guard. DAG propagation can change the selected jobs,
        # so these are only matching edges, not certificates.

        if (j, k) in table:
            return table[j, k]
        d = drains[j]
        end = drains[k] if k < m else len(fixed)
        until = needs[fixed[d]]
        for z in fixed[d + 1 : end]:
            until |= effects[z][1]
        forced = {
            i
            for i in jobs
            if lo[i] > (drains[j - 1] if j else -1)
            and hi[i] <= d
            and effects[i][0] & until
        }
        row = {}
        for slot, i in enumerate(jobs):
            if (
                not lo[i] <= d <= hi[i]
                or until & effects[i][0]
                or not prior[i]
                or not forced <= prior[i]
            ):
                continue
            early = max(0, floors[i] - fixed[d])
            row[slot] = early * scale + abs(gaps[i] - d)
        table[j, k] = row
        return row

    # Even an originally empty first cut may discharge the previous
    # iteration's reader if an in-scope successor can move before it.
    active = tuple(range(m)) if style == "all" else path(drains, lo, hi, candidates)
    if not active:
        return
    if style != "all":
        for i in w.ops:
            options = []
            for j in (*active, m):
                left = drains[j - 1] + 1 if j else 0
                right = drains[j] if j < m else len(fixed)
                if left <= hi[i] and lo[i] <= right:
                    options.append(min(right, max(left, gaps[i])))
            target[i] = min(options, key=lambda v: abs(v - gaps[i]))
    count = len(active)
    # A private dummy column represents no reservation. It never emits ISA.
    cost = [
        {**candidates(j, k), len(jobs) + t: miss}
        for t, (j, k) in enumerate(zip(active, (*active[1:], m)))
    ]
    sol = assignment(cost)
    if not sol:
        return
    reserved = {
        drains[active[k]]: jobs[i]
        for i, k in enumerate(sol[: len(jobs)])
        if 0 <= k < count
    }
    if not reserved:
        return
    for d, i in reserved.items():
        target[i] = d
    anchors._tighten(w.ops, target, w.pred)
    groups = defaultdict(list)
    for i in w.ops:
        groups[target[i]].append(i)
    seq = matching.ready_order(p.code, groups, fixed, w.pred, reserved)
    return dict(zip(sorted(fixed + w.ops), seq, strict=True))


def retime(p, windows, order, partners):
    """Keep arithmetic order and its rank at every D0.

    C[j] counts arithmetic before stationary event j. For original count
    R[j], lost opportunities on an edge a -> b are the positive part of
    (C[a]-R[a]) - (C[b]-R[b]). A threshold cut minimizes their sum,
    then total movement. No guarantee that every deficit can be zero.
    """
    graph = lead_cut._Cut(lead_cut._Budget(None))
    slots = {}
    tables = []
    for span, w, _ in windows:
        layout = pinned(w)
        if not layout:
            continue
        fixed, lo, hi = layout
        jobs = [i for i in order[span.start : span.stop] if i in lo]
        rank = {i: k for k, i in enumerate(order[span.start : span.stop])}
        prev = graph.zero
        for k, j in enumerate(fixed):
            at = rank[j] - k
            left = max((i + 1 for i, x in enumerate(jobs) if hi[x] <= k), default=0)
            right = min((i for i, x in enumerate(jobs) if lo[x] > k), default=len(jobs))
            if not left <= at <= right:
                raise lead_cut._Stop
            if p.code[j].text == DRAIN:
                left = right = at
            v = graph.var(left, right)
            slots[j] = (v, j - span.start - k)
            graph.arc(prev, v, 0)
            graph.arc(v, graph.zero, -at, 1)
            graph.arc(graph.zero, v, at, 1)
            prev = v
        tables.append((span, fixed, jobs))
    for a, b in sorted(partners):
        x, m = slots.get(a, (graph.zero, 0))
        y, n = slots.get(b, (graph.zero, 0))
        graph.arc(x, y, n - m, len(p.code) ** 2 + 1)
    val = graph.solve()
    out = order.copy()
    for span, fixed, jobs in tables:
        row = []
        k = 0
        for j in fixed:
            n = val(slots[j][0])
            row.extend(jobs[k:n])
            k = n
            row.append(j)
        row.extend(jobs[k:])
        out[span.start : span.stop] = row
    return out


def variants(
    p, loops, *, allowed=None, scopes=(), extra=(), limit=4, preserve_lead=False
):
    """Produce bounded, replayable full-wait parents only.

    preserve_lead enforces no fewer arithmetic opportunities between
    every recognized request/wait pair. No elapsed-time claims follow.
    """
    if limit <= 0 or len(p.code) > 8192:
        return
    if not p.code or p.code[0].dep_mode != 2 or not frontier.sortable(p.code):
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
            "invalid carry edge",
        )
        if not e.distance:
            pred[e.dst].add(e.src)
    ids = list(range(len(p.code)))
    effects = _effects(p.code, ids)
    needs = frontier.future_accesses(p)
    loaded = {r for x in p.code if x.memory for r in x.writes}
    waits = bridge.wait_view(p, fifo=True)
    partners = set()
    for i, event in waits.items():
        for j in event["possible"]:
            if p.code[j].counter in event["limits"] and p.code[j].memory:
                partners.add((j, i))
    if (
        len(segs) > 256
        or sum(len(s) ** 2 for s in segs) > 2000000
        or len(partners) > 100000
    ):
        return
    windows = [
        (s, w, first_reads(p.code, s, loaded))
        for s in segs
        if (w := anchors.window(p, s, needs, waits, pred)) and w.original
    ]
    seen = {tuple(ids)}
    protected = None
    if preserve_lead:
        by_event = defaultdict(list)
        for a, b in partners:
            by_event[a].append(b)
            by_event[b].append(a)
        protected = by_event, {a for a, b in partners}
    for mode in ("all",) if preserve_lead else ("all", "head"):
        order = ids.copy()
        for _, w, floors in windows:
            edits = proposal(p, w, needs, decoded, effects, floors, mode, protected)
            if edits:
                for j, i in edits.items():
                    order[j] = i
        if preserve_lead:
            mode = "hold"
        orders = [(mode, order)]
        try:
            if not preserve_lead:
                orders.append((mode + "_lead", retime(p, windows, order, partners)))
        except lead_cut._Stop:
            pass
        for style, order in orders:
            if tuple(order) in seen:
                continue
            if preserve_lead:
                position = {j: i for i, j in enumerate(order)}
                if any(position[b] - b < position[a] - a for a, b in partners):
                    continue
            edit = {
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
                child = anchors.replay(
                    p, loops, edit, allowed=allowed, scopes=scopes, extra=extra
                )
            except ValueError:
                continue
            seen.add(tuple(order))
            yield f"carry_{style}", child, edit
            limit -= 1
            if limit <= 0:
                return
