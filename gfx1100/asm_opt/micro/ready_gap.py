"""Cover cyclic holes by moving independent arithmetic past a blocked head."""

from collections import defaultdict
from heapq import heappop, heappush
from ..core import digest, require
from ..depctr import DRAIN, _effects, war_proof
from .witness import ONE
from . import (
    bridge,
    edge_lead as edge,
    frontier,
    gap_cover as gap,
    generations as g,
    lead_cut,
    braid,
    loan,
)


def _windows(p, parts, extra, budget):
    """Keep fixed stream identity and real D1 proof obligations.

    Original witness arcs are only proposal constraints. Never assume a
    barrier or a partial guard has drained all readers in the child.
    """
    code = p.code
    waiting = bridge.wait_view(p, fifo=True)
    future = frontier.future_accesses(p)
    effects = _effects(code, range(len(code)))
    groups = defaultdict(set)
    for e in extra:
        if not e.distance:
            groups[e.dst].add(e.src)
    for row in war_proof(p):
        for w in row["witnesses"]:
            v = w.get("successor", w.get("consumer"))
            if v is not None and row["reader"] < v < w["wait"]:
                groups[v].add(row["reader"])
                groups[w["wait"]].add(v)
    for s in parts:
        ops = [i for i in s if g.vector(code[i])]
        if not ops:
            continue
        if len(s) > 512:
            raise lead_cut._Stop
        budget.check(len(s) ** 2)
        fixed = [i for i in s if not g.vector(code[i])]
        slot = {i: k for k, i in enumerate(fixed)}
        pred = frontier.predecessors(code, s)
        for i in s:
            pred[i].update(j for j in groups[i] if j in s)
        for i in fixed:
            if bridge.fence(code[i]):
                for v in ops:
                    if bridge.blocked(p, waiting, i, v):
                        pred[max(i, v)].add(min(i, v))
            if code[i].text in (DRAIN, ONE):
                pred[i].update(v for v in ops if v < i and effects[v][0] & future[i])
        if (
            s.stop < len(code)
            and code[s.stop].op == "s_waitcnt_depctr"
            and code[s.stop].text != DRAIN
        ):
            pred[ops[-1]].update(ops[:-1])
        lo = dict.fromkeys(ops, 0)
        hi = dict.fromkeys(ops, len(fixed))
        for i in s:
            for j in pred[i]:
                if i in lo:
                    lo[i] = max(lo[i], slot[j] + 1 if j in slot else lo[j])
                elif j in hi:
                    hi[j] = min(hi[j], slot[i])
        for i in reversed(ops):
            for j in pred[i]:
                if j in hi:
                    hi[j] = min(hi[j], hi[i])
        yield s, ops, fixed, {i: pred[i] & lo.keys() for i in ops}, lo, hi


def _hall(win, slots, arcs):
    s, ops, fixed, pred, lo, hi = win
    for k, i in enumerate(fixed):
        b = i - s.start - k
        low = sum(hi[v] <= k for v in ops)
        high = sum(lo[v] <= k for v in ops)
        slots[i] = low - b, high - b, b
        if k:
            a = fixed[k - 1]
            arcs.append((a, i, slots[a][2] - b))
    # C[r]-C[l-1] >= number of jobs confined to [l,r]. End intervals
    # already constrain the boxes. Only tight endpoint coordinates matter.
    for l in sorted(set(lo.values()) - {0}):
        a = fixed[l - 1]
        count = 0
        for r in sorted(hi[v] for v in ops if lo[v] >= l and hi[v] < len(fixed)):
            count += 1
            b = fixed[r]
            amount = slots[a][2] - slots[b][2] + count
            if slots[a][1] + amount > slots[b][0]:
                arcs.append((a, b, amount))


def _place(win, at, floors):
    """Intersect fixed slot windows with first-use ranks.

    Propagate strict unit precedence in both directions. Along each arc
    the earlier job now has both a lower release and an earlier deadline,
    so EDF cannot select its successor first.
    """
    s, ops, fixed, pred, lo, hi = win
    cuts = [0] + [at[i] for i in fixed] + [len(ops)]
    a = {v: max(cuts[lo[v]], floors.get(v, 0)) for v in ops}
    b = {v: cuts[hi[v] + 1] - 1 for v in ops}
    for v in ops:
        for u in pred[v]:
            a[v] = max(a[v], a[u] + 1)
    for v in reversed(ops):
        for u in pred[v]:
            b[u] = min(b[u], b[v] - 1)
    waiting = sorted(ops, key=a.get)
    order = []
    heap = []
    n = 0
    for i in range(len(ops)):
        while n < len(ops) and a[waiting[n]] <= i:
            v = waiting[n]
            heappush(heap, (b[v], v))
            n += 1
        require(heap and heap[0][0] >= i, "infeasible release rank")
        order.append(heappop(heap)[1])
    out = []
    for k, i in enumerate(fixed):
        out.extend(order[cuts[k] : cuts[k + 1]])
        out.append(i)
    return out + order[cuts[-2] :]


