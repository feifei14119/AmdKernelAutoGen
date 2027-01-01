"""Freeze then test movement of independent scalar work across Mode 2 reads."""

import argparse
from collections import defaultdict
from statistics import median, mean
from pathlib import Path
from hw_prob.gpu_sim_prob import handoff
from ..api import model_id
from ..profile import ROOT, check, digest, load, read, save
from .read_handoff import predictions, samples


def forecast():
    p = load()
    predict = predictions(p)
    forecast = {}
    for row in handoff.panel():
        pipe, (burst, gap, side), n, space, _ = row
        for w in handoff.e.WAVES:
            if w > p["simds_per_wgp"]:
                continue
            key = f"{pipe}/{burst}/{gap}/{w}/" + ("local" if space == "ds" else "primed")
            values = forecast.setdefault(key, {})
            values.setdefault(side, {})[n] = predict(handoff, row, w)
    rows = {}
    for key, result in forecast.items():
        row = {}
        for engine in ("full", "fast"):
            a, b, c = [result["before"][n][engine] - result["after"][n][engine]
                       for n in handoff.REPEATS]
            row[engine] = dict(delta=[a, b, c], slope=(c-a)/2, residual=b-(a+c)/2)
        rows[key] = row
    return dict(profile=digest(p), model=model_id(), unit="SCLK per additional train",
                fast=digest({f.name: f.read_text() for f in (ROOT/"fast").glob("*.py")}),
                programs=digest([handoff.timed(r) for r in handoff.panel()]), rows=rows)


def compare(frozen, folders):
    check(frozen["programs"] == digest([handoff.timed(r) for r in handoff.panel()]),
          "instruction stream changed")
    keys = ("pipe", "burst", "scalar_count", "waves", "policy")
    rows = {}
    errors = defaultdict(list)
    for group in samples(folders, handoff):
        first = group[0]
        key = "/".join(str(first[k]) for k in keys)
        check(all(all(x[k] == first[k] for k in keys) for x in group), "sequence drift")
        if first["policy"] == "rotating" or first["waves"] > 4:
            continue
        check(key in frozen["rows"] and key not in rows, "mispaired row")
        slopes = [x["slope"]["median"] for x in group]
        row = frozen["rows"][key]
        rows[key] = dict(measured=slopes, residual=[x["midpoint_residual"]["median"] for x in group],
                         forecast=row, measured_delta=[[x["by_length"][str(n)]["median"]
                            for n in handoff.REPEATS] for x in group])
        for engine in ("full", "fast"):
            errors[engine + "/" + first["pipe"]].append(abs(median(slopes) - row[engine]["slope"]))
    check(rows.keys() == frozen["rows"].keys(), "incomplete predictions")
    return dict(frozen=digest(frozen), rows=rows,
                summary={k: dict(n=len(v), mae=mean(v), maximum=max(v)) for k,v in errors.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="*", type=Path)
    parser.add_argument("--frozen", type=Path)
    parser.add_argument("-o", required=True, type=Path)
    args = parser.parse_args()
    if bool(args.folders) != bool(args.frozen):
        parser.error("provide both --frozen and measured folders, or neither to freeze")
    save(args.o, compare(read(args.frozen), args.folders) if args.folders else forecast())
