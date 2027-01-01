"""Minimax stable merge on supplied loop paths. Distances are not cycles."""

from collections import Counter, defaultdict, deque
from itertools import chain
from ..core import digest, require
from . import edge_lead as edge, generations as g, lead_cut, slide


def _rows(p, loops):
    """Non-compute events and fence subset, with the same vector prefix."""
    full = []
    fences = []
    for path in loops:
        rows = []
        waits = []
        rank = 0
        for i in path["positions"]:
            x = p.code[i]
            if g.vector(x):
                rank += 1
                continue
            rows.append((i, rank))
            if x.op in ("s_waitcnt", "s_barrier"):
                waits.append((i, rank))
        require(rank or not path.get("period"), "empty compute cycle")
        wrap = rank if path.get("period") else 0
        full.append((rows, wrap))
        fences.append((waits, wrap))
    return full, fences


def _peak(rows):
    peak = 0
    for positions, wrap in rows:
        counts = Counter(n for _, n in positions)
        if wrap:
            counts[0] += counts[wrap]
        peak = max(peak, max(counts.values(), default=0))
    return peak


def _windows(rows, k):
    """Every k+1 consecutive events need at least one intervening vector.

    Variables are signed changes to vector prefixes at fixed event IDs.
    Repeated visits to one instruction must use the same variable.
    """
    for positions, wrap in rows:
        n = len(positions)
        if k >= n:
            continue
        for t in range(n if wrap else n - k):
            i, a = positions[t]
            j, b = positions[(t + k) % n]
            yield i, j, 1 + a - b - (wrap if t + k >= n else 0)


def _lower(slots, arcs, budget):
    """Least integer solution of x[j] >= x[i]+gap within closed boxes."""
    lower = {i: x[0] for i, x in slots.items()}
    succ = defaultdict(list)
    for i, j, gap in arcs:
        if slots.get(i, (0, 0))[1] + gap > lower.get(j, 0):
            succ[i].append((j, gap))
    todo = deque(succ)
    seen = set(todo)
    while todo:
        i = todo.popleft()
        seen.remove(i)
        budget.check(len(succ[i]) + 1)
        for j, gap in succ[i]:
            v = lower.get(i, 0) + gap
            if v <= lower.get(j, 0):
                continue
            if v > slots.get(j, (0, 0))[1]:
                return None
            lower[j] = v
            if j not in seen:
                todo.append(j)
                seen.add(j)
    return lower


def _minimize(rows, slots, arcs, budget):
    left, right = 0, _peak(rows)
    while left < right:
        k = (left + right) // 2
        if _lower(slots, chain(arcs, _windows(rows, k)), budget) is None:
            left = k + 1
        else:
            right = k
    arcs.extend(_windows(rows, left))


def _target(r, n, kind, lat, slack):
    # A single opportunity may be spent on an active first wait only.
    # Never shorten a protected first use, or erase the only opportunity.
    target = min(n, lat.get(r, n))
    return target - slack if kind == "wait" and r in lat and target > 1 else target


def _schedule(p, parts, kw, old, lat, rows, slack):
    budget = lead_cut._Budget(None)
    slots = {}
    arcs = []
    for i, lo, hi, b, index in edge._prefix_bounds(p, parts, kw["extra"], budget):
        slots[i] = (lo - b, hi - b, b)
        if index:
            arcs.append((prev, i, slots[prev][2] - b))
        prev = i
    for (r, i, _, kind), n in old.items():
        arcs.append((r, i, _target(r, n, kind, lat, slack) - n))
    at = _solve(p, kw, rows, budget, slots, arcs)
    return edge._merge(p.code, parts, at)


