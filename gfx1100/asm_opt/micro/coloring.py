"""Joint lifetime coloring and VA wait relaxation without moving instructions.

Bits 0..511 in a request or pending mask have the same interpretation as
depctr._effects. Each higher bit denotes one complete, movable input tuple.
Fixed values and unresolved exit versions remain in the physical masks.
Filter a tuple's domain against fixed operands and add interference edges
between tuple pairs that would collide if a full wait became partial.
Thresholds, ordering of retirement, and latency never justify a coloring.
"""

import re
from collections import deque
from functools import lru_cache

from ..analysis import cfg, liveness, wait_limits
from ..core import require
from ..depctr import DRAIN, _effects, validate
from ..frontend import parse
from . import allocation, alternation, loan, rotation
from . import generations as g

WORD = (1 << 256) - 1
# Preserve the PC and keep a real VA_VDST field in disassembly. No retirement
# credit from this threshold is used when generating a proposal.
RELAXED = DRAIN.replace("(0)", "(14)")


def bits(values):
    return sum(1 << i for i in set(values))


def indices(mask):
    while mask:
        low = mask & -mask
        yield low.bit_length() - 1
        mask -= low


def span(lo, width):
    return ((1 << width) - 1) << lo


@lru_cache(maxsize=4096)
def starts(width, available):
    valid = available
    for j in range(1, width):
        valid &= available >> j
    return valid


def propagation(succ, values, stops):
    """May sets since the previous full drain, and the identities of those drains."""
    n = len(values)
    incoming = [0] * n
    origins = [0] * n
    todo = deque(range(n))
    while todo:
        i = todo.popleft()
        if i in stops:
            data = 0
            ids = 1 << i
        else:
            data = incoming[i] | values[i]
            ids = origins[i]
        for j in succ[i]:
            if data & ~incoming[j] or ids & ~origins[j]:
                incoming[j] |= data
                origins[j] |= ids
                todo.append(j)
    return incoming, origins


