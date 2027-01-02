"""Offline rank calibration. Run with python3 -B -m harness.dataset --home DIR."""
import argparse
from collections import defaultdict
import hashlib
from itertools import combinations
import json
import math
import re
from pathlib import Path
from statistics import mean
import time
import uuid

from . import evidence
from .adapters import probes

FEATURES = ("dependence_depth", "raw_distance", "unit_transitions", "wait_position")


def split(rows, manifest):
    groups = defaultdict(list)
    identities = {}
    for r in rows:
        if (set(r) != {"split", "family", "graph", "source", "group", "estimate", "actual",
                       "stable", "converged", "features"} or r["split"] not in {"train", "holdout"}
                or any(not isinstance(r[k], str) or not re.fullmatch("[0-9a-f]{64}", r[k])
                       for k in ("family", "group", "source", "graph"))
                or set(r["features"]) != set(FEATURES)
                or any(type(r[k]) is not bool for k in ("stable", "converged"))
                or any(type(x) not in (int, float) or not math.isfinite(x) or x <= 0
                       for x in (r["estimate"], r["actual"]))
                or any(type(x) not in (int, float) or not 0 <= x <= 1 for x in r["features"].values())):
            raise ValueError("invalid observation or unauthorized feature")
        for k in ("source", "graph", "group"):
            if not r[k] or identities.setdefault((k, r[k]), r["split"]) != r["split"]:
                raise ValueError("overlapping training and evaluation groups")
        groups[r["group"]].append(r)
    if any(len(g) < 2 or len({r["family"] for r in g}) != 1
           or len({r["source"] for r in g}) != len(g) for g in groups.values()):
        raise ValueError("mixed, duplicate or incomplete comparison panel")
    result = {}
    for part in ("train", "holdout"):
        panels = [g for g in groups.values() if g[0]["split"] == part]
        if not panels or sum(map(len, panels)) != manifest[part]:
            raise ValueError("split coverage mismatch")
        result[part] = panels
    return result


def usable(group):
    return all(r["stable"] and r["converged"] for r in group)


def significant(a, b, margin):
    return max(a, b) > min(a, b) * (1 + margin)


def pairs(groups, margin):
    """Only physical deltas and a measured residual enter training."""
    for group in groups:
        if any(r["split"] != "train" for r in group):
            raise ValueError("private or held-out labels cannot train")
        if not usable(group):
            continue
        for a,b in combinations(group, 2):
            if significant(a["actual"], b["actual"], margin):
                yield dict(x=[a["features"][k] - b["features"][k] for k in FEATURES],
                           y=math.log(a["actual"]/b["actual"]) - math.log(a["estimate"]/b["estimate"]))


def fit(examples):
    """Ridge fit to pairwise log-time errors. Unit penalty fixed before readout."""
    if not examples:
        raise ValueError("no stable significant training pairs")
    size = len(FEATURES)
    matrix = [[float(i == j) for j in range(size + 1)] for i in range(size)]
    for row in examples:
        x = row["x"]
        for i in range(size):
            for j, value in enumerate(x + [row["y"]]):
                matrix[i][j] += x[i] * value
    # Positive definite normal equations have nonzero leading pivots.
    for i in range(size):
        pivot = matrix[i][i]
        matrix[i] = [v / pivot for v in matrix[i]]
        for j in range(size):
            if i != j:
                factor = matrix[j][i]
                matrix[j] = [v - factor*w for v,w in zip(matrix[j], matrix[i])]
    return [row[-1] for row in matrix]


def score(row, weights):
    return math.log(row["estimate"]) + sum(w*row["features"][k] for w,k in zip(weights, FEATURES, strict=True))


def evaluate(groups, weights, policy):
    counts = dict(correct=0, reversed=0, measured_tie=0, predicted_tie=0, uncovered=0)
    losses, recall, retained = [], [], []
    for group in groups:
        if not usable(group):
            counts["uncovered"] += math.comb(len(group), 2)
            continue
        times = [row["actual"] for row in group]
        scores = [score(row, weights) for row in group]
        for i, j in combinations(range(len(group)), 2):
            if not significant(times[i], times[j], policy["significance"]):
                key = "measured_tie"
            elif scores[i] == scores[j]:
                key = "predicted_tie"
            else:
                key = "correct" if (times[i]-times[j])*(scores[i]-scores[j]) > 0 else "reversed"
            counts[key] += 1
        cutoff = sorted(scores)[min(policy["top_k"], len(group))-1]
        kept = [t for t,s in zip(times,scores) if s <= cutoff]
        retained.append(len(kept))
        recall.append(min(kept) == min(times))
        # Uniform choice among predicted ties avoids registration-order leakage.
        losses.append(mean(t for t,s in zip(times,scores) if s == min(scores))/min(times)-1)
    if not losses:
        raise ValueError("no usable evaluation groups")
    meaningful = counts["correct"] + counts["reversed"] + counts["predicted_tie"]
    return dict(counts=counts, groups=len(groups), covered=len(losses),
                directional_accuracy=counts["correct"]/meaningful if meaningful else None,
                top_k_recall=mean(recall), mean_retained=mean(retained),
                mean_regret=mean(losses), worst_regret=max(losses))


