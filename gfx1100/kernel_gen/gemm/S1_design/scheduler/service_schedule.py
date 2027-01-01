"""Construct and check one periodic macro-resource schedule at a proposed II.

Failure is inconclusive. No machine instructions or historic orders participate.
"""

from collections import defaultdict, deque
from math import isfinite
from gemm_ops import OperationContext
from .model import MATH, nodes
from .control_envelope import ADVANCE, MARKERS

EPS = 1e-6
FIXED = {"发射", "计算", "同步"}


def graph(group, period_tiles):
    index = {
        (tag, q % period_tiles, k): (i, q)
        for i, x in enumerate(group)
        for tag, q, k in [x.key]
    }
    if len(index) != len(group):
        raise ValueError("ambiguous period")
    for v, x in enumerate(group):
        for (tag, q, k), release in x.after.items():
            u, origin = index[tag, q % period_tiles, k]
            lag = group[u].lag(x.op, release)
            if x.op == ADVANCE and group[u].op in MATH:
                last = group[u]
                # Tail controls can overlap the last math initiation gap.
                # Full-group WAR edges to buffer reuse stay unchanged.
                lag = last.span - (last.span - last.costs["发射"]) / last.count
            yield u, v, lag, (origin - q) // period_tiles


def earliest(limits, edges, period):
    """Difference constraints, including wrap from last to first service."""
    out = [[] for _ in limits]
    for u, v, lag, d in edges:
        out[u].append((v, lag - d * period))
    queue = deque(range(len(limits)))
    pending = set(queue)
    times = [0.0] * len(limits)
    depth = [0] * len(limits)
    if any(upper < -EPS for upper in limits):
        return None
    while queue:
        u = queue.popleft()
        pending.remove(u)
        for v, lag in out[u]:
            at = times[u] + lag
            if at > times[v] + EPS:
                depth[v] = depth[u] + 1
                if at > limits[v] + EPS or depth[v] >= len(limits):
                    return None
                times[v] = at
                if v not in pending:
                    pending.add(v)
                    queue.append(v)
    return times


def serial(order, demand):
    return [
        (u, v, demand[u], int(i + 1 == len(order)))
        for i, (u, v) in enumerate(zip(order, order[1:] + order[:1]))
    ]


def verify(group, unit, period, evidence, *, ordered=False, spaced_math=False):
    """Replay on the original nodes without using solver order or slack."""

    def check(ok):
        if not ok:
            raise ValueError("invalid periodic service witness")

    starts, work = evidence["starts"], evidence["services"]
    check(isfinite(period) and period > 0 and evidence["period"] == period)
    check(len(starts) == len(work) == len(group))
    check(evidence["keys"] == [list(x.key) for x in group])
    lanes = defaultdict(list)
    for x, t, slots in zip(group, starts, work):
        check(isfinite(t) and 0 <= t and t + x.span <= period + EPS)
        check(set(slots) == {k for k, v in x.costs.items() if v})
        for k, start in slots.items():
            check(isfinite(start) and t - EPS <= start)
            if k in FIXED:
                check(start == t)
            else:
                check(start >= t + x.request_delay - EPS)
            if spaced_math and k == "发射" and x.op in MATH:
                for j in range(x.count):
                    at = start + j * x.span / x.count
                    lanes[k].append((at, at + x.costs[k] / x.count, t))
            else:
                lanes[k].append((start, start + x.costs[k], t))
    for u, v, lag, d in graph(group, unit):
        deadline = starts[v] + d * period
        check(starts[u] + lag <= deadline + EPS)
        for k, t in work[u].items():
            if k not in FIXED and group[v].op not in MARKERS:
                check(t + group[u].costs[k] <= deadline + EPS)
    for name, intervals in lanes.items():
        intervals.sort()
        for (_, end, issued), (at, _, following) in zip(intervals, intervals[1:]):
            if ordered and name not in FIXED:
                check(issued <= following + EPS)
            check(end <= at + EPS)
        check(intervals[-1][1] <= period + intervals[0][0] + EPS)


def construct(group, unit, period, *, ordered=False):
    """Retry whole calendars when a greedy channel choice blocks a later one."""
    result = _calendar(group, unit, period, ordered, "default")
    if result["status"] == "constructed" or result["stage"] in (
        "math_order",
        "service_windows",
    ):
        return result
    for policy in ("latest_start", "issue_first"):
        alternative = _calendar(group, unit, period, ordered, policy)
        if alternative["status"] == "constructed":
            return dict(alternative, calendar_policy=policy)
    return result


