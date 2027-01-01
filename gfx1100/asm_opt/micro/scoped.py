"""Operator-independent candidate generation and refinement for scoped ISA."""

from itertools import groupby, chain, islice
from math import prod
from gpu_sim.isa import decode
from ..core import digest
from ..isa import resource
from ..reorder import edit
from .domain import Domain
from .streams import independent
from .explore import explore, refine
from .neighborhood import Limits
from .tiered import compile_paths, score
from .hoist import neighbors
from .sync import proposals as crossings


def structural(p, graph, allowed, scopes, width):
    """Midpoint interleave for each pair of adjacent resource runs, no fixed chunk sizes."""
    buckets = {}
    for scope in scopes:
        runs = [
            (k, list(g))
            for k, g in groupby(scope, lambda i: resource(p.code[i]) if i in allowed else None)
        ]
        for (a, x), (b, y) in zip(runs, runs[1:]):
            if not a or not b or len(x) < 2:
                continue
            w = x + y
            if any(i in graph["blocks"] for i in w[1:]):
                continue
            cut = len(x) // 2
            if p.code[x[0]].memory and p.code[y[0]].memory and not all(
                independent(p.code[i], p.code[y[0]]) for i in x[cut:]
            ):
                continue
            order = x[:cut] + y[:1] + x[cut:] + y[1:]
            key = (a, b, len(x), len(y))
            buckets.setdefault(key, []).append(dict(op="schedule_region", region=w, order=order))
    for key, acts in buckets.items():
        yield "interleave_" + "_".join(key[:2]), acts
    yield from crossings(p, graph, scopes, allowed, width)


def unscored(p, graph, allowed, scopes, limits, groups=(), wait_level=1):
    """Same proof domain without a timing profile. No timing-based ranking."""
    limits = limits or Limits.preset("standard")
    domain = Domain(
        p,
        graph,
        allowed,
        scopes,
        groups,
        wait_level=wait_level,
        free_reads=limits.free_reads,
        free_matrix=limits.free_matrix,
    )
    controls = (
        structural(p, graph, allowed, scopes, limits.width) if limits.structural_hints else ()
    )
    pairs = domain.inversions(strict=limits.relaxation != "free")
    seen = set()
    for family, actions in islice(chain(controls, pairs), limits.fast):
        order, _ = edit(len(p.code), actions, "L2", [])
        key = digest(order)
        if key not in seen and domain.accepts(order, limits.relaxation == "strict"):
            seen.add(key)
            yield family, actions


def focus(f, graph, scopes, allowed, loops, model, pool, stats, limit, domain=None, strict=False):
    """Keep the original leader for independent comparison with its local sweep."""
    anchor = next(
        (x["id"] for x in stats["refinement"].get("leaders", []) if x["id"] != pool[0]["id"]),
        None,
    )
    if anchor is None:
        return pool[:1]
    leader = next(r for r in pool if r["id"] == anchor)
    paths = compile_paths(f, loops, model)
    rows = [pool[0], leader]
    seen = {x["id"] for x in rows}
    for family, actions in neighbors(f, graph, scopes, allowed, leader["actions"]):
        if len(rows) >= limit:
            break
        order, _ = edit(len(f.code), actions, "L2", [])
        key = digest(order)
        if key in seen or domain is not None and not domain.accepts(order, strict):
            continue
        seen.add(key)
        steady, ok = score(paths, order, True)
        rows.append(
            dict(
                id=key,
                family=family,
                actions=actions,
                fast=score(paths, order, False)[0],
                steady=steady,
                converged=ok,
            )
        )
    stats["sweep_anchor"] = leader["id"]
    return rows


