"""Single-construction scheduling on certified Domain regions.

Only Space controls readiness. Timing arcs are advisory, never authorization
to reorder or remove waits. The caller must still replay ISA and plugin proofs.
"""

from collections import defaultdict
from heapq import nlargest
from math import ceil
from time import process_time

from gpu_sim.fast import State, resource_floor
from gpu_sim.fast.reservation import replay

from ..core import digest, require
from ..space import bits
from .tiered import compile_paths


def _blocks(domain, ids, regions):
    """Partition one dynamic lap into fixed steps and whole mobile regions."""
    at = 0
    while at < len(ids):
        i = ids[at]
        if i not in domain.owner:
            yield [i], None
            at += 1
        else:
            span, space = regions[domain.owner[i]]
            require(ids[at:at + len(span)] == span, "partial weighted region")
            yield span, space
            at += len(span)


def _timing(domain, blocks, ops):
    """Use issue separation for order and result availability for data flow."""
    seq = [i for span, _ in blocks for i in span]
    where = {i: k for k, i in enumerate(seq)}
    arcs = {i: {} for i in seq}
    carried = {}
    previous = []
    for span, space in blocks:
        for j, i in enumerate(span):
            parents = [span[k] for k in bits(space.need[j])] if space else []
            for src in parents or previous:
                arcs[src][i] = ops[src].issue
        previous = [i for i in span if not arcs[i]]
    for e in domain.graph["edges"]:
        a, b = e.src, e.dst
        if a not in where or b not in where:
            continue
        if e.kind not in ("RAW", "WAW", "WAR"):
            continue
        gap = ops[a].issue if e.kind == "WAR" else max(ops[a].issue, ops[a].latency)
        if e.distance:
            key = (a, b, e.distance)
            carried[key] = max(gap, carried.get(key, 0))
        elif where[a] < where[b]:
            arcs[a][b] = max(gap, arcs[a].get(b, 0))
    return seq, arcs, carried


def _windows(seq, ops, arcs, carried):
    """One forward and reverse sweep, plus one-lap recurrence estimates.

    Each carried edge closing an ordinary path contributes a cycle ratio.
    Cycles with multiple back edges may require a longer period. Keep excess
    visible instead of retrying placement or assuming a feasible II.
    """
    early = dict.fromkeys(seq, 0)
    bottom = {i: max(ops[i].issue, ops[i].latency) for i in seq}
    for i in seq:
        for j, gap in arcs[i].items():
            early[j] = max(early[j], early[i] + gap)
    for i in reversed(seq):
        for j, gap in arcs[i].items():
            bottom[i] = max(bottom[i], gap + bottom[j])
    rec = 0
    returns = defaultdict(list)
    for (src, dst, distance), gap in carried.items():
        returns[dst].append((src, distance, gap))
    for dst, edges in returns.items():
        length = {dst: 0}
        for i in seq:
            if i in length:
                for j, gap in arcs[i].items():
                    length[j] = max(length.get(j, 0), length[i] + gap)
        for src, distance, gap in edges:
            if src in length:
                rec = max(rec, (length[src] + gap) / distance)
    work = resource_floor(list(ops.values()))["period"]
    ii = ceil(max(work, rec))
    for (src, dst, distance), gap in carried.items():
        bottom[src] = max(bottom[src], gap + bottom[dst] - ii * distance)
        early[dst] = max(early[dst], early[src] + gap - ii * distance)
    for i in seq:
        for j, gap in arcs[i].items():
            early[j] = max(early[j], early[i] + gap)
    for i in reversed(seq):
        for j, gap in arcs[i].items():
            bottom[i] = max(bottom[i], gap + bottom[j])
    return early, bottom, dict(resource=work, recurrence=rec, target=ii,
                               excess=max(0, max(early[i] + bottom[i] for i in seq) - ii))


class _Pressure:
    """Uniform service density over a folded ASAP..ALAP reservation window."""

    def __init__(self, ops, early, bottom, ii):
        self.ii = ii
        self.calendar = defaultdict(float)
        self.windows = {}
        for i, op in ops.items():
            start = ceil(early[i])
            last = max(start, ceil(ii - bottom[i]))
            width = min(ii, last - start + ceil(op.service))
            self.windows[i] = start, width, op.service / width
            self.update(i, op, 1)

    def update(self, i, op, sign):
        start, width, density = self.windows[i]
        for t in range(start, start + width):
            self.calendar[op.port, t % self.ii] += sign * density

    def conflict(self, i, op, service):
        start, width, density = self.windows[i]
        total = 0
        for t in range(ceil(service), ceil(service) + ceil(op.service)):
            own = density if (t - start) % self.ii < width else 0
            total += max(0, self.calendar[op.port, t % self.ii] - own)
        return total