def _calendar(group, unit, period, ordered, policy):
    """Hold the reference math order. Try separate calendars for shared lanes."""
    deps = list(graph(group, unit))
    limits = [period - x.span for x in group]
    math = [i for i, x in enumerate(group) if x.op in MATH]
    edges = deps + serial(math, {i: group[i].span for i in math})
    if earliest(limits, edges, period) is None:
        return dict(status="unresolved", stage="math_order")
    outgoing = defaultdict(list)
    for u, v, _, d in deps:
        if group[v].op not in MARKERS:
            outgoing[u].append((v, d))
    lanes = defaultdict(dict)
    ref = {}
    owner = {}
    for i, x in enumerate(group):
        for name, cost in x.costs.items():
            if not cost or name == "计算":
                continue
            j = i
            if name not in FIXED:
                j = len(limits)
                owner[j] = i
                # A group must start in this period. Its requested service
                # can be queued into a later one, up to its first consumer.
                limits.append(
                    min(
                        (limits[v] + d * period - cost for v, d in outgoing[i]),
                        default=period,
                    )
                )
                edges.append((i, j, x.request_delay, 0))
                for v, d in outgoing[i]:
                    edges.append((j, v, cost, d))
            ref[i, name] = j
            lanes[name][j] = cost
    starts = earliest(limits, edges, period)
    if starts is None:
        return dict(status="unresolved", stage="service_windows")

    # Pack the most utilized transfer channels first. Reserve issue only
    # after all continuous services have established their start windows.
    def priority(k):
        last = (k == "发射") != (policy == "issue_first")
        return last, -sum(lanes[k].values()), k

    for name in sorted(lanes, key=priority):
        lane = lanes[name]
        orders = []
        # Reverse all previously reserved lanes as well as the DAG.
        # In y[i]=limit[i]-start[i], the earliest reverse solution
        # gives the latest legal start of each remaining service.
        rev = earliest(
            limits,
            [(v, u, lag + limits[u] - limits[v], d) for u, v, lag, d in edges],
            period,
        )
        if rev is None:
            return dict(status="unresolved", stage="reverse_windows")
        windows = {i: (starts[i], limits[i] - rev[i]) for i in lane}
        # Non-preemptive least-laxity and earliest deadline dispatch.
        for idle in (False, True):
            ready = set(lane)
            order = []
            tick = 0
            while ready:
                tick = max(tick, min(starts[i] for i in ready))
                candidates = [i for i in ready if starts[i] <= tick + EPS]
                j = min(
                    candidates, key=lambda i: (windows[i][1] + lane[i], starts[i], i)
                )
                if idle:
                    ahead = [
                        i
                        for i in ready
                        if starts[i] < tick + lane[j] and windows[i][1] < tick + lane[j]
                    ]
                    if ahead:
                        j = min(ahead, key=lambda i: (windows[i][1], starts[i], i))
                order.append(j)
                ready.remove(j)
                tick = max(tick, starts[j]) + lane[j]
            orders.append(order)
        if name == "发射":
            orders.append(
                sorted(lane, key=lambda i: (starts[i], i not in math, windows[i][1], i))
            )
        for weight in (0, 1, 0.25, 0.5, 0.75):

            def rank(i):
                a, b = windows[i]
                return weight * a + (1 - weight) * b, a, i

            seq = sorted(lane, key=rank)
            if seq not in orders:
                orders.append(seq)
        if policy == "latest_start":
            # A latest start is not a completion deadline. Different service
            # lengths can reverse the two priorities on any shared channel.
            preferred = sorted(lane, key=lambda i: (windows[i][1], starts[i], i))
            orders = [preferred] + [o for o in orders if o != preferred]
        for order in orders:
            trial = serial(order, lane)
            if ordered and name not in FIXED:
                # Sensitivity only. Forbid a later request overtaking any
                # earlier request on the same modeled channel.
                trial.extend(
                    (owner[x], owner[y], 0, 0) for x, y in zip(order, order[1:])
                )
            solved = earliest(limits, edges + trial, period)
            if solved is not None:
                starts = solved
                edges.extend(trial)
                break
        else:
            return dict(status="unresolved", stage=name)
    services = [
        {k: starts[ref.get((i, k), i)] for k, v in x.costs.items() if v}
        for i, x in enumerate(group)
    ]
    result = dict(
        status="constructed",
        period=period,
        keys=[list(x.key) for x in group],
        starts=starts[: len(group)],
        services=services,
    )
    verify(group, unit, period, result, ordered=ordered)
    return result


CONTROL_POLICY = "blocking-barriers-and-explicit-waits-v1"