def _write(path, obj):
    with path.open("x") as out:
        json.dump(obj, out, sort_keys=True, allow_nan=False, indent=2)


def _point(key, report):
    return dict(id=key, utc_ns=report["utc_ns"], model=report["model_sha256"],
                mean_family_regret=mean(r["challenger"]["mean_regret"]
                                        for r in report["results"].values()))


def build(home):
    rows, meta = probes.load()
    groups = split(rows, meta["split"])
    policy = meta["policy"]
    archive = meta["archive"]
    if not re.fullmatch("[0-9a-f]{64}", archive):
        raise ValueError("invalid archive identity")
    ledger = home / "rank-research" / archive
    directory = ledger / uuid.uuid4().hex
    directory.mkdir(parents=True)
    # Freeze each challenger before consulting any held-out performance labels.
    families = sorted({g[0]["family"] for g in groups["holdout"]})
    models = {}
    for family in families:
        training = [g for g in groups["train"] if g[0]["family"] != family]
        samples = list(pairs(training, policy["significance"]))
        fold = directory / family
        fold.mkdir()
        _write(fold / "train.json", samples)
        models[family] = dict(weights=fit(samples), pairs=len(samples), training_groups=len(training),
                              data_sha256=hashlib.sha256((fold / "train.json").read_bytes()).hexdigest())
    _write(directory / "frozen.json", dict(features=FEATURES, folds=models, provenance=meta))
    # Existing published probes are regression material even on their first local readout.
    results = {}
    for family, model in models.items():
        tests = [g for g in groups["holdout"] if g[0]["family"] == family]
        results[family] = dict(baseline=evaluate(tests, [0]*len(FEATURES), policy),
                               challenger=evaluate(tests, model["weights"], policy))
    report = dict(scope="archived regression only", promoted=False, utc_ns=time.time_ns(),
                  archive=archive, model_sha256=hashlib.sha256((directory / "frozen.json").read_bytes()).hexdigest(),
                  results=results)
    _write(directory / "report.json", report)
    # Read past results only after freezing and scoring this run. Never fit to
    # prior reports. Changes across different archives are not comparable.
    with evidence._index(home) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS rank_runs (
            id TEXT PRIMARY KEY, archive TEXT NOT NULL, receipts TEXT NOT NULL)""")
        history = []
        for key, receipts in db.execute("SELECT id,receipts FROM rank_runs WHERE archive=?", (archive,)):
            if not re.fullmatch("[0-9a-f]{32}", key):
                raise ValueError("invalid ranking run")
            previous = ledger / key
            sealed = json.loads(receipts)
            files = evidence.inventory(previous)
            if files != sealed:
                changed = {k for k in files.keys() | sealed.keys() if files.get(k) != sealed.get(k)}
                if any(name.endswith("/train.json") for name in changed):
                    raise ValueError("training data changed")
                raise ValueError(f"ranking receipt changed: {sorted(changed)}")
            # Parse exactly the bytes authenticated against the private ledger.
            raw = {}
            for name in ("report.json", "frozen.json"):
                content = (previous / name).read_bytes()
                if hashlib.sha256(content).hexdigest() != sealed[name]:
                    raise ValueError("ranking receipt changed during aggregation")
                raw[name] = json.loads(content)
            old = raw["report.json"]
            if old["archive"] != archive or old["model_sha256"] != sealed["frozen.json"]:
                raise ValueError("ranking model receipt changed")
            if raw["frozen.json"]["provenance"] == meta:
                history.append(_point(key, old))
        history.append(_point(directory.name, report))
        _write(directory / "series.json", sorted(history, key=lambda r:r["utc_ns"]))
        db.execute("INSERT INTO rank_runs VALUES (?,?,?)",
                   (directory.name, archive, json.dumps(evidence.inventory(directory), sort_keys=True)))
    return dict(directory=str(directory), **report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.home.expanduser().resolve()), indent=2, allow_nan=False))
