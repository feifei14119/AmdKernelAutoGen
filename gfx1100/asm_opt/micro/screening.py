"""Schedule admission for measurement, never a substitute for semantic proofs."""
from math import isfinite


def issue_gate(pool, history, margin):
    # Only confirmed incumbent advances from the same space, never simulator
    # service estimates or an unconfirmed minimum from the screening pass.
    incumbent = next((r["cycles"] for r in reversed(history)
                      if r.get("advance") and r.get("confirmed")), None)
    if not incumbent or not isfinite(incumbent) or incumbent <= 0:
        return pool, dict(limit=None, excluded=[])
    limit = incumbent * (1 + margin)
    kept, excluded = [], []
    for row in pool:
        floor = row["model_assessment"].get("issue_floor", 0)
        if floor > limit:
            excluded.append([row["id"], floor])
        else:
            kept.append(row)
    return kept, dict(limit=limit, excluded=excluded)


def trusted(row):
    info = row.get("model_assessment", {})
    value = row.get("prediction")
    return bool(value and isfinite(value) and value > 0 and info.get("converged")
                and info.get("advisory_rank") and not info.get("unknown")
                and info.get("coverage") in ("heuristic", "complete"))


def profile(row):
    info = row["model_assessment"]
    return (info["model"], *info.get("bottleneck", ()))


def calibration(history, policy):
    """Widen bands by within-resource residual spread, never fit IDs or scores."""
    from collections import defaultdict
    from statistics import median
    errors = defaultdict(list)
    missed = set()
    best = {}
    for r in history:
        if r.get("cycles", 0) > 0:
            best[r["round"]] = min(best.get(r["round"], float("inf")), r["cycles"])
    for r in history:
        if not trusted(r) or not 0 < r.get("cycles", 0) < float("inf"):
            continue
        key = profile(r)
        errors[key].append(r["cycles"] / r["prediction"])
        if r.get("origin") == "sim_audit" and r["cycles"] <= best[r["round"]] * (1 + policy["margin"]):
            missed.add(key)
    result = {}
    for key, values in errors.items():
        center = median(values)
        spread = sorted(max(v / center, center / v) for v in values)
        # High residuals on either side widen the exclusion threshold.
        factor = spread[int(.9 * (len(values) - 1))] if len(values) >= policy["minimum"] else 1.
        result[key] = dict(samples=len(values), median=center, factor=factor,
                           suspend=key in missed)
    return result


def screen(pool, history, n, seed, policy, *, proxy=False):
    """Return normal proposals, independently sampled audits and a decision log."""
    from random import Random
    from math import ceil
    rng = Random(seed)
    pool, hard = issue_gate(pool, history, policy["margin"])
    fit = calibration(history, policy)
    report = dict(issue=hard, calibration=[dict(group=list(k), **v) for k, v in sorted(fit.items())],
                  bands=[0] * 5, unknown=0, excluded=[], audits=[], deferred=[])
    best = min((r["prediction"] for r in pool if trusted(r)), default=None)
    report["best"] = best
    normal, slow = [], []
    lanes = [[], []]
    for r in pool:
        if proxy or not trusted(r):
            normal.append(r)
            report["unknown"] += 1
            continue
        info = fit.get(profile(r), {})
        ratio = r["prediction"] / best
        band = sum(ratio > b * info.get("factor", 1.) for b in policy["bands"])
        report["bands"][band] += 1
        if info.get("suspend") or band < 2:
            normal.append(r)
        elif band == 4:
            slow.append(r)
        else:
            lanes[band - 2].append(r)
    # Do not spend the last measurement slot on an audit alone.
    count = min(len(slow), max(0, n - 1), ceil(n * policy["audit"]))
    audits = rng.sample(slow, count)
    ids = {r["id"] for r in audits}
    report["audits"] = sorted(ids)
    report["excluded"] = [r["id"] for r in slow if r["id"] not in ids]
    for lane, share in zip(lanes, policy["shares"]):
        rng.shuffle(lane)
        limit = max(ceil(n * share), n - len(normal) - count)
        normal.extend(lane[:limit])
        report["deferred"].extend(r["id"] for r in lane[limit:])
    return normal, audits, report


def review(rounds):
    """Reconcile sampling with actual measurements, including proof/CO losses."""
    from collections import Counter
    from ..core import require
    totals = Counter()
    for rec in rounds:
        stats = rec["stats"]
        log = stats.get("screening")
        if not log:
            continue
        hard = {k for k, _ in log["issue"]["excluded"]}
        excluded, deferred, audits = map(lambda k: set(log[k]), ("excluded", "deferred", "audits"))
        blocked = hard | excluded | deferred
        measured = {r["id"] for r in rec["rows"]}
        require(not blocked & (audits | measured), "screened proposal leaked")
        actual = {r["id"] for r in rec["rows"] if r["origin"] == "sim_audit"}
        require(actual == audits & measured, "audit sample drift")
        totals.update(rounds=1, pool=stats["pool"], issue=len(hard), excluded=len(excluded),
                      deferred=len(deferred), sampled=len(audits), audited=len(actual),
                      unknown=log["unknown"], cpu_walk=stats.get("cpu_walk", 0),
                      measured=len(measured))
    return dict(totals)
