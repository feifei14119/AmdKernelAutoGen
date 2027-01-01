"""Step-local scheduling with shortest first waits and uses across the CFG."""

from collections import deque, defaultdict
from ..analysis import cfg, wait_limits, requests
from . import generations as g, lead_cut, slide, bridge, frontier
from ..depctr import _effects, DRAIN
from ..core import require, digest
from .streams import stream


def audit(p, loops, scopes):
    """0-1 BFS per static request. Keep every distinct earliest endpoint.

    Cut types: 0 local, 1 different scope, 2 backedge, 3 left the region.
    Distances count pure vector opportunities, not instruction cycles.
    A FIFO wait requires this request only when at least n younger events
    have been issued in its queue. An actual first read ends tracking even
    if only part of a returned tuple is read. Drop overwritten words.
    """
    code = p.code
    active = {i for path in loops for i in path["positions"]}
    members = {i: j for j, s in enumerate(scopes) for i in s}
    require(
        code
        and len(members) == sum(len(s) for s in scopes)
        and all(type(i) is int and 0 <= i < len(code) for i in active | set(members)),
        "invalid scope",
    )
    succ, _ = cfg(p)
    require(
        not any(v.get("opaque") for v in requests(code, succ).values()),
        "opaque wait queue",
    )
    reachable = {0}
    todo = [0]
    for i in todo:
        for j in succ[i]:
            if j not in reachable:
                todo.append(j)
                reachable.add(j)
    work = [int(g.vector(x)) for x in code]
    waits = [wait_limits(x) for x in code]
    reads = [frozenset(x.reads) for x in code]
    writes = [frozenset(x.writes) for x in code]
    streams = [stream(x) for x in code]
    costs = {}
    budget = 1000000
    for r in sorted(reachable):
        c = streams[r]
        if not c:
            continue
        queue = deque((j, 0, writes[r], 2 if j <= r else 0, 0) for j in succ[r])
        seen = set()
        while queue:
            i, age, live, cut, rank = queue.popleft()
            if i not in active:
                cut = 3
            elif cut == 0 and members.get(i) != members.get(r):
                cut = 1
            state = i, age, live, cut
            if state in seen:
                continue
            seen.add(state)
            budget -= 1
            require(budget >= 0, "traversal budget")
            if live:
                if not live.isdisjoint(reads[i]):
                    costs.setdefault((r, i, cut, "use"), rank)
                    live = frozenset()
                elif not live.isdisjoint(writes[i]):
                    live -= writes[i]
            if age is not None:
                if waits[i].get(c, 63) <= min(age, 62):
                    costs.setdefault((r, i, cut, "wait"), rank)
                    age = None
                elif streams[i] == c:
                    age = min(62, age + 1)
                elif code[i].counter == c:
                    raise ValueError("unknown queue participant")
            if live or age is not None:
                for j in succ[i]:
                    row = (j, age, live, max(cut, 2) if j <= i else cut, rank + work[i])
                    (queue.append if work[i] else queue.appendleft)(row)
    return {k: v for k, v in costs.items() if k[0] in active or k[1] in active}


def _prefix_bounds(p, parts, extra, budget):
    code = p.code
    waiting = bridge.wait_view(p, fifo=True)
    future = frontier.future_accesses(p)
    effects = _effects(code, range(len(code)))
    groups = defaultdict(set)
    for e in extra:
        if not e.distance:
            groups[e.dst].add(e.src)
    for s in parts:
        vectors = [i for i in s if g.vector(code[i])]
        if not vectors:
            continue
        if len(s) > 512:
            raise lead_cut._Stop
        budget.check(len(s) ** 2)
        fixed = [i for i in s if not g.vector(code[i])]
        vix = {i: k for k, i in enumerate(vectors)}
        lo = dict.fromkeys(fixed, 0)
        hi = dict.fromkeys(fixed, len(vectors))
        for i, prev in frontier.predecessors(code, s).items():
            for j in prev | groups[i]:
                if j not in s:
                    continue
                if i in lo and j in vix:
                    lo[i] = max(lo[i], vix[j] + 1)
                if i in vix and j in hi:
                    hi[j] = min(hi[j], vix[i])
        # Preserve both stream orders. Each fixed event has an interval of
        # allowed vector-prefix sizes, tightened by dependencies and fences.
        for i in fixed:
            for k, v in enumerate(vectors):
                if (
                    bridge.fence(code[i])
                    and bridge.blocked(p, waiting, i, v)
                    or code[i].text == DRAIN
                    and v < i
                    and effects[v][0] & future[i]
                ):
                    if v < i:
                        lo[i] = max(lo[i], k + 1)
                    else:
                        hi[i] = min(hi[i], k)
        for i, j in zip(fixed, fixed[1:]):
            lo[j] = max(lo[j], lo[i])
        for i, j in reversed(list(zip(fixed, fixed[1:]))):
            hi[i] = min(hi[i], hi[j])
        for index, i in enumerate(fixed):
            old = i - s.start - index
            require(lo[i] <= old <= hi[i], "parent outside interval")
            yield i, lo[i], hi[i], old, index


