"""Offline replay of equal-work issue controls. All eliminations are counterfactual."""

import argparse
from collections import Counter, defaultdict
from itertools import combinations
import json
import lzma
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from timeit import repeat

from .issue_pairs import WAVES, POLICY, compiled, freeze, mixed
from .isolation import audit, structure
from ..fast import Model, steady
from ..isa import parse
from ..fast.screen import estimate
from ..profile import ROOT, check, digest, read, load

ARCHIVE = ROOT / "reports/issue-pairs-v1.json.xz"


def pack(folder, target):
    frozen, capture = read(folder / "freeze.json"), read(folder / "capture.json")
    clocks = read(folder / "clocks.json")
    check(frozen == freeze() and digest(frozen) == capture["frozen"], "prediction drift")
    check(mixed.core.sha(folder / "clocks.json") == capture["clocks"]
          and clocks["mode"] == capture["policy"] == "auto", "clock evidence")
    panels = []
    for w, signature in zip(WAVES, capture["panels"], strict=True):
        base = folder / f"w{w}"
        check(mixed.core.sha(base / "mixed.json") == signature, "changed panel")
        p = read(base / "mixed.json")
        check(p["waves"] == w and p["iterations"] == [64, 192, 320], "grid")
        check(p["rows"] == mixed.analyze(base / "ticks", w, "issue"), "capture drift")
        check((base / "loops.inc").read_text() == mixed.generate(w, "issue"), "probe drift")
        for name, fingerprint in p["hashes"].items():
            path = (mixed.ROOT if name in frozen["probes"] else base) / name
            check(mixed.core.sha(path) == fingerprint, "source drift")
        panels.append(dict(waves=w, ticks=(base / "ticks").read_text(), hashes=p["hashes"]))
    data = dict(frozen=frozen, capture=capture, clocks=clocks, panels=panels)
    with lzma.open(target, "xt") as stream:
        json.dump(dict(data=data, sha256=digest(data)), stream)


def evidence(path):
    with lzma.open(path, "rt") as stream:
        archive = json.load(stream)
    data = archive["data"]
    check(digest(data) == archive["sha256"], "changed evidence")
    frozen = data["frozen"]
    check(digest(frozen) == data["capture"]["frozen"] and frozen["policy"] == POLICY,
          "changed forecast")
    rows, manifest = [], []
    with TemporaryDirectory() as tmp:
        ticks = Path(tmp) / "ticks"
        for w, panel in zip(WAVES, data["panels"], strict=True):
            ticks.write_text(panel["ticks"])
            check(w == panel["waves"] and mixed.core.sha(ticks) == panel["hashes"]["ticks"],
                  "changed ticks")
            for sample in mixed.analyze(ticks, w, "issue"):
                name = sample["pattern"]
                key = f"{w}/{name}"
                row = frozen["rows"][key]
                check(row["source"] == digest(sample["source"]) and
                      row["split"] == sample["split"], "body drift")
                _, kind, requests, chains, order = name.split("/")
                body = sample["source"].splitlines()[1:]
                graph, family = structure(body)
                manifest.append(dict(split=row["split"], panel=kind, graph=graph,
                                     config=(w, kind, requests, chains), body=row["source"],
                                     family=family))
                rows.append(dict(**row, key=key, group=key.rsplit("/", 1)[0], order=order,
                                 wave=w, kind=kind, actual=sample["sclk"], stable=sample["stable"]))
    check(len(rows) == len(frozen["rows"]), "missing forecast")
    return rows, audit(manifest)


