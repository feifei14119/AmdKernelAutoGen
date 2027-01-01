"""Concentrate Mode 2 releases without prematurely waiting on memory.

The cut optimizes arithmetic issue *opportunities* for fixed queue and guard
streams. Neither an estimated cycle count nor an authority to remove waits.
"""

from bisect import bisect_right
from collections import Counter, defaultdict, deque
from math import ceil, isfinite
from time import monotonic

from gpu_sim.isa import decode

from ..analysis import wait_limits
from ..core import require
from ..depctr import DRAIN, validate
from . import anchors, bridge, frontier
from . import generations as g
from .streams import stream


class _Stop(Exception):
    pass


class _Budget:
    """Deterministic work caps, optional external monotonic cancellation."""

    def __init__(self, deadline):
        self.left = 2_000_000
        self.deadline = deadline

    def check(self, cost=0):
        self.left -= cost
        if self.left < 0 or self.deadline is not None and monotonic() >= self.deadline:
            raise _Stop


_HARD = 1 << 48


class _Cut:
    """Threshold graph for max(x + gap - y, 0). IDs 0,1 = source,sink."""

    def __init__(self, budget):
        self.budget = budget
        self.adj = [[], []]
        self.capacity = []
        self.to = []
        self.zero = self.var(0, 0)

    def add(self, u, v, cost):
        if u == v or u == 1 or v == 0:
            return
        if len(self.to) >= 100_000:
            raise _Stop
        self.adj[u].append(len(self.to))
        self.adj[v].append(len(self.to) + 1)
        self.to.extend((v, u))
        self.capacity.extend((cost, 0))

    def var(self, lo, hi):
        start = len(self.adj)
        if start + hi - lo > 12000:
            raise _Stop
        for i in range(start, start + hi - lo):
            self.adj.append([])
            if i > start:
                self.add(i, i - 1, _HARD)
        return lo, hi, start

    def arc(self, x, y, gap, cost=_HARD):
        a, b, s = x
        c, d, t = y
        # Constant terms do not affect the cut. Skip them even for very
        # long latency estimates. Work per arc is bounded by the domains.
        if a + gap > d and cost == _HARD:
            raise _Stop
        for k in range(c - gap + 1, min(a, d - gap) + 1):
            self.add(0, t + k + gap - c - 1, cost)
        for k in range(max(c - gap, a) + 1, b + 1):
            self.add(s + k - a - 1, 1 if k + gap > d else t + k + gap - c - 1, cost)

    def solve(self):
        # Iterative Dinic. Long implication chains must not exhaust Python's stack.
        edges, to, cap = self.adj, self.to, self.capacity
        while True:
            self.budget.check(len(to) + len(edges))
            level = [-1] * len(edges)
            level[0] = 0
            queue = [0]
            for u in queue:
                for e in edges[u]:
                    v = to[e]
                    if cap[e] and level[v] < 0:
                        level[v] = level[u] + 1
                        queue.append(v)
            if level[1] < 0:

                def value(var, level=level):
                    a, b, start = var
                    return a + sum(level[k] >= 0 for k in range(start, start + b - a))

                return value
            head = [0] * len(edges)
            path = []
            u = 0
            self.budget.check(len(to))
            while True:
                if u == 1:
                    self.budget.check(len(path))
                    amount = min(cap[e] for e in path)
                    if amount >= _HARD:
                        raise _Stop
                    for e in path:
                        cap[e] -= amount
                        cap[e ^ 1] += amount
                    u = 0
                    path.clear()
                while head[u] < len(edges[u]):
                    e = edges[u][head[u]]
                    v = to[e]
                    if cap[e] and level[v] == level[u] + 1:
                        path.append(e)
                        u = v
                        break
                    head[u] += 1
                else:
                    if not path:
                        break
                    u = to[path.pop() ^ 1]
                    head[u] += 1


