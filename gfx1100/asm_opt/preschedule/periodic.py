"""Whole-loop list scheduling over certified local permutation domains.

Timing is advisory. A path supplies a proposal, never permission to move
instructions on another path. The caller replays every path and proof.
"""
from collections import defaultdict
from dataclasses import dataclass
from math import inf

from gpu_sim.fast import State, resource_floor

from ..space import bits

STYLES = ("pressure", "calendar", "critical", "slack", "deadline", "lead")
BRIDGE_STYLES = ("group_pressure", "group_calendar", "group_critical", *STYLES)


def _dependences(ids, ops):
    """Cyclic last-writer RAW graph. Distances are whole traversals.

    WAR, WAW, implicit effects and asynchronous ordering remain enforced by
    the domain and proof adapters. This is a partial *timing* graph only.
    """
    last = {r: i for i in ids for r in ops[i].write}
    before = set()
    forward, back = [], []
    for j in ids:
        for i in sorted({last[r] for r in ops[j].read if r in last}):
            (forward if i in before else back).append((i, j, ops[i].latency))
        last.update(dict.fromkeys(ops[j].write, j))
        before.add(j)
    return forward, back


def _recurrence(forward, back):
    """Maximum cycle mean after contracting each lap to its carried values.

    Each arc between boundary nodes traverses zero or more forward edges
    and exactly one back edge. Karp's formula starts from a virtual source
    at all boundary nodes. Acyclic carried values contribute no bound.
    """
    roots = sorted({j for _, j, _ in back})
    if not roots:
        return 0
    incoming = defaultdict(dict)
    for start in roots:
        dist = {start: 0}
        for i, j, lag in forward:
            if i in dist:
                dist[j] = max(dist.get(j, -inf), dist[i] + lag)
        for i, j, lag in back:
            if i in dist:
                incoming[j][start] = max(incoming[j].get(start, -inf), dist[i] + lag)
    scores = [dict.fromkeys(roots, 0)]
    for _ in roots:
        last = scores[-1]
        scores.append({j: max((last[i] + d for i, d in arcs.items() if i in last),
                              default=-inf) for j, arcs in incoming.items()})
    n = len(roots)
    return max((min((v - s[j]) / (n - k) for k, s in enumerate(scores[:-1])
                    if j in s) for j, v in scores[-1].items() if v > -inf), default=0)


@dataclass
class Calendar:
    earliest: dict
    latest: dict
    preferred: dict
    report: dict


def calendar(ids, ops, steps, timing=None):
    """Propagate model ASAP/ALAP across the seam, in unrolled SCLK."""
    work = resource_floor([ops[i] for i in ids], steps)
    forward, back = _dependences(ids, ops)
    rec = _recurrence(forward, back)
    if timing and timing.period != steps:
        timing = None
    target = timing.target_ii if timing else 0
    lap = max(rec, steps * max(work["period"], target))
    early = dict.fromkeys(ids, 0)
    late = {i: lap - ops[i].issue for i in ids}
    # A longest simple path can visit each back-edge target at most once.
    for _ in range(len({j for _, j, _ in back}) + 1):
        for i, j, lag in forward:
            early[j] = max(early[j], early[i] + lag)
        for i, j, lag in reversed(forward):
            late[i] = min(late[i], late[j] - lag)
        changed = False
        for i, j, lag in back:
            d = lag - lap
            if early[i] + d > early[j]:
                early[j] = early[i] + d
                changed = True
            if late[j] - d < late[i]:
                late[i] = late[j] - d
                changed = True
        if not changed:
            break
    preferences = {}
    groups = defaultdict(list)
    if timing:
        for i in ids:
            w = timing.windows.get(i)
            if w:
                groups[w.event].append(i)
        for group in groups.values():
            w = timing.windows[group[0]]
            for k, i in enumerate(group):
                preferences[i] = w.preferred + k * w.span / len(group)
    report = dict(res_mii=work["period"], rec_mii=rec / steps, ports=work["ports"],
                  steps=steps, interval=lap / steps, target_ii=target or None,
                  carried=len(back), mapped=len(preferences),
                  infeasible=sum(early[i] > late[i] for i in ids),
                  scope="reduced_model_raw_only")
    return Calendar(early, late, preferences, report)


def _preview(state, op):
    child = state.fork()
    issue = child.step(op)
    return child, issue


