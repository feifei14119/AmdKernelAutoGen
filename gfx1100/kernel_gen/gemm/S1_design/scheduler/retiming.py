"""Preserve the cyclic order on each resource and re-solve only start times."""

from collections import defaultdict
from .service_schedule import MATH, MARKERS, FIXED, earliest, graph, serial, verify


def lane_order(schedule):
    order = defaultdict(list)
    for i, work in enumerate(schedule["services"]):
        for name, t in work.items():
            order[name].append((t, i))
    return {name: [i for _, i in sorted(lane)] for name, lane in order.items()}


def retime(group, unit, plan, *, cadence=False):
    """Solve the original channel orders together, including wrap edges."""
    period = plan["period"]
    limits = [period - x.span for x in group]
    edges = list(graph(group, unit))
    jobs = {}
    for name, order in lane_order(plan).items():
        duration = {}
        for i in order:
            x = group[i]
            j = i
            if name not in FIXED:
                j = len(limits)
                limits.append(float("inf"))
                edges.append((i, j, x.request_delay, 0))
            jobs[i, name] = j
            duration[j] = x.costs[name]
            if cadence and name == "发射" and x.op in MATH:
                duration[j] /= x.count
        edges.extend(serial(list(duration), duration))
    for u, v, _, d in graph(group, unit):
        if group[v].op not in MARKERS:
            for name, cost in group[u].costs.items():
                if name not in FIXED and cost:
                    edges.append((jobs[u, name], v, cost, d))
    starts = earliest(limits, edges, period)
    if cadence:
        from .cadence import conflicts

        blocked = set()
        while starts is not None:
            added = set(conflicts(group, starts))
            if not added:
                break
            if added & blocked:
                return dict(status="unresolved", stage="cadence")
            blocked.update(added)
            edges.extend(sorted(added))
            starts = earliest(limits, edges, period)
    if starts is None:
        return dict(status="unresolved", stage="fixed_order")
    result = dict(
        status="constructed",
        period=period,
        starts=starts[: len(group)],
        keys=[list(x.key) for x in group],
        services=[
            {name: starts[jobs[i, name]] for name in work}
            for i, work in enumerate(plan["services"])
        ],
    )
    verify(group, unit, period, result, ordered=True, spaced_math=cadence)
    return result