def _construct(domain, ids, ops, regions, order, visited, mode, stats):
    blocks = list(_blocks(domain, ids, regions))
    seq, arcs, carried = _timing(domain, blocks, ops)
    early, bottom, window = _windows(seq, ops, arcs, carried if mode == "E" else {})
    pressure = None
    if mode == "E":
        stats["windows"].append(window)
        pressure = _Pressure(ops, early, bottom, window["target"])
    state = State()
    work = defaultdict(float)
    issue = 0
    for op in ops.values():
        work[op.port] += op.service
        issue += op.issue

    for span, space in blocks:
        new = space is not None and span[0] not in visited
        mask, available, last = 0, space.initial if new else 0, None
        for pos in span:
            choices = ([span[j] for j in bits(space.choices(available, last))]
                       if new else [order[pos]])
            if mode == "C":
                chosen = max(choices, key=bottom.get)
            else:
                # Forecast the cost of leaving an urgent ready peer behind.
                # Pending completions overlap port service and issue work.
                projected = {i: state.preview(ops[i]) for i in choices}
                stats["previews"] += len(choices)

                # max_j(max(clock, service_j) + bottom_j) splits into
                # two maxima. Keep runners-up to exclude the chosen node.
                tails = nlargest(2, choices, key=bottom.get)
                arrivals = nlargest(2, choices, key=lambda j: projected[j].service + bottom[j])

                def rank(i):
                    x, r = ops[i], projected[i]
                    after = r.state
                    finish = max(after.clock + issue - x.issue, after.tail,
                                 r.service + bottom[i])
                    for port, remaining in work.items():
                        left = remaining - (x.service if port == x.port else 0)
                        if left > 0:
                            finish = max(finish, max(after.clock, after.ports[port]) + left)
                    if len(choices) > 1:
                        tail = tails[int(tails[0] == i)]
                        peer = arrivals[int(arrivals[0] == i)]
                        finish = max(finish, after.clock + bottom[tail],
                                     projected[peer].service + bottom[peer])
                    if pressure:
                        conflict = pressure.conflict(i, x, r.service)
                        late = max(0, r.service + bottom[i] - window["target"])
                        return finish, r.stall, late, conflict, -bottom[i], r.pressure
                    return finish, r.stall, -bottom[i], r.pressure

                chosen = min(choices, key=rank)
                state = projected[chosen].state
                stats["commits"] += 1
                op = ops[chosen]
                work[op.port] -= op.service
                issue -= op.issue
                if pressure:
                    pressure.update(chosen, op, -1)
            if new:
                last = chosen - span[0]
                mask, available = space.advance(mask, available, last)
                order[pos] = chosen
        if new:
            visited.add(span[0])


def schedule(domain, model, mode, *, loops=()):
    """Return one static permutation and advisory metrics, never a fallback.

    Shared regions are constructed on first encounter, then replayed on
    other paths. With no paths only independent region-local state is known.
    """
    start = process_time()
    require(mode in ("C", "D", "E"), "unknown weighted mode")
    regions = {span[0]: (span, hard) for span, _, hard, _ in domain.regions}
    paths = [dict(positions=list(loop["positions"]), period=loop.get("period", 1))
             for loop in loops]
    cyclic = bool(paths)
    if not paths:
        paths = [dict(positions=span, period=1) for span, _ in regions.values()]
    for path in paths:
        ids = path["positions"]
        require(ids and len(set(ids)) == len(ids)
                and all(type(i) is int and 0 <= i < len(domain.ids) for i in ids)
                and type(path["period"]) is int and path["period"] > 0,
                "invalid weighted path")
    compiled = compile_paths(domain.p, paths, model)
    order, visited = domain.ids.copy(), set()
    stats = dict(mode=mode, candidates=1, previews=0, commits=0, periods=[], windows=[],
                 profile=digest(model.p), paths="loops" if cyclic else "isolated_regions",
                 waves=model.waves, cache=model.cache, shared_dispatch=model.shared_dispatch,
                 entry_state="cold_per_path", window_unit="cycles_per_path",
                 period_unit="cycles_per_step")
    for ids, ops, _ in compiled:
        _construct(domain, ids, ops, regions, order, visited, mode, stats)
    require(domain.accepts(order), "weighted order rejected by domain")
    stats.update(regions=len(visited), uncovered_regions=len(regions) - len(visited),
                 moved=sum(a != b for a, b in enumerate(order)), cpu_seconds=process_time() - start)
    if cyclic:
        stats["periods"] = [replay([ops[order[i]] for i in ids], steps, model=model)
                            for ids, ops, steps in compiled]
    return order, stats
