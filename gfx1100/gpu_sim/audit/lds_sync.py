"""Freeze predictions before capture and replay four-wave LDS synchronization panels."""

import argparse
import hashlib
import json
import lzma
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from hw_prob.gpu_sim_prob import lds_sync, mixed
from ..api import model_id
from ..engine import simulate
from ..isa import parse
from ..profile import ROOT, check, digest, load, read
from ..validation import comparison, score

ARCHIVE = ROOT / "reports/lds-sync-20261217.json.xz"
BLIND = ROOT / "reports/lds-blind-20261217.json.xz"
RECHECK = ROOT / "reports/lds-recheck-20261217.json.xz"
VERIFY = ROOT / "reports/lds-verify-20261217.json.xz"
CONFIRM = ROOT / "reports/lds-confirm-20261217.json.xz"


def predict(p, source):
    code = parse(source, branches={".Lwindow": True})
    result = simulate(p, code, waves=4, cache="GL0")
    return result["period"], result["converged"]


def forecast(directory, prefix, names):
    p = load()
    model = model_id()
    for panel in names:
        rows = {}
        for name, _ in mixed.cases(panel):
            source = ".Lwindow:\n" + "\n".join(mixed.body(name))
            value, ok = predict(p, source)
            rows[name] = dict(prior=value, prior_converged=ok, source=source)
        with (directory / f"{prefix}{panel}.json").open("x") as f:
            json.dump(dict(original_model=model, profile=digest(p), rows=rows), f)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def pack(directory, destination, before, after, names):
    panels = {}
    for panel in names:
        folder = directory / panel
        capture = read(folder / "mixed.json")
        for file in ("ticks", "loops.inc", "bench"):
            check(hashlib.sha256((folder / file).read_bytes()).hexdigest() == capture["hashes"][file],
                  "probe output mismatch")
        panels[panel] = dict(
            capture=capture,
            ticks=(folder / "ticks").read_text(),
            before=read(directory / f"{before}{panel}.json"),
            after=read(directory / f"{after}{panel}.json"),
        )
    data = dict(panels=panels)
    with lzma.open(destination, "xt") as f:
        json.dump(dict(sha256=digest(data), data=data), f)


def replay(p, archive=ARCHIVE, names=lds_sync.ORIGINAL):
    with lzma.open(archive, "rt") as f:
        obj = json.load(f)
    data = obj["data"]
    check(digest(data) == obj["sha256"], "LDS sync archive hash")
    check(set(data["panels"]) == set(names), "LDS sync coverage")
    groups = {}
    models = {}
    current = model_id(), digest(p)
    with TemporaryDirectory() as tmp:
        for name, item in data["panels"].items():
            panel = item["capture"]
            check(panel["waves"] == 4 and panel["iterations"] == [64, 192, 320], "LDS sync grid")
            check(sha(mixed.generate(4, name)) == panel["hashes"]["loops.inc"], "probe changed")
            check(sha(item["ticks"]) == panel["hashes"]["ticks"], "ticks changed")
            path = Path(tmp) / name
            path.write_text(item["ticks"])
            samples = mixed.analyze(path, 4, name)
            if names != lds_sync.ORIGINAL:
                check("att" in panel, "missing ATT")
            for sample, row in zip(samples, panel["rows"], strict=True):
                if "att" in panel:
                    check(len(row["att_gap_ticks"]) == len(list(mixed.body(row["pattern"])))
                          and len(panel["att"]) == 8, "incomplete ATT")
                    sample.update(pc=row["pc"], att_gap_ticks=row["att_gap_ticks"])
                check(sample == row, "LDS sync samples mismatch")
            for version in ("before", "after"):
                frozen = item[version]
                identity = (frozen["original_model"], frozen["profile"])
                check(models.setdefault(version, identity) == identity, "inconsistent forecast")
                check(set(frozen["rows"]) == {r["pattern"] for r in samples}, "missing forecast")
            split, = {r["split"] for r in samples}
            rows = []
            for sample in samples:
                key = sample["pattern"]
                prior, updated = [item[v]["rows"][key] for v in ("before", "after")]
                check(prior["source"] == updated["source"] == sample["source"], "ISA mismatch")
                value, ok = predict(p, sample["source"])
                if current == models["after"]:
                    check((value, ok) == (updated["prior"], updated["prior_converged"]),
                          "non-reproducible prediction")
                rows.append(comparison(
                    key, value, sample["sclk"], stable=sample["stable"], converged=ok,
                    prior=prior["prior"], prior_converged=prior["prior_converged"],
                    frozen=updated["prior"], frozen_converged=updated["prior_converged"],
                    **{k: sample[k] for k in ("pc", "att_gap_ticks") if k in sample},
                ))
            result = score(rows, 0.05)
            for version in ("prior", "frozen"):
                errors = [abs(r[version] / r["observed"] - 1) for r in rows]
                result[version + "_mean_error"] = mean(errors)
                result[version + "_accepted"] = sum(
                    err <= 0.05 and r["stable"] and r[version + "_converged"]
                    for err, r in zip(errors, rows, strict=True)
                )
            result.update(unstable=sum(not r["stable"] for r in rows),
                          unconverged=sum(not r["converged"] for r in rows))
            groups[name + "_" + split] = result
    return dict(
        sha256=obj["sha256"], models=models, panels=groups,
        current_model=current[0], matches_frozen=current == models["after"],
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("forecast", "pack", "replay"))
    cli.add_argument("--directory", type=Path, default=Path.cwd())
    cli.add_argument("--archive", type=Path)
    cli.add_argument("--before", default="v7-")
    cli.add_argument("--after", default="v8-")
    suites = cli.add_mutually_exclusive_group()
    suites.add_argument("--confirm", action="store_true")
    suites.add_argument("--verify", action="store_true")
    suites.add_argument("--recheck", action="store_true")
    suites.add_argument("--blind", action="store_true")
    args = cli.parse_args()
    names, default = lds_sync.ORIGINAL, ARCHIVE
    if args.confirm:
        names, default = lds_sync.CONFIRM, CONFIRM
    if args.verify:
        names, default = lds_sync.VERIFY, VERIFY
    if args.recheck:
        names, default = lds_sync.RECHECK, RECHECK
    if args.blind:
        names, default = lds_sync.BLIND, BLIND
    args.archive = args.archive or default
    if args.action == "forecast":
        forecast(args.directory, args.after, names)
    elif args.action == "pack":
        pack(args.directory, args.archive, args.before, args.after, names)
    else:
        print(json.dumps(replay(load(), args.archive, names), indent=2))
