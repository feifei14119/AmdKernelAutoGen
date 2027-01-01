"""Freeze first, then independently check the equal-work probe and replay it."""

import argparse
import json
import lzma
from pathlib import Path
from statistics import median
from hw_prob.gpu_sim_prob import mixed
from ..api import model_id
from ..engine import simulate
from ..isa import parse
from ..profile import ROOT, check, digest, load, read, save
from ..validation import comparison, score

ARCHIVE = ROOT / "reports/diversity-20261221.json.xz"
WAVES = (1, 2, 4)


def freeze(p):
    rows = {}
    for name, _ in mixed.cases("diversity"):
        src = ".Lwindow:\n" + "\n".join(mixed.body(name))
        code = parse(src, branches={".Lwindow": True})
        for w in WAVES:
            r = simulate(p, code, waves=w, cache="GL0")
            rows[f"{w}/{name}"] = [digest(src), r["period"], r["converged"]]
    return dict(model=model_id(), profile=digest(p), rows=rows)


def pack(directory, target):
    frozen = read(directory / "freeze.json")
    check(frozen == freeze(load()), "forecast drift")
    panels = []
    for w in WAVES:
        folder = directory / f"w{w}"
        panel = read(folder / "mixed.json")
        for key, fingerprint in panel["hashes"].items():
            path = (mixed.ROOT if key in ("mixed.py", "mixed.hip", "diversity.py") else folder) / key
            check(mixed.core.sha(path) == fingerprint, "capture drift")
        check(panel["waves"] == w and panel["rows"] == mixed.analyze(
            folder / "ticks", w, "diversity"), "capture mismatch")
        panels.append(panel)
    obj = dict(frozen=frozen, panels=panels, clocks=read(directory / "clocks.json"))
    with lzma.open(target, "xt") as stream:
        json.dump(dict(data=obj, sha256=digest(obj)), stream)


def replay(p, path=ARCHIVE):
    with lzma.open(path, "rt") as stream:
        archive = json.load(stream)
    obj = archive["data"]
    check(digest(obj) == archive["sha256"], "changed evidence")
    current = freeze(p)["rows"]
    prior = obj["frozen"]["rows"]
    rows = []
    for w, panel in zip(WAVES, obj["panels"], strict=True):
        check(panel["waves"] == w and panel["iterations"] == [64,192,320], "wrong grid")
        for sample, (name, split) in zip(panel["rows"], mixed.cases("diversity"), strict=True):
            key = f"{w}/{name}"
            h, value, ok = current[key]
            check(sample["pattern"] == name and sample["split"] == split == "holdout"
                  and h == prior[key][0] == digest(sample["source"]), "holdout drift")
            a,b,c = sample["points"]
            check(len(a) == len(b) == len(c) == 5, "incomplete capture")
            obs = median((z-x)/256 for x,z in zip(a,c))
            check(obs == sample["sclk"], "invalid observation")
            rows.append(comparison(key, value, obs, stable=sample["stable"], converged=ok,
                                   prior=prior[key][1], prior_converged=prior[key][2]))
    check(len(rows) == len(prior) == len(current), "missing prediction")
    return dict(frozen=obj["frozen"]["model"], sha256=archive["sha256"],
                usage="regression_only", **score(rows, 0.05))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--freeze", type=Path)
    mode.add_argument("--pack", type=Path)
    cli.add_argument("--archive", type=Path, default=ARCHIVE)
    args = cli.parse_args()
    if args.freeze:
        save(args.freeze / "freeze.json", freeze(load()))
    else:
        if args.pack:
            pack(args.pack, args.archive)
        report = replay(load(), args.archive)
        report.pop("rows")
        print(json.dumps(report, indent=2))