def _window(graph, w, layout):
    jobs, fixed, _, lo, hi, predecessors = layout
    n = len(jobs)
    # C[t+1] counts jobs through gap t (before event t).
    counts = [graph.zero]
    for t in range(len(fixed)):
        counts.append(
            graph.var(
                sum(h <= t for h in hi.values()), sum(l <= t for l in lo.values())
            )
        )
        graph.arc(counts[-2], counts[-1], 0)
    counts.append(graph.var(n, n))
    # Hall: every interval has enough slots for all jobs trapped inside it.
    for a in sorted(set(lo.values())):
        ends = Counter(hi[j] for j in jobs if lo[j] >= a)
        demand = 0
        for b, num in sorted(ends.items()):
            demand += num
            graph.arc(counts[a], counts[b + 1], demand)

    def render(value):
        left = set(jobs)
        row = []
        for t in range(len(fixed) + 1):
            for _ in range(value(counts[t + 1]) - value(counts[t])):
                job = min(
                    (j for j in left if lo[j] <= t),
                    key=lambda j: (hi[j], j),
                    default=None,
                )
                if job is None or t > hi[job] or left.intersection(predecessors[job]):
                    raise _Stop
                left.remove(job)
                row.append(job)
            if t < len(fixed):
                row.append(fixed[t])
        restored = anchors.restore(w, row)
        if left or not restored or restored[1] is not None:
            raise _Stop
        return restored[0]

    at = {j: counts[t + 1] for t, j in enumerate(fixed) if j is not None}
    return at, render


def _metadata(p, active, model, units):
    work, latency = {}, {}
    for i in sorted(active):
        x = p.code[i]
        if not g.vector(x) and not stream(x):
            continue
        decoded = decode(x.text, dep_mode=x.dep_mode)
        if g.vector(x) and units is not None and decoded.unit not in units:
            continue
        op = model.compile(decoded)
        if g.vector(x):
            work[i] = getattr(op, "service", None)
        else:
            latency[i] = getattr(op, "latency", None)
    if (
        not work
        or not latency
        or not all(
            type(t) in (float, int) and isfinite(t) and t > 0
            for t in (*work.values(), *latency.values())
        )
    ):
        raise _Stop
    # Count service opportunities, not latency or completion of arithmetic.
    unit = min(work.values())
    return set(work), {i: ceil(t / unit) for i, t in latency.items()}


def _requests(code, loops, work, distances):
    """Opportunity terms only. Explicit queue prefixes, no inferred readiness."""
    terms = Counter()
    for loop in loops:
        queues = defaultdict(deque)
        total = 0
        ids = loop["positions"]
        # One more traversal for suffixes outstanding at a periodic backedge.
        for turn in range(2 if loop.get("period") else 1):
            for i in ids:
                x = code[i]
                total += i in work
                if i in distances:
                    queues[x.counter].append((turn, i, total))
                elif x.memory or x.counter in ("vm", "lgkm"):
                    queues.clear()
                for c, n in wait_limits(x).items():
                    if n >= 63:
                        continue
                    while len(queues[c]) > n:
                        issued, load, before = queues[c].popleft()
                        if issued == 0:
                            terms[load, i, distances[load] - (total - before)] += 1
    return terms


def _reserve(windows, order, terms):
    # Starting from a solved order, reserve enough jobs after each request
    # to retain its clipped lead if its wait does not advance. These are
    # proposal hints only. A second cut jointly re-solves all windows.
    shifts = {}
    for span, w in windows:
        count = 0
        for i in span:
            if i in w.lo:
                count += 1
            else:
                shifts[i] = -count
        count = 0
        for j in order[span.start : span.stop]:
            if j in w.lo:
                count += 1
            else:
                shifts[j] += count
    slack = {}
    for load, wait, missing in terms:
        room = max(0, shifts.get(wait, 0) - shifts.get(load, 0) - missing)
        slack[load] = min(room, slack.get(load, room))
    cuts = {}
    for span, w in windows:
        if not w.slots:
            continue
        # A job of rank r must stay after any request with allowance < r.
        required = {}
        base = {}
        rank = gap = floor = 0
        for i in order[span.start : span.stop]:
            if i in w.lo:
                rank += 1
                floor = max(floor, base.get(rank, 0))
                required[i] = max(floor, w.lo[i])
            elif i not in w.original:
                gap += 1
                if i in slack:
                    base[rank + slack[i] + 1] = gap
        # Stab all reserved intervals with a subset of original release points.
        points = w.slots[:1]
        for j, due in sorted(w.due.items(), key=lambda item: item[1]):
            if points[-1] < required[j]:
                idx = bisect_right(w.slots, due) - 1
                if idx < 0 or w.slots[idx] < required[j]:
                    points = w.slots
                    break
                points.append(w.slots[idx])
        cuts[span.start] = sorted(set(points))
    return cuts