def _schedule(p, parts, kw, old, lat, rows, slack):
    budget = lead_cut._Budget(None)
    wins = list(_windows(p, parts, kw["extra"], budget))
    slots = {}
    arcs = []
    jobs = {}
    for win in wins:
        _hall(win, slots, arcs)
        for k, v in enumerate(win[1]):
            jobs[v] = (k, win[1])
    first = []
    for (r, i, _, kind), n in old.items():
        diff = gap._target(r, n, kind, lat, slack) - n
        if i in jobs:
            k, ops = jobs[i]
            first.append((r, i, k + diff, ops))
        arcs.append((r, i, diff))
    at = gap._solve(p, kw, rows, budget, slots, arcs)
    floors = defaultdict(int)
    for r, i, k, ops in first:
        minimum = k + (at[r] - slots[r][2] if r in at else 0)
        if minimum <= 0:
            continue
        words = set(p.code[r].writes)
        for v in ops:
            if v >= i and not words.isdisjoint(p.code[v].reads):
                floors[v] = max(floors[v], minimum)
    seq = list(range(len(p.code)))
    for win in wins:
        s = win[0]
        seq[s.start : s.stop] = _place(win, at, floors)
    return seq


def _prove(p, loops, kw, parts, old, lat, rows, slack, seq):
    require(
        type(seq) is list
        and type(slack) is int
        and slack in (0, 1)
        and all(type(i) is int for i in seq)
        and sorted(seq) == list(range(len(p.code))),
        "invalid ready schedule",
    )
    moved = {i for i, j in enumerate(seq) if i != j}
    require(moved and moved <= kw["allowed"], "ready schedule outside core")
    for scope in kw["scopes"]:
        require({seq[i] for i in scope} == set(scope), "ready scope drift")
        moved.difference_update(scope)
    require(not moved, "ready schedule outside scope")
    vectors = [i for i in seq if g.vector(p.code[i])]
    require(
        vectors != sorted(vectors)
        or any(i != j and p.code[j].text == ONE for i, j in enumerate(seq)),
        "already a stable cover",
    )
    bridge.check(p, seq, fifo=True)
    q = g.replay(p, parts, seq, kw["extra"], arithmetic=True, bridge=True, partial=True)
    braid._queue_proof(
        p, q, seq, {i for s in parts if seq[s.start : s.stop] != list(s) for i in s}
    )
    loan.verify_async(q, range(256))
    before = list(map(gap._peak, rows))
    after = list(map(gap._peak, gap._rows(q, loops)))
    require(after < before and after[1] <= before[1], "no smaller gap")
    # A different independent vector in the same uninterrupted segment
    # may read the same return first. Keep request, cut, consumer segment
    # and minimum opportunity floor. Reject ambiguous merged endpoints.
    group = {v: s.start for s in parts for v in s if g.vector(p.code[v])}

    def key(i):
        return (group[i],) if i in group else i

    audited = edge.audit(q, loops, kw["scopes"])
    actual = {(seq[i], key(seq[j]), k, m): d for (i, j, k, m), d in audited.items()}
    require(len(actual) == len(audited) == len(old), "ambiguous first use")
    loss = 0
    for (r, i, k, kind), n in old.items():
        v = actual.pop((r, key(i), k, kind), -1)
        require(v >= gap._target(r, n, kind, lat, slack), "shortened lead")
        loss += max(0, min(lat.get(r, n), n) - v)
    require(not actual, "first endpoint drift")
    return q, dict(
        parent=digest(p.source),
        order=seq,
        before=before,
        after=after,
        slack=slack,
        loss=loss,
    )


def _context(p, loops, kw, model):
    _, old, lat = edge._check(p, loops, kw, model)
    _, parts = g.ranges(
        p, loops, kw["allowed"], kw["scopes"], include_fences=True, include_partial=True
    )
    require(
        all(
            p.code[i].op != "s_waitcnt_depctr" or p.code[i].text in (ONE, DRAIN)
            for s in parts
            for i in s
        ),
        "unknown partial wait",
    )
    return parts, old, lat, gap._rows(p, loops)


def _args(allowed, scopes, extra):
    return dict(
        allowed=set(allowed),
        scopes=tuple(tuple(sorted(s)) for s in scopes),
        extra=tuple(extra),
    )


def replay(p, loops, model, edit, *, allowed, scopes, extra=()):
    loops = tuple(loops)
    kw = _args(allowed, scopes, extra)
    require(isinstance(edit, dict), "missing ready proof")
    try:
        ctx = _context(p, loops, kw, model)
    except (KeyError, lead_cut._Stop, OverflowError) as ex:
        raise ValueError("unsupported model") from ex
    q, proof = _prove(p, loops, kw, *ctx, edit.get("slack"), edit.get("order"))
    require(edit == proof and digest(edit) == digest(proof), "ready proof drift")
    return q


def variants(p, loops, model, *, allowed, scopes, extra=(), limit=2):
    if limit <= 0:
        return
    loops = tuple(loops)
    kw = _args(allowed, scopes, extra)
    try:
        ctx = _context(p, loops, kw, model)
    except (ValueError, KeyError, lead_cut._Stop, OverflowError):
        return
    best = list(map(gap._peak, ctx[-1]))
    seen = set()
    for name, slack in (("strict", 0), ("one", 1)):
        try:
            seq = _schedule(p, ctx[0], kw, *ctx[1:], slack)
            if tuple(seq) in seen:
                continue
            seen.add(tuple(seq))
            q, z = _prove(p, loops, kw, *ctx, slack, seq)
            if z["after"] >= best:
                continue
        except (ValueError, lead_cut._Stop):
            continue
        best = z["after"]
        yield name, q, z
        limit -= 1
        if limit <= 0:
            return