class Network:
    """A node is one closed tuple lifetime. A color is a contiguous VGPR region."""

    def __init__(self, p, segments, *, allow_growth=True, max_visits=128):
        self.max_visits = max_visits
        succ, _ = cfg(p)
        live = liveness(p.code, succ)
        donors, fresh = rotation._pool(p, live)
        declarations = re.findall(allocation.COUNT, p.source)
        require(
            len(declarations) == 1 and 0 < int(declarations[0][1]) <= 256,
            "invalid declaration",
        )
        ceiling = 256 if allow_growth else int(declarations[0][1])
        self.pool = bits(donors | fresh | loan.donors(p)) & ((1 << ceiling) - 1)
        self.nodes = list(alternation.versions(p, segments, succ, live))
        self.options = []
        self.links = [0] * len(self.nodes)
        self.original = []
        self.width = []
        self.address = []
        n = len(p.code)
        action = _effects(p.code, range(n))
        add = [x[0] for x in action]
        use = [x[1] for x in action]
        self.stops = {x.id for x in p.code if x.text == DRAIN}
        fixed = [
            bits(rotation._vg(set(live[i]) | set(x.writes)))
            for i, x in enumerate(p.code)
        ]
        for a, (lo, w, sites) in enumerate(self.nodes):
            old = span(lo, w)
            self.width.append(w)
            self.address.append(lo)
            self.original.append(old)
            token = 1 << (512 + a)
            defined = 0
            for i in range(sites[0], sites[-1] + 1):
                x = p.code[i]
                if i in sites:
                    if g.vector(x):
                        add[i] = (add[i] & ~(old << 256)) | token
                    else:
                        defined |= bits(rotation._vg(x.writes))
                        use[i] = (use[i] & ~(old | (old << 256))) | token
                fixed[i] &= ~defined
        # Store sources remain occupied until the next interlock on every
        # path. The exact check below (loan.verify_async) is independent.
        stores = [
            bits(rotation._vg(x.reads)) if x.memory == "ds:W" else 0 for x in p.code
        ]
        clears = {
            x.id
            for x in p.code
            if g.vector(x) or g.stream(x) == "vm" or wait_limits(x).get("lgkm") == 0
        }
        held, _ = propagation(succ, stores, clears)
        for a, (lo, w, sites) in enumerate(self.nodes):
            region = self.pool & ~self.original[a]
            for i in range(sites[0], sites[-1] + 1):
                region &= ~fixed[i]
            for i in sites:
                # No sequential substitution can capture a different operand.
                region &= ~bits(rotation._vg(p.code[i].reads + p.code[i].writes))
                if g.stream(p.code[i]):
                    region &= ~held[i]
            self.options.append(starts(w, region) | (1 << lo))
            for b in range(a):
                other = self.nodes[b][2]
                if sites[0] <= other[-1] and other[0] <= sites[-1]:
                    self.links[a] |= 1 << b
                    self.links[b] |= 1 << a
        self.constraints(p, succ, add, use)

    def constraints(self, p, succ, add, use):
        pred = [[] for _ in p.code]
        for i in succ:
            for j in succ[i]:
                pred[j].append(i)
        self.before, self.prior = propagation(succ, add, self.stops)
        self.after, self.later = propagation(pred, use, self.stops)
        for i, x in enumerate(use):
            if x:
                require(
                    self.block(self.before[i], x, self.options, self.links),
                    "unsupported fixed VA hazard",
                )

    def block(self, pending, requests, options, links):
        """A changed return must not overlap an older VALU use on any path."""
        if pending & requests & ((1 << 512) - 1):
            return False
        sources = pending >> 512
        outputs = requests >> 512
        if sources & outputs:
            return False
        for nodes, other, busy in (
            (sources, outputs, (requests >> 256) & WORD),
            (outputs, sources, (pending | (pending >> 256)) & WORD),
        ):
            for a in indices(nodes):
                options[a] &= starts(self.width[a], WORD ^ busy)
                if not options[a]:
                    return False
                links[a] |= other
        return True

    @staticmethod
    def closure(site, removed, flow, jumps):
        """Follow every bypassed drain, including loop back edges."""
        visited = 0
        todo = 1 << site
        result = 0
        while todo:
            low = todo & -todo
            todo -= low
            visited |= low
            j = low.bit_length() - 1
            result |= flow[j]
            todo |= jumps[j] & removed & ~visited
        return result

    def solve(self, options, links, current):
        """Repair only conflicts. Unchanged colors are legal until displaced."""
        pool = [
            (1 << old) if choices >> old & 1 else 0
            for old, choices in zip(current, options)
        ]
        busy = [span(lo, w) for lo, w in zip(current, self.width)]
        move = {i for i, c in enumerate(pool) if not c}
        for i, edges in enumerate(links):
            for j in indices(edges & ((1 << i) - 1)):
                if busy[i] & busy[j]:
                    move.add(i)
                    move.add(j)
        if not move:
            return current
        trials = 0

        def assign(choices, required, pinned):
            nonlocal trials
            trials += 1
            if trials > self.max_visits:
                return
            if not required:
                return [x.bit_length() - 1 for x in pool]
            i = min(
                required,
                key=lambda x: (choices[x].bit_count(), -links[x].bit_count(), x),
            )
            adj = list(indices(links[i] & ~pinned))

            def cost(lo):
                blockers = span(lo, self.width[i])
                return (
                    sum(bool(busy[j] & blockers) for j in adj if j not in required),
                    lo != current[i],
                    lo != self.address[i],
                    (lo - self.address[i]) % 4 != 0,
                    lo,
                )

            for lo in sorted(indices(choices[i]), key=cost):
                block = span(lo, self.width[i])
                nxt = choices.copy()
                movers = required - {i}
                for j in adj:
                    nxt[j] &= starts(self.width[j], WORD ^ block)
                    if not nxt[j]:
                        break
                    if busy[j] & block:
                        movers.add(j)
                else:
                    pool[i] = 1 << lo
                    result = assign(nxt, movers, pinned | (1 << i))
                    if result is not None:
                        return result
                    pool[i] = 1 << current[i]
                if trials > self.max_visits:
                    return

        return assign(options, move, 0)

    def schedule(self, sites, reverse=False):
        options = self.options.copy()
        links = self.links.copy()
        colors = self.address
        removed = 0
        for site in sorted(sites, reverse=reverse):
            prev = self.closure(site, removed, self.before, self.prior)
            nxt = self.closure(site, removed, self.after, self.later)
            if not prev or not nxt:
                continue
            more = options.copy()
            graph = links.copy()
            if not self.block(prev, nxt, more, graph):
                continue
            trial = self.solve(more, graph, colors)
            if trial:
                options, links, colors = more, graph, trial
                removed |= 1 << site
        return [
            {"lo": lo, "width": w, "sites": list(sites), "target": k}
            for (lo, w, sites), k in zip(self.nodes, colors)
            if k != lo
        ], list(indices(removed))


def replay(p, loops, runs, edits, *, allowed, scopes):
    return _replay(p, loops, runs, edits, allowed, scopes, partial=False)