def _propose(p, windows, terms, budget, style):
    graph = _Cut(budget)
    slots = {}
    renderers = []
    for span, w in windows:
        budget.check(len(span) * len(w.ops))
        pts = sorted(set(w.slots))
        if isinstance(style, dict):
            pts = style.get(span.start, pts)
        elif style != "pinned":
            trial = anchors.cuts(w, style)
            if trial and len(trial) <= len(pts):
                pts = trial
        layout = anchors._layout(w, pts)
        if layout is None:
            continue
        at, render = _window(graph, w, layout)
        renderers.append((span, render))
        before = 0
        for i in span:
            if i in at:
                slots[i] = at[i], before
            else:
                before += i in w.lo
    for (load, wait, missing), freq in terms.items():
        x, a = slots.get(load, (graph.zero, 0))
        y, b = slots.get(wait, (graph.zero, 0))
        graph.arc(x, y, missing + b - a, freq)
    value = graph.solve()
    order = list(range(len(p.code)))
    for span, render in renderers:
        order[span.start : span.stop] = render(value)
    return order


def variants(
    p,
    loops,
    model,
    *,
    units=None,
    allowed=None,
    scopes=(),
    extra=(),
    fifo=False,
    limit=3,
    deadline=None,
):
    """Explicit opt-in. units selects gpu_sim decoder units, not named operators.

    deadline is an optional absolute monotonic time. Failure to fit returns
    fewer proposals and never a partial result. Cold replay uses anchors.replay.
    """
    if (
        limit <= 0
        or model is None
        or not p.code
        or p.code[0].dep_mode != 2
        or len(p.code) > 8192
        or deadline is not None
        and monotonic() >= deadline
    ):
        return
    loops = tuple(loops)
    if len(loops) > 256:
        return
    allowed = None if allowed is None else frozenset(allowed)
    units = None if units is None else frozenset(units)
    ids = [loop["positions"] for loop in loops]
    if sum(map(len, ids)) > 16384:
        return
    active = {i for path in ids for i in path}
    require(
        all(type(i) is int and 0 <= i < len(p.code) for i in active), "invalid path"
    )
    if not frontier.sortable(p.code) or not g.allocation.direct_versions(p):
        return
    if any(x.op == "s_waitcnt_depctr" and x.text != DRAIN for x in p.code):
        return
    validate(p, mandatory=True)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    extra = tuple(extra)
    if len(extra) > 100000 or sum(map(len, scopes)) > 16384:
        return
    pred = defaultdict(set)
    for e in extra:
        require(
            0 <= e.src < len(p.code)
            and 0 <= e.dst < len(p.code)
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid lead edge",
        )
        if not e.distance:
            pred[e.dst].add(e.src)
    budget = _Budget(deadline)
    try:
        budget.check()
        try:
            work, distances = _metadata(p, active, model, units)
        except (ValueError, KeyError, OverflowError):
            return
        terms = _requests(p.code, loops, work, distances)
        if not terms:
            return
        movable = active if allowed is None else active.intersection(allowed)
        movable = {i for i in movable if not g.vector(p.code[i]) or i in work}
        _, spans = g.ranges(p, loops, movable, scopes, include_fences=True)
        if len(spans) > 128 or any(len(s) > 512 for s in spans):
            return
        budget.check(sum(len(s) ** 2 for s in spans))
        waits = bridge.wait_view(p, fifo=fifo)
        future = frontier.future_accesses(p)
        windows = []
        for s in spans:
            budget.check()
            if w := anchors.window(p, s, future, waits, pred):
                windows.append((s, w))
        seen = {tuple(range(len(p.code)))}
        cuts = {}
        for style in ("pinned", "reserve", "pack", "area"):
            if limit <= 0:
                return
            budget.check()
            order = _propose(
                p, windows, terms, budget, cuts if style == "reserve" else style
            )
            if style == "pinned":
                cuts = _reserve(windows, order, terms)
            if tuple(order) in seen:
                continue
            seen.add(tuple(order))
            change = {
                "depctr": {
                    "merged_order": order,
                    "moves": {},
                    "limits": {},
                    "arithmetic": True,
                    "fifo": fifo,
                    "anchors": True,
                }
            }
            budget.check()
            try:
                child = anchors.replay(
                    p, loops, change, allowed=allowed, scopes=scopes, extra=extra
                )
            except ValueError:
                continue
            budget.check()
            yield "anchors_hall_" + style, child, change
            limit -= 1
    except _Stop:
        return


