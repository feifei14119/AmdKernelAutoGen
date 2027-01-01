"""Scoped flat ISA search domain. Ordinary DAG edges never replace final proofs."""

from itertools import groupby
from ..core import require
from ..isa import resource
from ..space import Space, bits
from .sync import FENCES, prove_crossing
from .streams import independent, stream_order
from .proof import certify
from .proof import prove_read_pair


def masks(p, graph, ids, wait_level, free_reads, free_matrix):
    start = ids[0]
    need = [0] * len(ids)
    types = [resource(p.code[i]) for i in ids]
    for e in graph["edges"]:
        if e.distance or e.src < start or e.dst > ids[-1]:
            continue
        if (
            e.kind == "Memory"
            and e.origin == "isa"
            and e.reason == "preserve request order"
            and (
                types[e.src - start] == types[e.dst - start] in ("ds:R", "global:R")
                or independent(p.code[e.src], p.code[e.dst])
            )
        ):
            continue
        need[e.dst - start] |= 1 << (e.src - start)
    for j, t in enumerate(ids):
        y = p.code[t]
        for i in range(j):
            x = p.code[ids[i]]
            a, b = types[i], types[j]
            if x.op in FENCES or y.op in FENCES:
                if wait_level:
                    fence, inst = (x, y) if x.op in FENCES else (y, x)
                    try:
                        prove_crossing(p, graph, fence, inst)
                        continue
                    except ValueError:
                        pass
            elif a and b:
                if x.memory and y.memory:
                    if independent(x, y):
                        continue
                    if free_reads and a == b in ("ds:R", "global:R"):
                        try:
                            prove_read_pair(p, graph, ids[i], t)
                            continue
                        except ValueError:
                            pass
                elif free_matrix or a != "matrix" or b != "matrix":
                    continue
            need[j] |= 1 << i
    return need


def parts(p, graph, allowed, scopes):
    claimed = set()
    for scope in scopes:
        require(
            scope
            and list(scope) == list(range(scope[0], scope[-1] + 1))
            and 0 <= scope[0] <= scope[-1] < len(p.code)
            and claimed.isdisjoint(scope),
            "bad scope",
        )
        claimed.update(scope)
        for a, b in zip(graph["blocks"], graph["blocks"][1:]):
            run = []
            for i in range(max(a, scope[0]), min(b, scope[-1] + 1)):
                if i in allowed and (resource(p.code[i]) or p.code[i].op in FENCES):
                    run.append(i)
                else:
                    if len(run) > 1:
                        yield run
                    run = []
            if len(run) > 1:
                yield run