def _solve(p, kw, rows, budget, slots, arcs):
    """Optimize fixed-event prefixes under additional difference constraints."""
    full, waits = rows
    # Keep the original maximum run of fences as a ceiling, minimize
    # the longest stationary run and then the longest fence run.
    arcs.extend(_windows(waits, _peak(waits)))
    _minimize(full, slots, arcs, budget)
    _minimize(waits, slots, arcs, budget)
    lower = _lower(slots, arcs, budget)
    require(lower is not None, "bad cover")
    graph = lead_cut._Cut(budget)
    vars = {i: graph.var(lower[i], u) for i, (_, u, _) in slots.items()}
    for var in vars.values():
        graph.arc(var, graph.zero, 0, 1)
        graph.arc(graph.zero, var, 0, 1)
    for i, j, m in arcs:
        graph.arc(vars.get(i, graph.zero), vars.get(j, graph.zero), m)
    # Prefer covering step heads and the spaces between adjacent waits,
    # then minimize deviations from the proven parent.
    weight = 1 + len(p.code) ** 2
    for scope in kw["scopes"]:
        count = 0
        for i in sorted(scope):
            x = p.code[i]
            if g.vector(x):
                count += 1
            elif x.op in ("s_waitcnt", "s_barrier"):
                graph.arc(graph.zero, vars.get(i, graph.zero), 1 - count, weight)
    for i, j, m in _windows(waits, 1):
        graph.arc(vars.get(i, graph.zero), vars.get(j, graph.zero), m, weight)
    value = graph.solve()
    return {i: value(v) + slots[i][2] for i, v in vars.items()}


def _prove(p, loops, kw, parts, old, lat, rows, slack, seq):
    require(
        type(slack) is int
        and slack in (0, 1)
        and type(seq) is list
        and all(type(i) is int for i in seq)
        and sorted(seq) == list(range(len(p.code)))
        and [i for i in seq if g.vector(p.code[i])]
        == [i for i, x in enumerate(p.code) if g.vector(x)],
        "invalid cover",
    )
    q, motion = slide._prove(p, parts, seq, kw["extra"])
    before = list(map(_peak, rows))
    after = list(map(_peak, _rows(q, loops)))
    require(after < before and after[1] <= before[1], "no smaller gap")
    actual = {
        (seq[i], seq[j], k, m): d
        for (i, j, k, m), d in edge.audit(q, loops, kw["scopes"]).items()
    }
    require(old.keys() == actual.keys(), "first endpoint drift")
    loss = 0
    for key, n in old.items():
        r, _, _, kind = key
        require(actual[key] >= _target(r, n, kind, lat, slack), "shortened lead")
        loss += max(0, min(lat.get(r, n), n) - actual[key])
    return q, dict(
        parent=digest(p.source),
        motion=motion,
        before=before,
        after=after,
        slack=slack,
        loss=loss,
    )


def replay(p, loops, model, edit, *, allowed, scopes, extra=()):
    loops = tuple(loops)
    kw = dict(
        allowed=set(allowed), scopes=tuple(tuple(s) for s in scopes), extra=tuple(extra)
    )
    try:
        ctx = edge._check(p, loops, kw, model)
        seq = edit["motion"]["depctr"]["merged_order"]
        slack = edit["slack"]
    except (lead_cut._Stop, KeyError, TypeError) as e:
        raise ValueError("invalid gap proof") from e
    q, proof = _prove(p, loops, kw, *ctx, _rows(p, loops), slack, seq)
    require(proof == edit and digest(proof) == digest(edit), "cover drift")
    return q


def variants(p, loops, model, *, allowed, scopes, extra=(), limit=2):
    if limit <= 0:
        return
    loops = tuple(loops)
    kw = dict(
        allowed=set(allowed), scopes=tuple(tuple(s) for s in scopes), extra=tuple(extra)
    )
    try:
        ctx = edge._check(p, loops, kw, model)
        rows = _rows(p, loops)
    except (ValueError, lead_cut._Stop, KeyError, OverflowError):
        return
    best = list(map(_peak, rows))
    for name, slack in (("strict", 0), ("one", 1)):
        try:
            seq = _schedule(p, ctx[0], kw, *ctx[1:], rows, slack)
            q, z = _prove(p, loops, kw, *ctx, rows, slack, seq)
            if z["after"] >= best:
                continue
        except (ValueError, lead_cut._Stop):
            continue
        best = z["after"]
        yield name, q, z
        limit -= 1
        if limit <= 0:
            return
