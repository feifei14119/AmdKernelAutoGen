"""Offline one-at-a-time tests on a fixed candidate set. Never mutate the plan."""

from math import isclose

from gemm_model import evaluate_pipeline
from scheduler.search import unpack

from requirements.audit import get


def replace_value(hw, path, value):
    key, sep, rest = path.partition(".")
    return {**hw, key: replace_value(hw[key], rest, value) if sep else value}


def leaders(scores):
    best = max(scores.values())
    return sorted(k for k, v in scores.items() if isclose(v, best, rel_tol=1e-10))


def ranks(scores):
    order = sorted(scores, key=scores.get, reverse=True)
    rank = 1
    for i, k in enumerate(order, 1):
        if not isclose(scores[k], scores[order[rank - 1]], rel_tol=1e-10):
            rank = i
        yield k, rank


def compare(base, experiments):
    top = leaders(base)
    nominal = dict(ranks(base))
    rows = []
    for name, scores in experiments.items():
        best = leaders(scores)
        rows.append(
            dict(
                case=name,
                leaders=best,
                best_Tops=max(scores.values()),
                changed=best != top,
                rank_changes={
                    cid: [nominal[cid], rank] for cid, rank in ranks(scores) if rank != nominal[cid]
                },
                disjoint=set(best).isdisjoint(top),
                max_rate_delta=max(abs(scores[k] / v - 1) for k, v in base.items()),
            )
        )
    return dict(
        nominal_leaders=top,
        nominal_best_Tops=max(base.values()),
        cases=rows,
        selection_sensitive=any(x["changed"] for x in rows),
    )


def stress(hw, path, affected, base, irs, objective):
    value = get(hw, path)

    def score(cid, x):
        if cid not in affected:
            return base[cid]
        model = evaluate_pipeline(irs[cid], replace_value(hw, path, x))
        return model["coreloop"]["rate_Tops"] if objective == "steady" else model["model_Tops"]

    tests = {factor: {k: score(k, value * factor) for k in base} for factor in (0.9, 1.1)}
    result = compare(base, tests)
    result.update(field=path, basis="assumed_multiplier", value=value)
    # Bracket one pairwise crossover. Other candidates may dominate inside this interval.
    for factor, scores in tests.items():
        a, b = leaders(base)[0], leaders(scores)[0]
        if base[a] > base[b] and scores[a] < scores[b]:
            lo, hi = value, value * factor
            for _ in range(12):
                mid = (lo + hi) / 2
                if score(a, mid) >= score(b, mid):
                    lo = mid
                else:
                    hi = mid
            result["pair_crossing"] = dict(candidates=[a, b], interval=sorted([lo, hi]))
            break
    return result


def assess(scope, plan, index, frozen):
    hw = plan["profile"]
    base, irs = {}, {}
    if index:
        for r in index:
            cid = r["id"]
            base[cid] = r["rates"]["nominal"]
            ir = dict(
                problem=r["problem"],
                waves_per_tg=r["waves"],
                staged=r["structure"]["staged"],
                fragment_depths=r["structure"].get("fragment_depths"),
                lds_layout="xor16" if r["structure"]["staged"] else "none",
            )
            scope.bind(cid, ir)
    stats = dict(
        scope="all_scored",
        count=len(base),
        objective=plan["objective"],
        tests={},
    )
    if index:
        stats["scenarios"] = compare(
            base, {name: {r["id"]: r["rates"][name] for r in index} for name in scope.query["scenarios"]}
        )
    by_id = {g["id"]: g["candidates"] for g in scope.groups.values()}
    by_field = {}
    for req in scope.requests.values():
        if req["alternative"]:
            path = req["alternative"]["field"]
            by_field.setdefault(path, set()).update(cid for g in req["groups"] for cid in by_id[g])
    if index:
        affected = set().union(*by_field.values())
        for r in index:
            if r["id"] in affected:
                irs[r["id"]] = unpack(frozen[r["id"]], r)["frozen_ir"]
    for path, ids in by_field.items():
        if ids:
            result = stress(hw, path, ids, base, irs, plan["objective"])
            result["affected"] = sorted(ids)
            stats["tests"][path] = result
            for req in scope.requests.values():
                if (
                    req["alternative"]
                    and req["alternative"]["field"] == path
                    and any(by_id[g] for g in req["groups"])
                ):
                    req["sensitivity"] = path
                    if result["selection_sensitive"]:
                        req.update(priority="P1", impact="替代值扰动改变第一名集合")
    return stats