class Domain:
    def __init__(
        self,
        p,
        graph,
        allowed,
        scopes,
        groups=(),
        *,
        wait_level=1,
        free_reads=True,
        free_matrix=True,
    ):
        scopes = list(scopes)
        self.p, self.graph, self.allowed, self.scopes = p, graph, set(allowed), scopes
        self.level = wait_level
        self.regions = []
        self.owner = {}
        self.stats = []
        self.views = {}
        self.ids = list(range(len(p.code)))
        # Counter projections matter only if existing same-stream
        # permissions could be combined with a mixed-stream inversion.
        self.streams = [
            ids for ids in scopes
            if free_reads and sum(p.code[i].memory in ("global:R", "ds:R") for i in ids) > 1
        ]
        groups = list(groups)
        require(len({g["id"] for g in groups}) == len(groups), "duplicate group")
        for ids in parts(p, graph, self.allowed, scopes):
            start = ids[0]
            defs = []
            covered = set()
            for g in groups:
                local = [i - start for i in g["instructions"] if start <= i <= ids[-1]]
                if local:
                    require(
                        len(local) == len(g["instructions"]) or g.get("strength") == "soft",
                        "group spans fixed boundary",
                    )
                    defs.append(dict(g, instructions=local))
                    covered.update(local)
            # Infer only soft chains when no plugin describes a run.
            for kind, run in groupby(range(len(ids)), lambda i: resource(p.code[ids[i]])):
                group = [i for i in run if i not in covered]
                if kind and len(group) > 1:
                    defs.append(
                        dict(id=f"run@{ids[group[0]]}", instructions=group, strength="soft")
                    )
            need = masks(p, graph, ids, wait_level, free_reads, free_matrix)
            identities = [
                p.code[i].text if resource(p.code[i]) and not p.code[i].memory else None
                for i in ids
            ]

            def build(relaxed, need=need, defs=defs, identities=identities):
                return Space(need, defs, relaxed=relaxed, identities=identities)

            strict = build(())
            hard = build(strict.soft)
            self.regions.append((ids, strict, hard, build))
            self.owner.update(dict.fromkeys(ids, start))
            self.stats.append(
                dict(
                    start=start,
                    **strict.stats,
                    strict=strict.count(states=512),
                    hard=hard.count(states=512),
                )
            )
        require(
            all(
                g["instructions"] and all(
                    i in self.owner or (g.get("strength") == "soft" and i in self.allowed and 0 <= i < len(p.code))
                    for i in g["instructions"]
                )
                for g in groups
            ),
            "unmapped group",
        )

    def accepts(self, order, strict=False):
        if len(order) != len(self.ids):
            return False
        for i, j in enumerate(order):
            if i != j and (i not in self.owner or self.owner[i] != self.owner.get(j)):
                return False
        for ids, s, h, _ in self.regions:
            a = ids[0]
            if not (s if strict else h).legal([order[i] - a for i in ids]):
                return False
        try:
            for ids in self.streams:
                stream_order(self.p.code, ids, order[ids[0] : ids[-1] + 1])
        except ValueError:
            return False
        return True

    def inversions(self, *, strict=True):
        """For each incomparable pair, move the later node and its unscheduled
        ancestors before the earlier node. Preserve all other relative order.
        Reuse a move on homologous regions, never across region boundaries.
        """
        cohorts = {}
        for ids, s, h, _ in self.regions:
            view = s if strict else h
            kinds = tuple(resource(self.p.code[i]) or self.p.code[i].op for i in ids)
            key = (kinds, view.need, tuple(sorted(view.forced.items())))
            cohorts.setdefault(key, []).append(ids)
        for (kinds, need, forced), copies in cohorts.items():
            closure = []
            for j, pred in enumerate(need):
                for a in bits(pred):
                    pred |= closure[a]
                closure.append(pred)
            for i, kind in enumerate(kinds):
                depth = depth + 1 if i and kind == kinds[i - 1] else 0
                for j in range(i + 1, len(need)):
                    if closure[j] >> i & 1:
                        continue
                    before = (closure[j] | (1 << j)) >> i
                    after = ((1 << (j - i + 1)) - 1) ^ before
                    seq = [*bits(before), *bits(after)]
                    actions = []
                    for ids in copies:
                        span = ids[i : j + 1]
                        actions.append(
                            dict(op="schedule_region", region=span, order=[span[k] for k in seq])
                        )
                    if forced or self.streams:
                        order = self.ids.copy()
                        for act in actions:
                            a = act["region"][0]
                            order[a : a + len(seq)] = act["order"]
                        if not self.accepts(order, strict):
                            continue
                    yield f"dag_pair_{kinds[j]}_{kind}_{depth.bit_length()}", actions

    def samples(self, rng, pressure, mode):
        actions = []
        views = {}
        for ids, s, h, build in self.regions:
            view = s if mode == "ordered" else h
            if mode == "targeted" and s.soft:
                name = max(
                    s.soft, key=lambda key: sum(pressure.get(ids[j], 0) for j in s.soft[key])
                )
                key = (ids[0], name)
                if key not in self.views:
                    self.views[key] = build([name])
                view = self.views[key]
            seq = view.sample(rng)
            if any(i != j for i, j in enumerate(seq)):
                actions.append(dict(op="schedule_region", region=ids, order=[ids[j] for j in seq]))
                views[ids[0]] = view
        if not self.streams or not actions:
            return actions

        order = self.ids.copy()
        for a in actions:
            ids = a["region"]
            order[ids[0] : ids[-1] + 1] = a["order"]
        if self.accepts(order):
            return actions

        # Local sampling may combine a legal read reversal with a legal
        # mixed-stream shift. Keep the sampled gaps, restore request IDs
        # within each counter, and drop edits violating the original view.
        fixed = []
        for a in actions:
            ids = a["region"]
            seq = a["order"].copy()
            for counter in ("vm", "lgkm"):
                slots = [k for k, j in enumerate(seq) if self.p.code[j].counter == counter]
                for k, j in zip(slots, sorted(seq[k] for k in slots), strict=True):
                    seq[k] = j
            start = ids[0]
            if seq != ids and views[start].legal([j - start for j in seq]):
                fixed.append(dict(a, order=seq))
        return fixed

    def enumerate(self, limit, validate=None, *, strict=False):
        """Exact bounded product, including independent copies of homologous steps."""
        require(type(limit) is int and limit > 0, "bad enumeration budget")
        order = self.ids.copy()
        stats = dict(complete=True, leaves=0, rejected=0, forced=0, orders=[])

        def region(k):
            if k == len(self.regions):
                if stats["leaves"] >= limit:
                    stats["complete"] = False
                    return
                stats["leaves"] += 1
                try:
                    if order != self.ids:
                        certify(
                            self.p, self.graph, order, {}, self.allowed, self.level, self.scopes
                        )
                    if validate:
                        validate(order, {})
                except ValueError:
                    stats["rejected"] += 1
                    return
                stats["orders"].append(tuple(order))
                return
            ids, s, h, _ = self.regions[k]
            space = s if strict else h

            def visit(mask, available, last):
                if mask == space.full:
                    region(k + 1)
                    return
                choices = space.choices(available, last)
                stats["forced"] += int(choices.bit_count() == 1)
                for j in bits(choices):
                    order[ids[mask.bit_count()]] = ids[j]
                    visit(*space.advance(mask, available, j), j)
                    if not stats["complete"]:
                        break

            visit(0, space.initial, None)

        region(0)
        return stats