def reserve_controls(group, unit, slots):
    """Stress assumption: all modeled waits issue, and barriers gate issue.

    The first math consumer can start at t=0. A wait on its prior-period
    producer is therefore charged against the preceding period. Translate
    its own key AND its inputs; consumers keep their absolute references.
    """
    from dataclasses import replace

    first = next((x for x in group if x.op in MATH), None)
    predecessors = defaultdict(list)
    for u, v, _, distance in graph(group, unit):
        predecessors[v].append(distance)

    def shift(key):
        tag, q, sub = key
        return tag, q + unit, sub

    result = []
    for i, x in enumerate(group):
        if x.op == "barrier":
            x = replace(x, costs={**x.costs, "发射": max(slots, x.span)})
        elif x.op in ("wait_lds", "wait_vmem"):
            x = replace(x, costs={"发射": slots}, span=slots, ready=slots)
            if (
                first
                and x.key in first.after
                and predecessors[i]
                and min(predecessors[i]) >= 1
            ):
                x = replace(
                    x,
                    key=shift(x.key),
                    after={shift(k): release for k, release in x.after.items()},
                )
        result.append(x)
    return result


def replay(ir, problem, hw, period, evidence, *, conservative=False):
    ctx = OperationContext(
        ir, problem, dict(hw, war_release="full_group") if conservative else hw
    )
    group = nodes(ir["phases"]["coreloop"], ctx)
    unit = ir["tiles_per_round"]
    if "control_policy" in evidence:
        if not conservative or evidence["control_policy"] != CONTROL_POLICY:
            raise ValueError("unknown control service assumptions")
        group = reserve_controls(group, unit, ctx.slots)
    if "panel_policy" in evidence:
        from .panel_calendar import expand

        group = expand(ir, group, ctx.slots, evidence["panel_policy"])
        if group is None:
            raise ValueError("invalid panel service decomposition")
    verify(group, unit, period, evidence, ordered=conservative)


def panel_retry(ir, group, period, slots, ordered):
    """A service-only caller needs just the first available witness."""
    return next(panel_options(ir, group, period, slots, ordered))


def panel_options(ir, group, period, slots, ordered):
    """Continue past a service success when its counter waits cannot be realized."""
    from .panel_calendar import expand, POLICIES

    unit = ir["tiles_per_round"]
    initial = construct(group, unit, period, ordered=ordered)
    found = initial["status"] == "constructed"
    if found:
        yield initial, group
    elif initial.get("stage") == "math_order":
        yield initial, group
        return
    seen = set()
    for policy in POLICIES:
        divided = expand(ir, group, slots, policy)
        if divided is None:
            continue
        # The ordered identifiers uniquely determine all equal group sizes
        # for this fixed IR, even if two policies share a decomposition.
        signature = tuple(x.key for x in divided)
        if signature in seen:
            continue
        seen.add(signature)
        proof = construct(divided, unit, period, ordered=ordered)
        if proof["status"] == "constructed":
            found = True
            yield dict(proof, panel_policy=policy), divided
    if not found:
        yield initial, group


def schedule(ir, problem, hw, period, *, conservative=False, perturb=True):
    if conservative:
        hw = dict(hw, war_release="full_group")
    ctx = OperationContext(ir, problem, hw)
    group = nodes(ir["phases"]["coreloop"], ctx)
    from .model import repeated

    batch = ir["tiles_per_round"]
    if conservative:
        timed = reserve_controls(group, batch, ctx.slots)
        result, timed = panel_retry(ir, timed, period, ctx.slots, True)
        from .service_windows import demand, sensitivity

        windows = demand(timed, batch, period)
        if windows:
            result["demand_windows"] = windows
        if result["status"] == "constructed":
            if any(job["fraction"] > 1 + EPS for job in (windows or {}).values()):
                raise ValueError("service witness violates a necessary window")
            if perturb:
                result["sensitivity"] = sensitivity(
                    timed, batch, period, result, ctx.slots
                )
        return dict(result, control_policy=CONTROL_POLICY)
    if batch > 1 and repeated(group, batch):
        step = period / batch
        base = group[: len(group) // batch]
        one = construct(base, 1, step, ordered=conservative)
        if one["status"] == "constructed":
            lookup = {x.key: i for i, x in enumerate(base)}
            times = []
            services = []
            for j, x in enumerate(group):
                shift = j // len(base)
                tag, q, s = x.key
                i = lookup[tag, q - shift, s]
                times.append(one["starts"][i] + shift * step)
                services.append(
                    {k: v + shift * step for k, v in one["services"][i].items()}
                )
            result = dict(
                status="constructed",
                period=period,
                keys=[list(x.key) for x in group],
                starts=times,
                services=services,
            )
            verify(group, batch, period, result, ordered=conservative)
            return result
    return panel_retry(ir, group, period, ctx.slots, False)[0]
