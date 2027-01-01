"""Queue prediction freeze and CPU replay. Never launches a kernel."""

import argparse
import json, lzma
from tempfile import TemporaryDirectory
from hashlib import sha256
from statistics import mean, median
from collections import defaultdict, Counter
from ..validation import ranking
from dataclasses import replace
from pathlib import Path
from hw_prob.gpu_sim_prob import mixed, ingress
from ..api import model_id
from ..isa import parse
from ..engine import simulate
from ..profile import ROOT, check, digest, load, read, save

ARCHIVE = ROOT / "reports/ingress-20261217.json.xz"
MODES = ("base", "credit", "paired", "calendar", "tiered")


def predict(p, src, delay):
    code = [replace(x, pc=x.pc + 4) for x in parse(src, branches={".Lwindow": True})]
    scores = {}
    for mode in MODES:
        r = simulate(
            p,
            code,
            cache="GL0",
            wave_offsets=[0, delay * 16] * 2,
            dispatch_experiment=None if mode == "base" else mode,
        )
        scores[mode] = [r["period"], r["converged"], r["stalls"].get("LDS read credits", 0)]
    return scores


def forecast(panel):
    p = load()
    rows = {}
    for key, _ in mixed.cases(panel):
        src = ".Lwindow:\n" + "\n".join(mixed.body(key))
        rows[key] = dict(source=src, scores=predict(p, src, int(key.split("/")[-1])))
    return dict(model=model_id(), profile=digest(p), rows=rows)


def summarize(rows, modes):
    result = {}
    for mode in modes:
        errors = []
        groups = defaultdict(list)
        accepted = unstable = unconverged = 0
        for row in rows:
            pred, ok, *_ = row["scores"][mode]
            err = abs(pred / row["sclk"] - 1)
            errors.append(err)
            unstable += not row["stable"]
            unconverged += not ok
            accepted += ok and row["stable"] and err <= 0.05
            name, width, ops, k, delay = row["pattern"].split("/")
            # Do not compare different partial wait values, consumer registers
            # or initial phase. Only permute an identical multiset.
            groups[name, width, "".join(sorted(ops)), k, delay].append(
                dict(
                    name=row["pattern"],
                    observed=row["sclk"],
                    predicted=pred,
                    stable=row["stable"],
                    converged=ok,
                )
            )
        ranks = [ranking(g, k=min(3, len(g))) for g in groups.values() if len(g) > 1]
        result[mode] = dict(
            count=len(rows),
            accepted=accepted,
            unstable=unstable,
            unconverged=unconverged,
            mean_error=mean(errors),
            worst=max(errors),
            **{k: sum(r[k] for r in ranks) for k in ("correct", "ties", "significant")},
            inversions=sum(len(r["inversions"]) for r in ranks)
        )
    return result


def pack(directory, archive):
    data = {}
    for panel in ingress.PANELS:
        root = directory / panel
        capture = read(root / "mixed.json")
        for file in ("bench", "ticks", "loops.inc"):
            check(
                sha256((root / file).read_bytes()).hexdigest() == capture["hashes"][file],
                "capture drift",
            )
        data[panel] = dict(
            capture=capture,
            repeats=[path.read_text() for path in sorted(root.glob("repeat[0-9]*"))],
            ticks=(root / "ticks").read_text(),
            frozen=read(directory / (panel + ".json")),
        )
    with lzma.open(archive, "xt") as f:
        json.dump(dict(sha256=digest(data), data=data), f)


def replay(archive):
    with lzma.open(archive, "rt") as f:
        obj = json.load(f)
    check(
        digest(obj["data"]) == obj["sha256"] and set(obj["data"]) == set(ingress.PANELS),
        "archive mismatch",
    )
    p = load()
    model = model_id()
    result = {}
    for panel, item in obj["data"].items():
        capture = item["capture"]
        frozen = item["frozen"]
        same = frozen["model"] == model and frozen["profile"] == digest(p)
        check(
            capture["waves"] == 4
            and capture["iterations"] == [64, 192, 320]
            and len(capture["att"]) == 8,
            "invalid run",
        )
        check(
            sha256(mixed.generate(4, panel).encode()).hexdigest() == capture["hashes"]["loops.inc"],
            "probe drift",
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ticks"
            path.write_text(item["ticks"])
            check(
                sha256(path.read_bytes()).hexdigest() == capture["hashes"]["ticks"],
                "clock data drift",
            )
            raw = mixed.analyze(path, 4, panel)
            repeats = defaultdict(list)
            for ticks in item["repeats"]:
                path.write_text(ticks)
                for obs in mixed.analyze(path, 4, panel):
                    repeats[obs["pattern"]].append((obs["sclk"], obs["stable"]))
        rows = []
        for r, x in zip(capture["rows"], raw, strict=True):
            check(all(r[k] == v for k, v in x.items()), "clock mismatch")
            key = r["pattern"]
            prior = frozen["rows"][key]
            samples = r["att_samples"]
            size = len(list(mixed.body(key)))
            check(r["pc"] % 128 == 4 and prior["source"] == r["source"], "ISA or PC drift")
            check(
                len(samples) == 78
                and all(len(s) == size for s in samples)
                and [median(c) for c in zip(*samples)] == r["att_gap_ticks"],
                "incomplete ATT",
            )
            ops = key.split("/")[2]
            scores = predict(p, r["source"], int(key.split("/")[-1]))
            if same:
                check(prior["scores"] == scores, "prediction drift")
            first = [
                next(
                    (i + 1 for i in range(len(ops) - 1) if ops[i : i + 2] == "DD" and v[i] > 1),
                    None,
                )
                for v in samples
            ]
            rows.append(
                dict(
                    pattern=key,
                    stable=r["stable"],
                    sclk=r["sclk"],
                    scores=scores,
                    phase=r["phase_quantiles"],
                    repeats=repeats[key],
                    first_gap=dict(Counter(str(j) for j in first)),
                )
            )
        entry = dict(
            matches_frozen=same,
            frozen_model=frozen["model"],
            summary=summarize(rows, MODES),
            rows=rows,
            widths={
                width: summarize([r for r in rows if r["pattern"].split("/")[1] == width], MODES)
                for width in sorted({r["pattern"].split("/")[1] for r in rows})
            },
        )
        if raw[0]["split"] == "holdout":
            modes = tuple(frozen["rows"][rows[0]["pattern"]]["scores"])
            check(set(modes) >= set(MODES[:4]), "missing holdout predictions")
            entry["frozen_scores"] = summarize(
                [r | dict(scores=frozen["rows"][r["pattern"]]["scores"]) for r in rows], modes
            )
        result[panel] = entry
    return dict(model=model, profile=digest(p), archive=obj["sha256"], panels=result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("forecast", "pack", "replay"))
    cli.add_argument("--archive", type=Path, default=ARCHIVE)
    cli.add_argument("--directory", type=Path)
    cli.add_argument("--panel", choices=ingress.PANELS)
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    if args.action == "forecast":
        check(args.out and args.panel, "need --out and --panel")
        save(args.out, forecast(args.panel))
    elif args.action == "pack":
        check(args.directory, "need --directory")
        pack(args.directory, args.archive)
    else:
        report = replay(args.archive)
        if args.out:
            save(args.out, report)
        print(json.dumps({k: v["summary"] for k, v in report["panels"].items()}, indent=2))
