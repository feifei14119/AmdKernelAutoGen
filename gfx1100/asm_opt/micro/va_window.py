"""Slide only existing Mode 2 VA waits. No event deletion or threshold edits.

All other instructions form one immutable stream. The proposal may be
optimistic, but the entire concrete control flow must pass the old proof.
"""

from collections import defaultdict

from ..analysis import cfg
from ..core import digest, require
from ..depctr import DRAIN, _effects, validate, war_proof
from ..frontend import parse
from . import allocation, coloring, frontier, witness
from . import generations as g


def guard(x):
    return x.dep_mode == 2 and x.text in (DRAIN, witness.ONE)


def _parts(p, loops, allowed, scopes):
    require(
        p.code
        and p.code[0].dep_mode == 2
        and frontier.sortable(p.code)
        and allocation.direct_versions(p),
        "unsupported VA window",
    )
    validate(p, mandatory=True)
    _, segments = g.ranges(
        p, loops, allowed, scopes, include_fences=True, include_partial=True
    )
    for span in segments:
        a = span.start
        for i in span:
            x = p.code[i]
            if x.op == "s_barrier" or (x.op == "s_waitcnt_depctr" and not guard(x)):
                if a < i:
                    yield range(a, i)
                a = i + 1
        if a < span.stop:
            yield range(a, span.stop)


def replay(p, loops, edit, *, allowed, scopes, extra=()):
    """Verify only the concrete permutation. Do not trust a planned deadline."""
    require(
        set(edit) == {"order", "parent"} and edit["parent"] == digest(p.source),
        "VA parent drift",
    )
    ids = list(range(len(p.code)))
    order = edit["order"]
    require(
        isinstance(order, list)
        and all(type(i) is int for i in order)
        and sorted(order) == ids
        and order != ids,
        "invalid VA permutation",
    )
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    pending = {i for i, j in enumerate(order) if i != j}
    for s in scopes:
        require(
            all(0 <= i < len(ids) for i in s) and {order[i] for i in s} == set(s),
            "VA scope drift",
        )
    for span in _parts(p, loops, allowed, scopes):
        if pending.isdisjoint(span):
            continue
        seq = order[span.start : span.stop]
        for flag in (True, False):
            require(
                [i for i in span if guard(p.code[i]) == flag]
                == [i for i in seq if guard(p.code[i]) == flag],
                "VA stream drift",
            )
        pending.difference_update(span)
    require(not pending, "VA edit outside window")
    pos = {i: j for j, i in enumerate(order)}
    require(
        all(
            e.src in pos
            and e.dst in pos
            and (e.distance > 0 or e.distance == 0 and pos[e.src] < pos[e.dst])
            for e in extra
        ),
        "VA semantic edge",
    )
    q = parse(p.render(order, flat=True))
    require(
        q.labels == p.labels
        and q.boundaries == p.boundaries
        and cfg(q) == cfg(p)
        and [x.text for x in q.code] == [p.code[i].text for i in order],
        "VA render drift",
    )
    validate(q, mandatory=True)
    return q


def _limits(p):
    """Conservative full-drain masks, and actual partial-wait obligations."""
    effects = _effects(p.code, range(len(p.code)))
    stops = {x.id for x in p.code if x.text == DRAIN}
    pending, _ = coloring.propagation(cfg(p)[0], [e[0] for e in effects], stops)
    for x in p.code:
        if x.text == witness.ONE:
            pending[x.id] = 0
    for row in war_proof(p):
        for w in row["witnesses"]:
            for word in w["sources"]:
                pending[w["wait"]] |= 1 << (256 + word)
    return pending, [e[1] for e in effects]


def variants(p, loops, *, allowed, scopes, extra=(), limit=3):
    if limit <= 0 or not p.code or len(p.code) > 8192:
        return
    loops, scopes, extra = (
        tuple(loops),
        tuple(tuple(sorted(s)) for s in scopes),
        tuple(extra),
    )
    parts = list(_parts(p, loops, allowed, scopes))
    edges = defaultdict(set)
    for e in extra:
        if not e.distance:
            edges[e.src].add(e.dst)
    pending, use = _limits(p)
    ids = list(range(len(p.code)))
    seen = {tuple(ids)}
    for style in ("late", "fold", "scalar"):
        order = ids.copy()
        for s in parts:
            for i in s:
                x = p.code[i]
                if not guard(x):
                    continue
                end = i
                crossed = False
                for j in range(i + 1, s.stop):
                    y = p.code[j]
                    if guard(y) or j in edges[i] or pending[i] & use[j]:
                        break
                    if g.vector(y):
                        if style != "fold":
                            break
                        crossed = True
                    if style == "scalar" and not g.scalar(y):
                        break
                    end = j
                # Only drain more arithmetic if this can coalesce two
                # separate waits into one blocking boundary.
                if crossed and (end + 1 >= s.stop or not guard(p.code[end + 1])):
                    continue
                if end > i:
                    order.insert(end, order.pop(i))
        if tuple(order) in seen:
            continue
        seen.add(tuple(order))
        edit = {"order": order, "parent": digest(p.source)}
        try:
            q = replay(p, loops, edit, allowed=allowed, scopes=scopes, extra=extra)
        except ValueError:
            continue
        yield style, q, edit
        limit -= 1
        if not limit:
            return
