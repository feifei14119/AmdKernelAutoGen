"""Necessary per-channel demand intervals at a fixed computation order."""

from collections import defaultdict
from math import fsum

from .service_schedule import EPS, FIXED, MATH, earliest, graph, serial


def tightest(jobs, period):
    """Each periodic job is (earliest, deadline, service, key).

    Inspect intervals of at most one period. Removing a period from a
    longer interval loses at most one job from each periodic family.
    The full-period average accounts for that term.
    """
    total = fsum(work for _, _, work, _ in jobs)
    best = dict(fraction=total / period, start=None, span=period, work=total)
    # For fixed start the ratio only increases at a deadline. For fixed
    # end the interval can be shortened to the first contained release.
    for start in sorted({at for at, _, _, _ in jobs}):
        due = []
        for at, end, amount, key in jobs:
            if at < start:
                end += period
            if end <= start + period:
                due.append((end, amount, key))
        work = 0.0
        for j, (end, amount, _) in enumerate(sorted(due)):
            work += amount
            span = end - start
            if span <= 0:
                raise ValueError("nonpositive demand interval")
            if work / span > best["fraction"] + EPS:
                selected = j + 1
                best = dict(fraction=work / span, start=start, span=span, work=work)
    if best["start"] is not None:
        start = best["start"]
        best["jobs"] = [
            list(key)
            for end, _, key in sorted(
                (deadline + (period if at < start else 0), amount, key)
                for at, deadline, amount, key in jobs
            )[:selected]
        ]
    return best


def demand(group, unit, period):
    """Grant the largest dependency windows, with no channel reservations."""
    deps = list(graph(group, unit))
    limits = [period - x.span for x in group]
    math = [i for i, x in enumerate(group) if x.op in MATH]
    edges = deps + serial(math, {i: group[i].span for i in math})
    starts = earliest(limits, edges, period)
    if starts is None:
        return None
    rev = earliest(
        limits,
        [(v, u, lag + limits[u] - limits[v], d) for u, v, lag, d in edges],
        period,
    )
    if rev is None:
        return None
    latest = [a - b for a, b in zip(limits, rev)]
    deadlines = defaultdict(list)
    for u, v, _, d in deps:
        deadlines[u].append(latest[v] + d * period)
    channels = defaultdict(list)
    for i, x in enumerate(group):
        for name, cost in x.costs.items():
            if cost and name not in FIXED:
                due = min(deadlines[i], default=float("inf"))
                channels[name].append((starts[i], due, cost, x.key))
    return {name: tightest(jobs, period) for name, jobs in channels.items()}


def sensitivity(group, unit, period, plan, slots):
    """Local timing margins and separate one-issue-quantum stress cases."""
    from dataclasses import replace
    from .service_schedule import construct

    starts = plan["starts"]
    arcs = list(graph(group, unit))
    report = {}
    for kind in (
        "ds_read",
        "ds_write",
        "global_load",
        "barrier",
        "wait_lds",
        "wait_vmem",
    ):
        affected = [i for i, x in enumerate(group) if x.op == kind]
        if not affected:
            continue
        margins = [
            (starts[v] + d * period - starts[u] - lag, u, v)
            for u, v, lag, d in arcs
            if group[u].op == kind
        ]
        entry = report[kind] = {}
        if margins:
            margin, u, v = min(margins)
            entry.update(
                min_edge_slack=max(0.0, margin),
                edge=[list(group[u].key), list(group[v].key)],
            )
        # Service demand and readiness are separate assumptions. Perturb
        # one dimension at a time, keeping the original target period.
        trial = group.copy()
        for i in affected:
            x = group[i]
            if kind == "barrier" or kind.startswith("wait_"):
                trial[i] = replace(
                    x,
                    span=x.span + slots,
                    ready=x.ready + slots,
                    costs={k: v + slots for k, v in x.costs.items()},
                )
            else:
                trial[i] = replace(x, ready=x.ready + slots)
        probe = construct(trial, unit, period, ordered=True)
        entry["extra_quantum"] = probe.get("stage", probe["status"])
        if kind in ("ds_read", "ds_write"):
            for i in affected:
                x = group[i]
                costs = {
                    k: (v + slots if k not in FIXED else v) for k, v in x.costs.items()
                }
                trial[i] = replace(x, costs=costs, ready=max(x.ready, *costs.values()))
            probe = construct(trial, unit, period, ordered=True)
            entry["extra_service_quantum"] = probe.get("stage", probe["status"])
    return dict(quantum=slots, operations=report)