def shortlist(
    p, graph, allowed, seed, model, scopes, loops, limits, evaluate, *, groups=(), wait_level=1
):
    limits = limits or Limits.preset("standard")
    domain = Domain(
        p,
        graph,
        allowed,
        scopes,
        groups,
        wait_level=wait_level,
        free_reads=limits.free_reads,
        free_matrix=limits.free_matrix,
    )
    # A small product that fits *all* tiers needs neither sampling nor
    # structural compression. Keep ties and verify every distinct permutation.
    strict = limits.relaxation == "strict"
    counts = [r["strict" if strict else "hard"] for r in domain.stats]
    cap = min(limits.steady, limits.detail)
    if (
        not limits.cpu_seconds
        and cap
        and sum(r["size"] for r in domain.stats) < 400
        and all(c["exact"] for c in counts)
        and prod(c["value"] for c in counts) <= cap
    ):
        exact = domain.enumerate(cap, strict=strict)
        orders = exact.pop("orders")
        paths = compile_paths(p, loops, model)
        rows = []
        for order in orders:
            actions = [
                dict(op="schedule_region", region=ids, order=[order[i] for i in ids])
                for ids, *_ in domain.regions
                if any(i != order[i] for i in ids)
            ]
            steady, ok = score(paths, order, True)
            rows.append(
                dict(
                    id=digest(list(order)),
                    family="dag_exact" if actions else "parent",
                    actions=actions,
                    fast=score(paths, order, False)[0],
                    steady=steady,
                    converged=ok,
                )
            )
        rows, summary = refine(rows, evaluate, len(rows))
        return rows, dict(
            fast=len(rows),
            steady=len(rows),
            structures=len(rows),
            constraints=domain.stats,
            relaxation=limits.relaxation,
            exact=exact,
            structural_hints=False,
            targeted=[],
            stop="enumerated",
            refinement=summary,
            families=dict(parent=1, dag_exact=len(rows) - 1),
            windows=[],
        )

    pool, stats = explore(
        p,
        graph,
        allowed,
        loops,
        model,
        seed,
        limits,
        structural(p, graph, allowed, scopes, limits.width) if limits.structural_hints else (),
        domain=domain,
    )
    # Diversify by actual resource runs. Never use an operator tag, register or cut number.
    first = {}
    for r in pool:
        first.setdefault(r["family"], r)

    def service(row):
        return model.compile(decode(p.code[row["actions"][0]["order"][0]].text)).service

    # Cover distinct resource pairs before deeper cuts in the same run.
    buckets = {}
    for r in first.values():
        if r["family"].startswith("dag_pair_"):
            key = r["family"].rsplit("_", 1)[0]
            buckets.setdefault(key, []).append(r)
    pairs = []
    for bucket in buckets.values():
        bucket.sort(key=lambda r: int(r["family"].rsplit("_", 1)[1]))
        pairs.extend(enumerate(bucket))
    pairs.sort(key=lambda pair: (pair[0], -service(pair[1])))
    rows = (
        [pool[0]]
        + [r for _, r in pairs]
        + [
            r
            for r in first.values()
            if r is not pool[0] and not r["family"].startswith("dag_pair_")
        ]
        + [r for r in pool if r is not first[r["family"]]]
    )
    # Spend the last quarter of the detailed budget on nearby DAG reversals.
    # The fast model can miss a narrow optimum even when it finds the right run.
    budget = 0 if limits.cpu_seconds else min(len(rows), limits.detail)
    initial = budget - budget // 4
    cache = {}

    def cached(row):
        key = row["id"]
        if key not in cache:
            try:
                cache[key] = evaluate(row)
            except ValueError as err:
                cache[key] = err
        if isinstance(cache[key], ValueError):
            raise cache[key]
        return cache[key]

    if initial < budget:
        _, first_pass = refine(rows, cached, initial)
        leader = next((x for x in first_pass["leaders"] if x["id"] != pool[0]["id"]), None)
        if leader:
            best = next(r for r in rows if r["id"] == leader["id"])
            if best["family"].startswith("dag_pair_"):
                anchor = best["actions"][0]

                def distance(item):
                    _, actions = item
                    a = actions[0]
                    return abs(a["region"][0] - anchor["region"][0]) + abs(
                        a["region"][-1] - anchor["region"][-1]
                    )

                near = sorted(
                    (
                        item
                        for item in domain.inversions(strict=limits.relaxation != "free")
                        if item[0] == best["family"]
                    ),
                    key=distance,
                )
                by_id = {r["id"]: r for r in rows}
                additions = {}
                paths = compile_paths(p, loops, model)
                for family, actions in near:
                    if len(additions) >= budget - initial:
                        break
                    order, _ = edit(len(p.code), actions, "L2", [])
                    key = digest(order)
                    if key in cache or key in additions:
                        continue
                    if key in by_id:
                        additions[key] = by_id[key]
                    else:
                        steady, ok = score(paths, order, True)
                        additions[key] = dict(
                            id=key,
                            family=family,
                            actions=actions,
                            fast=score(paths, order, False)[0],
                            steady=steady,
                            converged=ok,
                        )
                stats["local_detail"] = len(additions)
                stats["local_extra_scores"] = len(additions.keys() - by_id.keys())
                rows = (
                    rows[:initial]
                    + list(additions.values())
                    + [r for r in rows[initial:] if r["id"] not in additions]
                )
    rows, stats["refinement"] = refine(rows, cached, budget)
    if limits.polish:
        group = focus(
            p,
            graph,
            scopes,
            allowed,
            loops,
            model,
            rows,
            stats,
            limits.polish + 2,
            domain,
            limits.relaxation == "strict",
        )
        extra = group[2:]
        if extra:
            scores = {}

            def score_local(row):
                value, ok = evaluate(row)
                if ok:
                    scores[row["id"]] = value
                return value, ok

            _, stats["polish"] = refine(group, score_local, len(group))
            head = sorted(
                [r for r in group if r["id"] in scores], key=lambda r: (scores[r["id"]], r["id"])
            )
            old = {r["id"] for r in rows}
            rows = (
                head
                + [r for r in rows if r["id"] not in scores]
                + [r for r in extra if r["id"] not in old and r["id"] not in scores]
            )

    reserved = [pool[0]]
    for prefix in ("interleave_", "cross_"):
        choices = [r for r in first.values() if r["family"].startswith(prefix)]
        if choices:

            def priority(row):
                # Cover a high-service packet even in a tiny control budget.
                service = max(
                    model.compile(decode(p.code[j].text)).service
                    for action in row["actions"]
                    for j in action["region"]
                )
                return -service, row["steady"], row["id"]

            reserved.append(min(choices, key=priority))
    chosen = {x["id"] for x in reserved}
    return reserved + [r for r in rows if r["id"] not in chosen], stats