def _choose(style, state, ops, available, cal, origin, work):
    def option(i):
        x = ops[i]
        # Materialize full queue diagnostics only for the pressure policy.
        if style == "pressure":
            ticket = state.preview(x)
            child, issue = ticket.state, ticket.issue
        else:
            child, issue = _preview(state, x)
        stall = issue - state.clock
        slack = cal.latest[i] - cal.earliest[i]
        target = cal.preferred.get(i, cal.earliest[i] + max(0, slack) / 2)
        # Project the end of each outstanding port train after committing
        # this launch. No resource constants beyond compiled model ops.
        bound = max(max(child.clock, free) + work[k] - (x.service if k == x.port else 0)
                    for k, free in enumerate(child.ports))
        if style == "calendar":
            rank = (stall + max(0, target + origin - issue), target, bound)
        elif style == "critical":
            rank = (stall, cal.latest[i], slack, bound)
        elif style == "pressure":
            # Prefer launches that can enter service without extending
            # queues when remaining port work and issue delay tie.
            rank = (bound, stall, ticket.service - issue, ticket.pressure,
                    -work[x.port], child.tail)
        elif style == "slack":
            rank = (stall, slack, -x.latency)
        elif style == "deadline":
            rank = (cal.latest[i], stall, bound)
        else:
            rank = (stall, -x.latency, bound)
        return rank, i, child

    _, j, child = min(map(option, available))
    work[ops[j].port] -= ops[j].service
    return j, child


def _warm(ids, ops, order=None):
    """Carry outstanding requests and port deadlines from a real lap."""
    state = State()
    work = [0.0] * len(state.ports)
    for i in ids:
        state.step(ops[order[i] if order else i])
        work[ops[i].port] += ops[i].service
    return state, work, state.clock


def arrange(domain, path, cal, style, *, strict=False, warm=None):
    ids, ops, _ = path
    order = domain.ids.copy()
    state, work, origin = _warm(ids, ops, warm)
    runs = {span[0]: (span, soft if strict else hard)
            for span, soft, hard, _ in domain.regions}
    offset = 0
    while offset < len(ids):
        i = ids[offset]
        if i not in runs or list(ids[offset:offset + len(runs[i][0])]) != runs[i][0]:
            state.step(ops[i])
            work[ops[i].port] -= ops[i].service
            offset += 1
            continue
        span, view = runs[i]
        mask, ready, last = 0, view.initial, None
        for pos in span:
            choices = (span[k] for k in bits(view.choices(ready, last)))
            j, state = _choose(style, state, ops, choices, cal, origin, work)
            order[pos] = j
            last = j - i
            mask, ready = view.advance(mask, ready, last)
        offset += len(span)
    return order


def _merge(layout, state, ops, cal, origin, work, style):
    """Issue movable work in its proved intervals against a fixed stream."""
    from ..micro.cadence import _arcs
    movable, fixed, drains, lo, hi, parents = layout
    if style.startswith("group_"):
        from ..micro.bridge import drain_groups
        slot, ends = drain_groups(layout)
        lo = {j: max(lo[j], drains[k - 1] + 1 if k else 0) for j, k in slot.items()}
        hi = {j: min(hi[j], ends[k]) for j, k in slot.items()}
        layout = movable, fixed, drains, lo, hi, parents
        style = style[len("group_"):]
    flags, need, deadlines = _arcs(layout)
    done = k = 0
    result = []
    for _ in range(len(movable) + len(fixed)):
        ready = [i for i in movable if not done & flags[i]
                 and not need[i] & ~done and lo[i] <= k <= hi[i]]
        if k < len(fixed) and not deadlines[k] & ~done:
            ready.append(fixed[k])
        if not ready:
            return None
        j, state = _choose(style, state, ops, ready, cal, origin, work)
        done |= flags.get(j, 0)
        k += int(j not in flags)
        result.append(j)
    return result, state


def merge_orders(p, loops, plans, model, timing, parent, target=None):
    """Alternative bridge orders using the same cut and generation proofs."""
    from ..micro.tiered import compile_paths
    if not plans or model is None:
        return
    windows = {span.start: (span, layout) for span, layout in plans}
    paths = compile_paths(p, loops, model)
    for index, (ids, ops, steps) in enumerate(paths):
        if len(ids) != len(set(ids)):
            continue
        cal = calendar(ids, ops, steps, timing)
        # A proved permutation can precede this bridge. Timing annotations
        # belong to original IDs, not their new physical slots.
        cal.preferred = {j: cal.preferred[parent[j]] for j in ids
                         if parent[j] in cal.preferred}
        for style in BRIDGE_STYLES:
            name = f"periodic_{index}_{style}"
            if target and target != name:
                continue
            order = list(range(len(p.code)))
            state, work, origin = _warm(ids, ops)
            offset = 0
            while offset < len(ids):
                i = ids[offset]
                if i in windows:
                    span, layout = windows[i]
                    if list(ids[offset:offset + len(span)]) == list(span):
                        result = _merge(layout, state, ops, cal, origin, work, style)
                        if not result:
                            break
                        seq, state = result
                        order[span.start:span.stop] = seq
                        offset += len(span)
                        continue
                state.step(ops[i])
                work[ops[i].port] -= ops[i].service
                offset += 1
            else:
                yield name, order
