"""List and beam scheduling over the quotient DAG of operation groups."""

import functools
import itertools
import operator
from collections import defaultdict

from .core import require
from .fair import round_robin
from .isa import resource
from .space import Space
from .weave import balanced, extensions


def schedules(p, graph, groups, region, level, width):
    allowed = set(region)
    units = (
        [list(g.ids) for g in groups if g.ids[0] in allowed]
        if level == "L1"
        else [[i] for i in region]
    )
    if functools.reduce(operator.iadd, units, []) != region or len(units) < 2:
        return
    owner = {i: j for j, u in enumerate(units) for i in u}
    pred, succ = defaultdict(set), defaultdict(set)
    for e in graph["edges"]:
        if not e.distance and e.src in owner and e.dst in owner:
            a, b = owner[e.src], owner[e.dst]
            if a != b:
                require(a < b, "cycle in contracted graph")
                pred[b].add(a)
                succ[a].add(b)
    depth = {}
    for i in reversed(range(len(units))):
        depth[i] = len(units[i]) + max((depth[j] for j in succ[i]), default=0)
    for mode in ("critical", "early_load", "interleave", "pressure"):
        beam = [(0, (), frozenset())]
        for _ in units:
            pool = []
            for score, path, done in beam:
                for i, u in enumerate(units):
                    if i in done or not pred[i] <= done:
                        continue
                    head = p.code[u[0]]
                    priority = depth[i]
                    if mode == "early_load":
                        priority += 100 * bool(head.memory)
                    elif mode == "interleave" and path:
                        priority += 10 * (head.kind != p.code[units[path[-1]][-1]].kind)
                    elif mode == "pressure":
                        priority += len(head.reads) - len(head.writes)
                    pool.append(
                        (score - priority * (len(units) - len(path)), path + (i,), done | {i})
                    )
            beam = sorted(pool)[:width]
        for _, path, _ in beam:
            yield mode, functools.reduce(operator.iadd, (units[i] for i in path), [])


def candidates(p, graph, groups, level, width, region_id=None):
    for r in graph["regions"]:
        if region_id is not None and r[0] != region_id:
            continue
        for family, order in schedules(p, graph, groups, r, level, width):
            if order != r:
                yield family, [{"op": "schedule_region", "region": r, "order": order}]
        # Keep a model-independent adjacent neighborhood even at beam width 1.
        units = (
            [list(g.ids) for g in groups if set(g.ids) <= set(r)]
            if level == "L1"
            else [[i] for i in r]
        )
        for a, b in itertools.pairwise(units):
            yield "swap", [{"op": "swap", "source": a, "target": b}]
        if level == "L2":
            for i in r:
                x = p.code[i]
                if x.memory or x.kind == "s":
                    for j in r:
                        if j >= i:
                            break
                        yield "hoist", [{"op": "hoist", "source": i, "target": j}]


def spacing_candidates(p, graph, region_id=None):
    """No required anchor opcode. Retain regular gaps alongside unequal ones."""
    def region_orders(r):
        start = r[0]
        masks = [0] * len(r)
        for e in graph["edges"]:
            if not e.distance and start <= e.src < e.dst <= r[-1]:
                masks[e.dst-start] |= 1 << (e.src-start)
        view = Space(masks)
        kinds = [resource(p.code[i]) or p.code[i].op for i in r]
        for seq in balanced(view, kinds, range(len(r))):
            yield "balanced", [r[i] for i in seq]
        for kind in dict.fromkeys(kinds):
            anchors = [i for i,k in zip(r, kinds) if k == kind]
            if len(anchors) < 2:
                continue
            head = anchors[0] - start
            fill = [i for i,k in zip(r[head:], kinds[head:]) if k != kind]
            for stride in range(1, len(fill)+1):
                result = r[:head]
                for j, i in enumerate(anchors):
                    result.extend([i, *fill[j*stride:(j+1)*stride]])
                result.extend(fill[len(anchors)*stride:])
                if result != r and view.legal([i-start for i in result]):
                    yield "spacing", result
        if len(r) <= 6:
            for seq in extensions(view):
                yield "exact", [r[i] for i in seq]

    def one(r):
        seen = {tuple(r)}
        for label, order in region_orders(r):
            if tuple(order) not in seen:
                seen.add(tuple(order))
                yield label, [dict(op="schedule_region", region=r, order=order)]

    yield from round_robin(one(r) for r in graph["regions"]
                           if region_id is None or r[0] == region_id)