def _align(p, parts, extra, a, lat, focus):
    code = p.code
    graph = lead_cut._Cut(lead_cut._Budget(None))
    slots = {}
    for i, low, high, old, index in _prefix_bounds(p, parts, extra, graph.budget):
        if not index:
            last = graph.zero
        var = graph.var(low, high)
        slots[i] = (var, old)
        graph.arc(last, var, 0)
        graph.arc(var, graph.zero, -old, 1)
        graph.arc(graph.zero, var, old, 1)
        last = var
    # The gap variation telescopes along any path: each intermediate
    # segment contains exactly its old number of vector operations.
    # Only the endpoint and source changes survive. A vector endpoint
    # has constant vector rank, as do all unmovable endpoints.
    for key, rank in a.items():
        r, i, k, kind = key
        x, b = slots.get(r, (graph.zero, 0))
        y, c = slots.get(i, (graph.zero, 0))
        diff = lat.get(r, rank) - rank
        graph.arc(x, y, c - b + min(0, diff))
        if key in focus:
            graph.arc(x, y, c - b + diff, len(code) ** 2 + 1)
    value = graph.solve()
    return _merge(code, parts, {i: value(var) for i, (var, _) in slots.items()})


def _merge(code, parts, at):
    seq = list(range(len(code)))
    for s in parts:
        front = [i for i in s if g.vector(code[i])]
        if not front:
            continue
        out = []
        n = 0
        for i in s:
            if i in at:
                k = at[i]
                out.extend(front[n:k])
                out.append(i)
                n = k
        seq[s.start : s.stop] = out + front[n:]
    return seq


def _check(p, loops, kw, model):
    loops = tuple(loops)
    active = {i for l in loops for i in l["positions"]}
    require(
        callable(getattr(model, "compile", None))
        and len(loops) <= 256
        and len(p.code) <= 8192
        and sum(len(l["positions"]) for l in loops) <= 16384
        and all(type(i) is int and 0 <= i < len(p.code) for i in active),
        "bad path size",
    )
    _, latency = lead_cut._metadata(p, active, model, None)
    parts = slide._parts(p, loops, kw["allowed"], kw["scopes"])
    require(
        len(parts) <= 256
        and len(kw["extra"]) <= 100000
        and sum(len(s) ** 2 for s in parts) <= 2000000,
        "step budget",
    )
    return parts, audit(p, loops, kw["scopes"]), latency


def _prove(p, loops, kw, parts, old, lat, seq):
    require(
        len(seq) == len(p.code)
        and all(type(i) is int for i in seq)
        and sorted(seq) == list(range(len(seq)))
        and [i for i in seq if g.vector(p.code[i])]
        == [i for i, x in enumerate(p.code) if g.vector(x)],
        "vector stream drift",
    )
    q, proof = slide._prove(p, parts, seq, kw["extra"])
    new = {
        (seq[i], seq[j], k, m): v
        for (i, j, k, m), v in audit(q, loops, kw["scopes"]).items()
    }
    require(old.keys() == new.keys(), "changed first endpoint")
    changes = []
    for key, n in sorted(old.items()):
        r, e, k, m = key
        required = lat.get(r, n)
        require(new[key] >= min(n, required), "shortened protected distance")
        if r in lat and k in (1, 2) and new[key] > n and n < required:
            changes.append([r, e, k, m, n, new[key], required])
    require(changes, "no additional cross-scope work")
    return q, dict(parent=digest(p.source), motion=proof, improved=changes)


def replay(p, loops, model, edit, *, allowed, scopes, extra=()):
    kw = dict(
        allowed=set(allowed), scopes=tuple(tuple(s) for s in scopes), extra=tuple(extra)
    )
    loops = tuple(loops)
    try:
        ctx = _check(p, loops, kw, model)
    except lead_cut._Stop as ex:
        raise ValueError("unsupported opportunity model") from ex
    try:
        seq = edit["motion"]["depctr"]["merged_order"]
    except (TypeError, KeyError) as ex:
        raise ValueError("missing schedule") from ex
    require(isinstance(seq, list), "bad schedule")
    q, proof = _prove(p, loops, kw, *ctx, seq)
    require(edit == proof and digest(edit) == digest(proof), "edge proof drift")
    return q


def variants(p, loops, model, *, allowed, scopes, extra=(), limit=2):
    """At most two nearest stable merges improving a backedge or scope gap."""
    if limit <= 0:
        return
    loops = tuple(loops)
    kw = dict(
        allowed=set(allowed), scopes=tuple(tuple(s) for s in scopes), extra=tuple(extra)
    )
    try:
        parts, old, lat = _check(p, loops, kw, model)
    except (ValueError, lead_cut._Stop, KeyError, OverflowError):
        return
    targets = {
        key: lat[key[0]] - g
        for key, g in old.items()
        if key[0] in lat and key[2] in (1, 2) and lat[key[0]] > g
    }
    if not targets:
        return
    worst = max(targets.values())
    critical = {k for k, d in targets.items() if d == worst}
    seen = {tuple(range(len(p.code)))}
    for name, focus in (("tail", critical), ("all", set(targets))):
        try:
            seq = _align(p, parts, kw["extra"], old, lat, focus)
            if tuple(seq) in seen:
                continue
            seen.add(tuple(seq))
            q, proof = _prove(p, loops, kw, parts, old, lat, seq)
        except (ValueError, lead_cut._Stop):
            continue
        yield name, q, proof
        limit -= 1
        if limit <= 0:
            return
