"""Freeze and replay LDS dispatch experiments. No GPU access here."""

import argparse
from collections import defaultdict
from dataclasses import replace
from hashlib import sha256
import json
import lzma
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from hw_prob.gpu_sim_prob import dispatch, mixed
from ..api import model_id
from ..engine import simulate
from ..isa import parse
from ..profile import ROOT, check, digest, load, read, save
from ..validation import ranking
from .dispatch_guard import exposed

ARCHIVE = ROOT / "reports/dispatch-20261217.json.xz"
MODES = ("base", "coupled", "pressure")


def predict(p, source, pc=4):
    code = [replace(x, pc=x.pc + pc) for x in parse(source, branches={".Lwindow": True})]
    scores = {}
    for mode in MODES:
        r = simulate(p, code, cache="GL0", dispatch_experiment=None if mode == "base" else mode)
        scores[mode] = [r["period"], r["converged"]]
    scores["guarded"] = scores["base" if exposed(p, code, 4) else "pressure"]
    return scores


def forecast(panel):
    p = load()
    rows = {}
    for key, _ in mixed.cases(panel):
        src = ".Lwindow:\n" + "\n".join(mixed.body(key))
        rows[key] = dict(scores=predict(p, src), source=src)
    return dict(
        model=model_id(),
        profile=digest(p),
        rows=rows,
        guard=sha256(Path(__file__).with_name("dispatch_guard.py").read_bytes()).hexdigest(),
    )


def pack(folder, destination):
    data = {}
    for panel in dispatch.PANELS:
        capture = read(folder / panel / "mixed.json")
        for path in ("bench", "loops.inc", "ticks"):
            check(
                sha256((folder / panel / path).read_bytes()).hexdigest() == capture["hashes"][path],
                "probe drift",
            )
        data[panel] = dict(
            capture=capture,
            ticks=(folder / panel / "ticks").read_text(),
            frozen=read(folder / (panel + ".json")),
        )
    with lzma.open(destination, "xt") as f:
        json.dump(dict(data=data, sha256=digest(data)), f)


def summary(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[digest(row["group"])].append(row)
    result = {}
    for mode in (*MODES, "guarded"):
        stats = []
        errors = []
        unstable = unconverged = 0
        for group in groups.values():
            points = []
            for row in group:
                value, ok = row["scores"][mode]
                points.append(
                    dict(
                        name=row["name"],
                        predicted=value,
                        converged=ok,
                        observed=row["observed"],
                        stable=row["stable"],
                    )
                )
                unstable += not row["stable"]
                unconverged += not ok
                errors.append(abs(value / row["observed"] - 1))
            if len(points) > 1:
                stats.append(ranking(points, k=min(3, len(points))))
        result[mode] = dict(
            count=len(rows),
            unstable=unstable,
            unconverged=unconverged,
            mean_error=mean(errors),
            worst=max(errors),
            **{k: sum(s[k] for s in stats) for k in ("correct", "significant", "ties")},
            reversed_pairs=[pair for s in stats for pair in s["inversions"]],
            inversions=sum(len(s["inversions"]) for s in stats)
        )
    return result


def replay(archive=ARCHIVE):
    with lzma.open(archive, "rt") as f:
        obj = json.load(f)
    check(
        obj["sha256"] == digest(obj["data"]) and set(obj["data"]) == set(dispatch.PANELS),
        "archive drift",
    )
    p = load()
    reports = {}
    for panel, record in obj["data"].items():
        capture = record["capture"]
        frozen = record["frozen"]
        guard_hash = sha256(Path(__file__).with_name("dispatch_guard.py").read_bytes()).hexdigest()
        guard_frozen = frozen.get("guard") == guard_hash
        matched = (model_id(), digest(p)) == (frozen["model"], frozen["profile"])
        check(
            capture["waves"] == 4
            and capture["iterations"] == [64, 192, 320]
            and len(capture["att"]) == 8,
            "incomplete panel",
        )
        check(
            sha256(mixed.generate(4, panel).encode()).hexdigest() == capture["hashes"]["loops.inc"],
            "changed probe",
        )
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ticks"
            path.write_text(record["ticks"])
            check(
                sha256(path.read_bytes()).hexdigest() == capture["hashes"]["ticks"], "invalid ticks"
            )
            recomputed = mixed.analyze(path, 4, panel)
        rows = []
        for raw, row in zip(recomputed, capture["rows"], strict=True):
            check(all(row[k] == v for k, v in raw.items()), "sample mismatch")
            name = row["pattern"]
            _, width, ops, *form = name.split("/")
            prior = frozen["rows"][name]
            check(row["pc"] % 128 == 4 and prior["source"] == row["source"], "source drift")
            gaps = row["att_gap_ticks"]
            check(len(gaps) == len(list(mixed.body(name))), "bad ATT length")
            scores = predict(p, row["source"])
            before = prior.get("scores")
            if panel == "dispatch-confirm":
                check("guard" in frozen and "guarded" in prior["scores"], "missing guard forecast")
            if row["split"] == "holdout":
                check(before is not None, "missing frozen experiment")
            if matched and before is not None:
                check(all(before[k] == scores[k] for k in MODES), "forecast drift")
                if guard_frozen:
                    check(before["guarded"] == scores["guarded"], "guard drift")
            group = (width, tuple(form), "".join(sorted(ops)))
            rows.append(
                dict(
                    name=name,
                    observed=row["sclk"],
                    stable=row["stable"],
                    scores=scores,
                    group=group,
                    att_dm=[gaps[i] for i in range(len(ops) - 1) if ops[i : i + 2] == "DM"],
                )
            )
        reports[panel] = dict(
            summary=summary(rows),
            matches_frozen=matched,
            guard_matches_frozen=matched and guard_frozen,
            frozen_model=frozen["model"],
            rows=rows,
        )
    with lzma.open(ROOT / "reports/odd-20261217.json.xz", "rt") as f:
        old = json.load(f)
    check(digest(old["data"]) == old["sha256"], "odd capture drift")
    rows = []
    for row in old["data"]["panels"][0]["rows"]:
        key = row["pattern"]
        group = (
            row["pc"] % 128,
            key.count("D"),
            len(key.lstrip("D").split("D")[0]),
            key.endswith("TB"),
        )
        rows.append(
            dict(
                name=key,
                group=group,
                observed=row["sclk"],
                stable=row["stable"],
                scores=predict(p, row["source"], row["pc"]),
            )
        )
    reports["odd_regression"] = dict(summary=summary(rows), rows=rows)
    return dict(model=model_id(), profile=digest(p), archive=obj["sha256"], panels=reports)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("forecast", "pack", "replay"))
    parser.add_argument("--panel", choices=dispatch.PANELS)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.action == "forecast":
        check(args.panel and args.out, "need --panel and --out")
        save(args.out, forecast(args.panel))
    elif args.action == "pack":
        check(args.directory, "need --directory")
        pack(args.directory, args.archive)
    else:
        report = replay(args.archive)
        if args.out:
            save(args.out, report)
        print(json.dumps({k: v["summary"] for k, v in report["panels"].items()}, indent=2))
