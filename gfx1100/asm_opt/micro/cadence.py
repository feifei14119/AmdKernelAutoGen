"""Time-guided vector scheduling in intervals with fixed synchronization events.

Proposals only. A replay against the original operands, asynchronous queues,
control cuts and operator contract is still required before execution.
"""

from gpu_sim.fast import State
from .tiered import compile_paths


def _arcs(layout):
    movable, fixed, _, lo, hi, parents = layout
    # The next fixed event becomes ready iff every preceding deadline was met.
    need = {i: 0 for i in movable}
    deadlines = [0] * len(fixed)
    flags = {i: 1 << k for k, i in enumerate(movable)}
    for i in movable:
        if hi[i] < len(fixed):
            deadlines[hi[i]] |= flags[i]
        for j in parents[i]:
            need[i] |= flags.get(j, 0)
    return flags, need, deadlines


def arrange(layout, ops, start, width, late):
    ids, fixed, _, lo, hi, _ = layout
    flags, need, deadlines = _arcs(layout)
    # Paths differing only in an earlier timing decision are *not* equivalent.
    # Keep several live timings. The width cap is an explicit heuristic.
    total = sum(ops[i].service for i in ids)
    beam = [(0, 0, total, start, ())]
    for _ in range(len(ids) + len(fixed)):
        layer = []
        for k, done, work, state, route in beam:
            choices = []
            if k < len(fixed) and not deadlines[k] & ~done:
                choices.append(fixed[k])
            ready = [
                i
                for i in ids
                if not (done & flags[i] or need[i] & ~done) and lo[i] <= k <= hi[i]
            ]
            if ready:
                # Sample both urgent consumers and ready work that can hide
                # their latency. Do not enumerate equivalent permutations.
                urgent = min(ready, key=lambda i: (hi[i], i))
                head = min(
                    ready,
                    key=lambda i: (
                        max((state.ready[r] for r in ops[i].read), default=0),
                        hi[i],
                        i,
                    ),
                )
                choices.append(urgent)
                if head != urgent:
                    choices.append(head)
            for j in choices:
                step = state.fork()
                step.step(ops[j])
                left = work - (ops[j].service if j in flags else 0)
                nxt = k + int(j not in flags)
                # Favor feeding all engines while hiding queue and port stalls.
                compute = max(step.clock, step.ports[0]) + left
                rank = (
                    max(compute, step.tail) if late else compute,
                    step.clock,
                    step.tail,
                    -nxt,
                )
                layer.append(
                    (rank, nxt, done | flags.get(j, 0), left, step, route + (j,))
                )
        if not layer:
            return None
        layer.sort(key=lambda x: x[0])
        beam = [row[1:] for row in layer[:width]]
    _, _, _, state, order = beam[0]
    return order, state


def proposals(p, loops, plans, model):
    if model is None or not plans:
        return
    paths = compile_paths(p, loops, model)
    windows = {span.start: (span, layout) for span, layout in plans}
    for weighted in (False, True):
        order = list(range(len(p.code)))
        done = set()
        for seq, ops, _ in paths:
            for j in seq:
                if j in done or j not in windows:
                    continue
                span, layout = windows[j]
                if not all(i in ops for i in span):
                    continue
                row = spread(layout, ops, weighted)
                if row:
                    order[span.start : span.stop] = row
                    done.add(j)
        yield f"spread_{int(weighted)}", order
    for width, late in ((1, False), (4, True), (4, False)):
        order = list(range(len(p.code)))
        done = set()
        for seq, ops, _ in paths:
            ids = list(seq)
            state = State()
            for j in ids:
                state.step(ops[j])
            at = 0
            while at < len(ids):
                j = ids[at]
                if j in windows and j not in done:
                    span, layout = windows[j]
                    if ids[at : at + len(span)] == list(span):
                        result = arrange(layout, ops, state, width, late)
                        if result:
                            row, state = result
                            order[span.start : span.stop] = row
                            done.add(j)
                            at += len(row)
                            continue
                if order[j] not in ops:
                    return
                state.step(ops[order[j]])
                at += 1
        yield f"timed_{width}_{int(late)}", order


def spread(layout, ops, weighted):
    """Share fixed-stream issue slots until the next release of new work.

    Start a cohort at the first legal slot. End at the first new release
    or its own deadline, whichever comes first. Weight the intervening
    requests by either issue or service, not by opcode or operand layout.
    """
    from collections import defaultdict
    from bisect import bisect_left

    ids, fixed, _, lo, hi, parents = layout
    cost = [0]
    for j in fixed:
        x = ops[j]
        cost.append(cost[-1] + max(1, x.issue, x.service if weighted else 0))
    cohorts = defaultdict(list)
    for i in ids:
        cohorts[lo[i]].append(i)
    starts = sorted(cohorts) + [len(fixed)]
    buckets = defaultdict(list)
    assigned = {}
    for start, stop in zip(starts, starts[1:]):
        group = cohorts[start]
        total = sum(max(1, ops[i].service) for i in group)
        elapsed = 0
        for i in group:
            end = min(hi[i], stop)
            target = cost[start] + (cost[end] - cost[start]) * elapsed / total
            k = bisect_left(cost, target, start, end + 1)
            # Lo/hi already include transitive register and plugin bounds.
            k = max([k] + [assigned[j] for j in parents[i] if j in assigned])
            if k > hi[i]:
                return None
            assigned[i] = k
            buckets[k].append(i)
            elapsed += max(1, ops[i].service)
    result = []
    for k, i in enumerate(fixed):
        result.extend(buckets[k])
        result.append(i)
    return result + buckets[len(fixed)]
