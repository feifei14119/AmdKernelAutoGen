"""Resource bounds and sustained pure-wave projections, no ATT conversion."""

from collections import Counter
from graphlib import TopologicalSorter
from math import ceil, isfinite

from .profile import check


def dag(nodes, capacities=None, recurrences=None):
    capacities = capacities or {}
    graph = {r["id"]: r for r in nodes}
    check(nodes and len(graph) == len(nodes), "empty or duplicate operation")
    edges = {k: n.get("after", []) for k, n in graph.items()}
    check(all(set(v) <= graph.keys() for v in edges.values()), "missing producer")
    totals = Counter()
    timeline = {}
    paths = {}
    for k in TopologicalSorter(edges).static_order():
        n = graph[k]
        parent = max(edges[k], key=lambda x: timeline[x]["end"], default=None)
        start = timeline[parent]["end"] if parent is not None else 0
        work = n.get("work", {})
        times = []
        for res, amount in work.items():
            cap = capacities.get(res, 1)
            check(isfinite(cap) and cap > 0 and isfinite(amount) and amount >= 0, "bad resource")
            times.append(amount / cap)
            totals[res] += amount / cap
        duration = n.get("cycles", max(times, default=0))
        check(
            isfinite(duration) and duration >= max(times, default=0), "duration below resource work"
        )
        timeline[k] = dict(start=start, end=start + duration)
        paths[k] = (paths[parent] if parent is not None else []) + [k]
    key = max(graph, key=lambda x: timeline[x]["end"])
    critical = timeline[key]["end"]
    recurrence = 0
    if recurrences:
        # At interval T, each constraint is start[v] >= start[u] + duration[u] - distance*T.
        links = [(u, v, 0) for v, parents in edges.items() for u in parents]
        for r in recurrences:
            u, v, d = r["from"], r["to"], r["distance"]
            check(u in graph and v in graph and type(d) is int and d > 0, "invalid recurrence")
            links.append((u, v, d))
        duration = {k: t["end"] - t["start"] for k, t in timeline.items()}
        lo, hi = 0, sum(duration.values())
        for _ in range(60):
            interval = (lo + hi) / 2
            starts = dict.fromkeys(graph, 0)
            for _ in graph:
                changed = False
                for u, v, d in links:
                    t = starts[u] + duration[u] - d * interval
                    if t > starts[v]:
                        starts[v] = t
                        changed = True
                if not changed:
                    break
            if changed:
                lo = interval
            else:
                hi = interval
        recurrence = lo
    return dict(
        recurrence_cycles=recurrence,
        steady_interval_bound=max(recurrence, max(totals.values(), default=0)),
        unit="sclk",
        critical_path=paths[key],
        path_cycles=critical,
        resource_cycles=dict(totals),
        lower_bound=max(critical, max(totals.values(), default=0)),
        optimistic_schedule=timeline,
    )


def bank_factor(p, addresses, width, write=False):
    check(
        width in (4, 8, 12, 16)
        and len(addresses) == p["wave"]
        and all(
            type(x) is int and x >= 0 and x % 4 == 0 and x + width <= p["lds_per_block"]
            for x in addresses
        ),
        "invalid LDS lane map",
    )
    words = [(addr + i) // p["bank_bytes"] for addr in addresses for i in range(0, width, 4)]
    if not write:
        words = set(words)
    banks = Counter(v % p["lds_banks"] for v in words)
    baseline = 4 if width == 12 else width // 4
    return max(1, max(banks.values()) / baseline)


def pure(p, op, waves, addresses=None):
    check(type(waves) is int and 1 <= waves <= 32, "invalid wave count")
    slots = ceil(waves / p["simds_per_wgp"])
    if op in p["matrix"]:
        return p["matrix"][op] * slots + (
            p["slot_increment"] if slots > 1 and op.endswith("f16") else 0
        )
    if op in p["lds_service"]:
        per_wave, shared = p["lds_service"][op]
        width = int(op.removeprefix("read").removeprefix("write"))
        factor = (
            bank_factor(p, addresses, width, op.startswith("write")) if addresses is not None else 1
        )
        full, rem = divmod(waves, p["simds_per_wgp"])
        if rem == 2:
            return (full * 4 * shared + p["pair_service"][op]) * factor
        return max(per_wave * slots, shared * waves) * factor
    raise ValueError("unmeasured service: " + op)


def select_experiment(hypotheses, experiments):
    """Prioritize maximal disagreement between distinct predictive hypotheses."""
    from statistics import pvariance

    check(len(hypotheses) > 1 and experiments, "need hypotheses and experiments")
    choices = []
    for x in experiments:
        estimates = {name: fn(x) for name, fn in hypotheses.items()}
        choices.append(dict(input=x, estimates=estimates, variance=pvariance(estimates.values())))
    return max(choices, key=lambda x: x["variance"])


def predict(ops, waves, profile):
    """Estimate cycles of one wave's DAG replicated over a workgroup.

    Edges express required completion, including explicit drains. Independent
    requests may overlap. An empirical envelope is never a proof of dominance.
    """
    from .stream_bounds import schedule
    return schedule(ops, waves, profile)