def _replay(p, loops, runs, edits, allowed, scopes, *, partial):
    """Check the substituted CFG with no dependence on the proposal graph."""
    validate(p, mandatory=True)
    from .witness import ONE
    threshold = ONE if partial else RELAXED
    _, segments = g.ranges(
        p, loops, allowed, scopes, include_fences=True, include_partial=partial
    )
    remaining = {i for s in segments for i in s if p.code[i].text == DRAIN}
    require(
        edits
        and all(type(i) is int for i in edits)
        and sorted(set(edits)) == edits
        and set(edits) <= remaining,
        "unauthorized drain change",
    )
    fresh, valid = alternation.domain(p, segments)
    declarations = re.findall(allocation.COUNT, p.source)
    high = max(
        (v for x in p.code for v in rotation._vg(x.reads + x.writes)), default=-1
    )
    require(
        runs and len(declarations) == 1 and high < int(declarations[0][1]) <= 256,
        "bad coloring declaration",
    )
    succ, _ = cfg(p)
    live = liveness(p.code, succ)
    donors, _ = rotation._pool(p, live)
    eligible = fresh | donors | loan.donors(p)
    versions = set(valid)
    reserved = [0] * len(p.code)
    for run in runs:
        lo, width, sites = run["lo"], run["width"], tuple(run["sites"])
        require(
            (lo, width, sites) in versions
            and type(run["target"]) is int
            and all(type(i) is int for i in (lo, width, *sites)),
            "unproved lifetime",
        )
        versions.remove((lo, width, sites))
        regs = set(loan.regs(run))
        require(
            regs <= eligible and regs.isdisjoint(range(lo, lo + width)), "invalid color"
        )
        chosen = bits(regs)
        for i in range(sites[0], sites[-1] + 1):
            require(not reserved[i] & chosen, "intersecting physical lifetimes")
            reserved[i] |= chosen
        for i in sites:
            require(
                regs.isdisjoint(rotation._vg(p.code[i].reads + p.code[i].writes)),
                "overlapping original operand",
            )

    base, record = g.recolor(p, runs)
    loan.verify_versions(p, base, runs)
    updated = liveness(base.code, succ)
    for s in segments:
        for i in (s.start, *succ[s.stop - 1]):
            require(live[i] == updated[i], "changed boundary liveness")
    for run in runs:
        sites = run["sites"]
        regs = {f"v{i}" for i in loan.regs(run)}
        for i in range(sites[0], sites[-1] + 1):
            x = base.code[i]
            if i not in sites:
                require(regs.isdisjoint(x.reads + x.writes), "overlapping physical use")
        require(
            all(regs.isdisjoint(updated[j]) for j in succ[sites[-1]]),
            "live after substitution",
        )

    limits = {i: threshold for i in edits}
    child = parse(base.render(list(range(len(p.code))), limits, flat=True))
    require(
        child.labels == base.labels
        and child.boundaries == base.boundaries
        and [x.text for x in child.code]
        == [limits.get(i, x.text) for i, x in enumerate(base.code)],
        "changed drain coordinates",
    )
    loan.verify_async(child, rotation.targets(runs))
    return child, {
        "allocation": record,
        "depctr": {"moves": {}, "limits": {str(i): threshold for i in edits}},
    }


def variants(p, loops, *, allowed, scopes, limit=2, allow_growth=True, max_visits=128):
    """Bound search, never validation. Offer both directions at most once."""
    if (
        not p.code
        or p.code[0].dep_mode != 2
        or not allocation.direct_versions(p)
        or limit <= 0
    ):
        return
    loops = tuple(loops)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    _, segments = g.ranges(p, loops, allowed, scopes, include_fences=True)
    sites = {i for s in segments for i in s if p.code[i].text == DRAIN}
    if not sites:
        return
    try:
        graph = Network(p, segments, allow_growth=allow_growth, max_visits=max_visits)
    except ValueError:
        return
    if not graph.nodes:
        return
    seen = set()
    layouts = [(*graph.schedule(sites, reverse), reverse) for reverse in (False, True)]
    # Rank structural proposals only. Hardware timing decides between them.
    for runs, edits, reverse in sorted(
        layouts, key=lambda row: (-len(row[1]), len(row[0]))
    ):
        if not runs or not edits:
            continue
        try:
            q, record = replay(p, loops, runs, edits, allowed=allowed, scopes=scopes)
        except ValueError:
            continue
        if q.source in seen:
            continue
        seen.add(q.source)
        yield "coloring_" + ("back" if reverse else "forward"), q, record
        limit -= 1
        if not limit:
            return
