"""CPU-only forecast and replay for independent scalar write-to-memory controls."""

import argparse
from collections import defaultdict
from pathlib import Path
from statistics import median, mean
from hw_prob.gpu_sim_prob import scalar_window as probe
from ..api import model_id
from ..profile import ROOT, check, digest, load, read, save
from .read_handoff import predictions, samples


def programs():
    return digest([probe.timed(r) for r in probe.panel()])


def forecast():
    p = load()
    predict = predictions(p)
    rows = {}
    for key, waves, rot, pairs in probe.contrasts():
        if rot or waves > p["simds_per_wgp"]:
            continue
        rows[key] = {}
        for engine in ("fast", "full"):
            delta = [predict(probe, a, waves)[engine] - predict(probe, b, waves)[engine]
                     for a, b in pairs]
            pred = delta[0] if len(delta) == 1 else (delta[-1]-delta[0])/8
            rows[key][engine] = dict(delta=delta, prediction=pred)
    return dict(profile=digest(p), model=model_id(), programs=programs(), rows=rows,
                fast=digest({f.name: f.read_text() for f in (ROOT/"fast").glob("*.py")}),
                units="single: SCLK difference vs NOP, stream: differential SCLK per train")


def compare(frozen, folders):
    check(frozen["programs"] == programs(), "instruction stream changed")
    rows = {}
    errors = defaultdict(list)
    for group in samples(folders, probe):
        key = group[0]["key"]
        check(all(r["key"] == key for r in group), "key drift")
        kind, variation, _, waves, policy = key.split("/")
        if policy == "rotating" or int(waves) > 4:
            continue
        check(key not in rows and key in frozen["rows"], "unpaired forecast")
        measures = [r["delta"][0]["median"] if kind == "single" else r["slope"]["median"] for r in group]
        row = frozen["rows"][key]
        rows[key] = dict(measured=measures, forecast=row,
                         by_length=[[v["median"] for v in r["delta"]] for r in group])
        for engine in ("fast", "full"):
            errors[f"{engine}/{kind}/{variation}"].append(abs(median(measures)-row[engine]["prediction"]))
    check(rows.keys() == frozen["rows"].keys(), "missing predictions")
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
