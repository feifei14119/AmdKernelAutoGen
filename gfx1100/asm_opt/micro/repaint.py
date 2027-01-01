"""Recolor closed transfers on an already scheduled, partially released CFG.

No movement, insertion, or reliance on parent WAR certificates. Path masks
only guide proposals. Every return is verified from the final rendered ISA.
"""

from collections import defaultdict

from ..causal_war import _bounds, _check, independent
from ..core import require
from ..depctr import DRAIN, _effects, war_proof
from . import allocation, coloring, generations


class Residual(coloring.Network):
    def __init__(self, p, segments, sites, **kwargs):
        self.sites = sites
        super().__init__(p, segments, **kwargs)

    def constraints(self, p, succ, add, use):
        # A conflict becomes active only when *every* intervening D0 on
        # a path is narrowed. Existing partial waits may cover a source
        # only after an eligible successor on that same path.
        actions = _effects(p.code, range(len(p.code)))
        decoded = _check(p, None)
        projected = actions.copy()
        for i in self.sites:
            projected[i] = (0, 0, 1, False)
        bounds, late = _bounds(p.code, succ, projected)
        self.rows = defaultdict(dict)
        budget = len(actions) * 256
        for u, pending in enumerate(add):
            if not pending or bounds[u] < 0:
                continue
            item = decoded.get(u)
            phase = 0
            if item:
                kind, dst, _ = item
                phase = int(not dst & late[u])
            todo = [(i, 0, phase) for i in succ[u]]
            seen = set()
            while todo:
                i, mask, state = key = todo.pop()
                if key in seen:
                    continue
                seen.add(key)
                budget -= 1
                require(budget >= 0, "residual path budget")
                produced, request, limit, _ = projected[i]
                if not limit:
                    continue
                if i in self.sites:
                    mask |= 1 << i
                if use[i]:
                    row = self.rows[mask]
                    row[i] = row.get(i, 0) | pending
                if state == 2 and limit == 1 and bounds[i] < 32:
                    # Proposal only. A later destination conflict or a
                    # changed witness still fails independent CFG replay.
                    continue
                if state == 1:
                    other = decoded.get(i)
                    if other and (
                        (
                            kind == other[0]
                            and (other[1] == dst if kind != "word" else other[2] & dst)
                        )
                        or independent(p.code, u, i, decoded)
                    ):
                        state = 2
                    elif (produced | (request >> 256)) & dst:
                        state = 0
                todo.extend((j, mask, state) for j in succ[i])
        self.use = use

    def plan(self, reverse):
        options, links, colors = self.options.copy(), self.links.copy(), self.address
        kept = 0
        # Activate constraints once, at the last cut on each path.
        groups = defaultdict(list)
        for mask, requests in self.rows.items():
            key = (mask & -mask).bit_length() - 1 if reverse else mask.bit_length() - 1
            groups[key].append((mask, requests))
        for site in [-1, *sorted(self.sites, reverse=reverse)]:
            more, graph = options.copy(), links.copy()
            feasible = all(
                self.block(pending, self.use[i], more, graph)
                for mask, row in groups[site]
                if not mask & kept
                for i, pending in row.items()
            )
            trial = self.solve(more, graph, colors) if feasible else None
            if trial is None:
                if site < 0:
                    return [], []
                kept |= 1 << site
            else:
                options, links, colors = more, graph, trial
        runs = [
            {"lo": lo, "width": w, "sites": list(sites), "target": k}
            for (lo, w, sites), k in zip(self.nodes, colors)
            if k != lo
        ]
        return runs, sorted(i for i in self.sites if not kept >> i & 1)


def replay(p, loops, runs, edits, *, allowed, scopes):
    q, record = coloring._replay(p, loops, runs, edits, allowed, scopes, partial=True)
    return q, dict(record, readers=war_proof(q))


def variants(p, loops, *, allowed, scopes, limit=2, allow_growth=True, max_visits=128):
    if (
        not p.code
        or p.code[0].dep_mode != 2
        or limit <= 0
        or not allocation.direct_versions(p)
    ):
        return
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    loops = tuple(loops)
    _, segs = generations.ranges(
        p, loops, allowed, scopes, include_fences=True, include_partial=True
    )
    sites = {i for s in segs for i in s if p.code[i].text == DRAIN}
    if not sites or len(sites) > 512 or len(p.code) > 8192:
        return
    try:
        graph = Residual(
            p, segs, sites, allow_growth=allow_growth, max_visits=max_visits
        )
    except ValueError:
        return
    if not graph.nodes or len(graph.nodes) > 512:
        return
    seen = set()
    for reverse in (False, True):
        runs, edits = graph.plan(reverse)
        if not runs or not edits:
            continue
        try:
            q, proof = replay(p, loops, runs, edits, allowed=allowed, scopes=scopes)
        except ValueError:
            continue
        if q.source in seen:
            continue
        seen.add(q.source)
        yield "back" if reverse else "forward", q, proof
        limit -= 1
        if not limit:
            return
