"""Offline historical GEMM checks against a frozen gfx1100 profile.

Run from gfx1100/kernel_gen/gemm with python3 -B peekperf_regression/sim_regression.py -o FILE.
These archived loops never provide model parameters or search inputs.
"""

import argparse
import hashlib
import json
import lzma
from pathlib import Path
from statistics import linear_regression, mean, median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from gpu_sim.engine import simulate
from gpu_sim.isa import decode, parse
from gpu_sim.profile import DEFAULT, PROVIDER, ROOT, check, digest, load, read, save
from gpu_sim.validation import comparison, ranking, score


STUDY = PROVIDER / "baseline"
HISTORICAL = ROOT / "reports/gpu_sim_prob-20261217-v3.json.xz"


def verify_baseline():
    manifest = read(STUDY / "manifest.json")
    for name, sha in manifest["sha256"].items():
        check(
            hashlib.sha256((STUDY / name).read_bytes()).hexdigest() == sha,
            "historical input changed: " + name,
        )


def static_paths(suite, keys):
    with lzma.open(STUDY / "paths.json.xz", "rt") as f:
        sources = json.load(f)[suite]
    return [sources[k] for k in keys]


def suite(p, name):
    raw = read(STUDY / (name + "_v1.json"))
    rows = raw.get("rows", raw)
    sources = static_paths(name, rows)
    fixture = read(ROOT / "examples/core.json")
    cores = []
    windows = []
    for (key, r), src in zip(rows.items(), sources, strict=True):
        core = key.startswith("prefix")
        code = (
            parse(src, fixture["entry"], fixture["branches"])
            if core
            else parse(src, branches={".Lwindow": True})
        )
        res = simulate(
            p, code, steps=fixture["steps"] if core else 1, cache="GL2" if core else "GL0"
        )
        (cores if core else windows).append(
            comparison(
                key,
                res["period"],
                r["sclk"],
                stable=r["stable"],
                converged=res["converged"],
                att_ticks=r["att_ticks"],
            )
        )
    return dict(
        sha256=digest(raw),
        ranking=ranking(cores),
        cores=score(cores, 0.05),
        windows=score(windows, 0.03),
    )


def historical_core(p, archive=HISTORICAL):
    with lzma.open(archive, "rt") as f:
        obj = json.load(f)
    d = obj["data"]
    check(obj["sha256"] == digest(d), "capture hash")
    rows = d["core"]["rows"]
    a, b, c = [rows[str(i)] for i in [20, 36, 52]]
    samples = [(y - x) / 32 for x, y in zip(a["repeats"], c["repeats"], strict=True)]
    check(len(samples) == 7, "core repeat count")
    obs = median(samples)
    mid = abs((a["plain"]["sclk"] + c["plain"]["sclk"]) / 2 / b["plain"]["sclk"] - 1)
    drift = max(abs(x / obs - 1) for x in samples)
    fixture = read(ROOT / "examples/core.json")
    path = ROOT / "examples" / fixture["file"]
    check(
        hashlib.sha256(path.read_bytes()).hexdigest() == d["core"]["fixture"],
        "regression fixture drift",
    )
    sim = simulate(
        p, parse(path.read_text(), fixture["entry"], fixture["branches"]), steps=fixture["steps"]
    )
    r = comparison(
        "prefix6",
        sim["period"],
        obs,
        span=[min(samples), max(samples)],
        mid_error=mid,
        drift=drift,
        stable=max(mid, drift) <= 0.02,
        converged=sim["converged"],
    )
    return score([r], 0.05)


def fixed_windows(p):
    raw = read(STUDY / "lds_clock_model_v1.json")
    windows = raw["windows"]
    sources = static_paths("lds", [r["order"] for r in windows.values()])
    rows = []
    for (k, r), src in zip(windows.items(), sources, strict=True):
        sim = simulate(p, parse(src, branches={".Lwindow": True}))
        rows.append(
            comparison(
                k,
                sim["period"],
                r["shader_cycles"],
                stable=r["identified"],
                converged=sim["converged"],
            )
        )
    return dict(score(rows, 0.03), sha256=digest(raw))