def colored(
    p,
    loops,
    model,
    *,
    units=None,
    allowed=None,
    scopes=(),
    extra=(),
    fifo=False,
    limit=4,
    deadline=None,
):
    """Change allocation first, then solve the new request/consumer windows.

    Each prefix has its own proof. Neither its timing nor its proof authorizes
    a permutation of the old program. Replay both versions before returning.
    """
    from . import alternation, rotation

    def expired():
        return deadline is not None and monotonic() >= deadline

    if (
        limit <= 0
        or expired()
        or not model
        or not p.code
        or len(p.code) > 8192
        or p.code[0].dep_mode != 2
        or not g.allocation.direct_versions(p)
        or not frontier.sortable(p.code)
        or any(x.op == "s_waitcnt_depctr" and x.text != DRAIN for x in p.code)
    ):
        return
    loops = tuple(loops)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    extra = tuple(extra)
    units = None if units is None else frozenset(units)
    allowed = None if allowed is None else frozenset(allowed)
    if (
        len(loops) > 256
        or sum(len(l["positions"]) for l in loops) > 16384
        or len(extra) > 100000
        or sum(map(len, scopes)) > 16384
    ):
        return
    validate(p, mandatory=True)
    _, spans = g.ranges(p, loops, allowed, scopes, include_fences=True)
    if (
        not spans
        or len(spans) > 128
        or max(map(len, spans)) > 512
        or sum(len(s) ** 2 for s in spans) > 2_000_000
    ):
        return
    if not any(g.stream(x) and x.memory.endswith(":R") for x in p.code):
        return
    plans = deque(
        [
            (True, iter(alternation.plans(p, spans))),
            (False, iter(rotation.plans(p, loops, spans))),
        ]
    )
    seen = {p.source}
    kwargs = {"allowed": allowed, "scopes": scopes, "extra": extra}
    # At most two distinct certified colorings, two schedules per prefix.
    # Interleave the pools before any fallback to a second coloring of one kind.
    attempts = 0
    while plans and attempts < 5 and len(seen) < 3:
        if expired():
            return
        fresh, it = plans.popleft()
        try:
            item = next(it, None)
        except ValueError:
            continue
        if not item:
            continue
        attempts += 1
        plans.append((fresh, it))
        label, runs = item
        if expired():
            return
        try:
            if fresh:
                base, record = alternation.prove(p, spans, runs)
            else:
                base, record = rotation.prove(p, loops, spans, runs)
        except ValueError:
            continue
        if base.source in seen:
            continue
        seen.add(base.source)
        channel = variants(
            base,
            loops,
            model,
            units=units,
            deadline=deadline,
            limit=2,
            fifo=fifo,
            **kwargs,
        )
        for name, child, edit in channel:
            proof = dict(edit, allocation=record)
            if fresh:
                proof["alternation"] = True
            if expired():
                return
            try:
                checked = anchors.replay(p, loops, proof, **kwargs)
            except ValueError:
                continue
            require(checked.source == child.source, "lead allocation replay drift")
            if expired():
                return
            yield (
                "anchors_color_" + label + "_" + name.removeprefix("anchors_hall_"),
                checked,
                proof,
            )
            limit -= 1
            if limit <= 0:
                return