def summarize(rows, field):
    groups = defaultdict(list)
    counts = Counter(groups=0, complete=0, best_kept=0, gains=0, missed=0)
    losses, errors, pct = [], [], []
    for r in rows:
        groups[r["group"]].append(r)
        errors.append(abs(r[field] - r["actual"]))
        pct.append(errors[-1] / r["actual"])
    margin = POLICY["significance"]
    for group in groups.values():
        counts["groups"] += 1
        parent, = [r for r in group if r["order"] == "parent"]
        valid = lambda r: r["stable"] and (field != "steady" or r["converged"])
        for a, b in combinations(group, 2):
            if not valid(a) or not valid(b):
                key = "uncovered"
            elif max(a["actual"], b["actual"]) <= (1+margin)*min(a["actual"], b["actual"]):
                key = "observed_tie"
            elif a[field] == b[field]:
                key = "predicted_tie"
            elif (a[field]-b[field])*(a["actual"]-b["actual"]) > 0:
                key = "correct"
            else:
                key = "reversed"
            counts["all_" + key] += 1
            if parent in (a, b):
                counts["parent_" + key] += 1
        if not all(map(valid, group)):
            continue
        counts["complete"] += 1
        ordered = sorted(group, key=lambda r: r[field])
        best = min(r["actual"] for r in group)
        threshold = ordered[POLICY["top_k"]-1][field]
        kept = [r for r in group if r[field] <= threshold]
        counts["best_kept"] += any(r["actual"] == best for r in kept)
        counts["kept"] += len(kept)
        losses.append(ordered[0]["actual"]/best - 1)
        for child in group:
            if child["actual"]*(1+margin) < parent["actual"]:
                counts["gains"] += 1
                counts["missed"] += child not in kept
    return dict(n=len(rows), unstable=sum(not r["stable"] for r in rows),
                unconverged=sum(not r["converged"] for r in rows), mae=mean(errors),
                mape=mean(pct), max_error=max(pct), counts=dict(counts),
                top1_mean_loss=mean(losses) if losses else None,
                top1_max_loss=max(losses, default=None),
                top2_recall=counts["best_kept"]/counts["complete"] if counts["complete"] else None,
                false_prune=counts["missed"]/counts["gains"] if counts["gains"] else None)


def costs():
    profile = load()
    models = {w: Model(profile, waves=w, cache=POLICY["cache"]) for w in WAVES}
    def decode(src):
        return parse(src, branches={".Lwindow": True})

    inputs = [(models[int(key.split("/")[0])], src, decode(src), code)
              for key, _, src, code in compiled(profile)]

    def bench(score):
        def batch():
            for model, src, path, code in inputs:
                score(model, src, path, code)
        batch()
        return median(repeat(batch, number=3, repeat=5))*1e6/(3*len(inputs))

    def cold(model, _, path, code):
        model.compile.cache_clear()
        return tuple(map(model.compile, path))

    def hot(model, _, path, code):
        return tuple(map(model.compile, path))

    return dict(paths=len(inputs), parse_us=bench(lambda m,s,p,c: decode(s)),
                compile_empty_lru_us=bench(cold), compile_warm_lru_us=bench(hot),
                estimate_precompiled_us=bench(lambda m,s,p,c: estimate(c)),
                steady_precompiled_us=bench(lambda m,s,p,c: steady(c)))


def report(path):
    rows, split = evidence(path)
    result = dict(split=split, matches_current=freeze()["rows"] == {
        r["key"]: {k:r[k] for k in ("split","source","steady","estimate","converged")}
        for r in rows})
    for name in ("train", "holdout"):
        subset = [r for r in rows if r["split"] == name]
        result[name] = {field:summarize(subset, field) for field in ("estimate", "steady")}
        for field in ("wave", "kind"):
            result[name][field] = {v:summarize([r for r in subset if r[field] == v], "estimate")
                                   for v in sorted({r[field] for r in subset})}
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", type=Path, default=ARCHIVE)
    cli.add_argument("--pack", type=Path)
    cli.add_argument("--costs", action="store_true")
    args = cli.parse_args()
    if args.pack:
        pack(args.pack, args.archive)
    result = report(args.archive)
    if args.costs:
        result["cpu"] = costs()
    print(json.dumps(result, indent=2))