def paired_fit(rounds, n):
    """Return reference and candidate TFLOPS from median HIP event durations in us."""
    ks = [64, 640, 1216, 1792, 2368, 2944]
    check(n in (4, 6) and len(rounds) == 3, "invalid paired fit")
    for batch in rounds:
        check(set(batch) == set(map(str, ks)), "paired K grid")
        for pairs in batch.values():
            check(
                len(pairs) == 24
                and all(
                    len(pair) == 2 and all(0 < t < float("inf") for t in pair) for pair in pairs
                ),
                "invalid paired samples",
            )

    def fit(side):
        y = [median(pair[side] for batch in rounds for pair in batch[str(k)]) for k in ks[:n]]
        slope = linear_regression(ks[:n], y).slope
        check(slope > 0, "invalid paired slope")
        return 2 * 576 * 768 / 1e6 / slope

    return [fit(0), fit(1)]


def paired_loops(p, archive=ROOT / "reports/paired-20261217.json.xz"):
    """Replay only static instructions. Compare ratios within each paired process."""
    with lzma.open(archive, "rt") as f:
        obj = json.load(f)
    data = obj["data"]
    check(digest(data) == obj["sha256"], "paired capture hash")
    inputs = {row["id"]: row for row in data["rows"]}
    check(len(inputs) == len(data["rows"]) == 39 and data["reference"] in inputs, "paired coverage")
    ref = inputs[data["reference"]]

    def predict(row):
        code = [decode(*inst) for inst in row["code"]]
        check(sum(x.unit == "matrix" for x in code) == 36, "paired work")
        s = simulate(p, code, waves=4, groups=1, steps=2, iterations=8, cache="GL2")
        return s["period"] / 32, s["converged"]

    baseline, ok = predict(ref)
    rows = []
    for key, x in inputs.items():
        if x is ref:
            continue
        timing = x["measurement"]
        identity = timing["identity"]
        check(
            identity["arch"] == "gfx1100"
            and identity["base"] == ref["binary"]
            and identity["co"] == x["binary"],
            "paired binary mismatch",
        )
        current, converged = predict(x)
        short, long = [paired_fit(timing["rounds"], n) for n in (4, 6)]
        check(
            all(
                [round(v, 3) for v in fit] == timing[label]
                for label, fit in [("fit4", short), ("fit6", long)]
            ),
            "paired slope mismatch",
        )
        observed = long[1] / long[0]
        rows.append(
            comparison(
                key,
                baseline / current,
                observed,
                prior=ref["prior"] / x["prior"],
                fit4=short,
                fit6=long,
                sclk_per_k=current,
                frozen_sclk_per_k=x["sclk_per_k"],
                converged=ok and converged,
                fit4_ratio=short[1] / short[0],
            )
        )
    return dict(
        score(rows, 0.05),
        sha256=obj["sha256"],
        reference=ref["id"],
        reference_sclk_per_k=baseline,
        reference_median_tflops=median(r["fit6"][0] for r in rows),
        prior_mean_error=mean(abs(r["prior"] / r["observed"] - 1) for r in rows),
        frozen_profile=data["profile"],
        unit="candidate/reference throughput",
    )


def evaluate(p):
    gates = {}
    out = dict(profile=digest(p), scope="historical_operator_regression")
    verify_baseline()
    out.update(
        fixed_windows=fixed_windows(p),
        paired=paired_loops(p),
        legacy=dict(read(STUDY / "att_audit.json"), status="retired_historical_only"),
        historical_core=historical_core(p),
    )
    gates.update(
        paired_ratio=out["paired"]["passed"],
        fixed_windows=out["fixed_windows"]["passed"],
        historical_core=out["historical_core"]["passed"],
    )
    for name in ["resource", "blind", "cross"]:
        out[name] = suite(p, name)
        for k in ["windows", "cores", "ranking"]:
            gates[name + "_" + k] = out[name][k]["passed"]
    return dict(gates=gates, passed=all(gates.values()), **out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, default=DEFAULT)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = evaluate(load(args.profile))
    save(args.output, result)
    print(json.dumps(result["gates"], indent=2))
    return int(args.check and not result["passed"])


if __name__ == "__main__":
    sys.exit(main())
