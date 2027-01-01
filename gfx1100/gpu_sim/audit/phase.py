"""Freeze and replay same-PC launch skew controls without a GPU."""

import argparse
import json
import lzma
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from hw_prob.gpu_sim_prob import mixed
from hw_prob.gpu_sim_prob.phase import MASKS, PANEL
from ..profile import ROOT, check, digest, load, read, save
from . import ingress

ARCHIVE = ROOT / "reports/phase-20261217.json.xz"
RUNS = [f"{i}-{m}" for i, m in enumerate(MASKS)]
PAIRS = [(0, 1), (3, 2), (4, 5), (7, 6)]


def forecast():
    frozen = ingress.forecast(PANEL)
    p = load()
    for row in frozen["rows"].values():
        row["control"] = ingress.predict(p, row["source"], 0)
    return frozen


def pack(root, frozen, archive):
    capture = read(root / "capture.json")
    for path in (root / "bench", root / "loops.inc", mixed.ROOT / "mixed.hip"):
        check(
            sha256(path.read_bytes()).hexdigest() == capture["hashes"][path.name], "capture drift"
        )
    data = dict(
        capture=capture,
        frozen=read(frozen),
        ticks={name: (root / name / "ticks").read_text() for name in RUNS},
    )
    analyze(data)
    with lzma.open(archive, "xt") as f:
        json.dump(dict(data=data, sha256=digest(data)), f)


def check_trace(a, b, size):
    check(a["pc"] == b["pc"] and a["pc"] % 128 == 4, "PC drift")
    for row in (a, b):
        check(
            len(row["samples"]) == 78 and all(len(s) == size for s in row["samples"]),
            "incomplete ATT",
        )


def compare(group):
    deltas = [group[b]["sclk"] / group[a]["sclk"] - 1 for a, b in PAIRS]
    unstable = [i for i, r in enumerate(group) if not r["stable"]]
    consistent = not unstable and (min(deltas) > 0.02 or max(deltas) < -0.02)
    return dict(
        control=median(group[a]["sclk"] for a, b in PAIRS),
        delayed=median(group[b]["sclk"] for a, b in PAIRS),
        phase_quantiles=[r["phase_quantiles"] for r in group],
        sclk=[r["sclk"] for r in group],
        unstable=unstable,
        relative_changes=deltas,
        consistent=consistent,
    )


def analyze(data):
    capture, frozen = data["capture"], data["frozen"]
    hashes = capture["hashes"]
    code = mixed.generate(4, PANEL, runtime_phase=True)
    check(sha256(code.encode()).hexdigest() == hashes["loops.inc"], "probe drift")
    current = forecast()
    same = all(frozen[k] == current[k] for k in ("profile", "model"))
    check(set(frozen["rows"]) == set(current["rows"]), "missing cases")
    if same:
        check(frozen == current, "prediction drift")
    traces = [capture["traces"][m] for m in ("0", "32")]
    for t in traces:
        check(
            len(t["att"]) == 8
            and {k.split("_")[0] for k in t["att"] if k.startswith("se")}
            == {f"se{i}" for i in range(6)},
            "missing SE",
        )
    runs = []
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "ticks"
        for name in RUNS:
            path.write_text(data["ticks"][name])
            check(sha256(path.read_bytes()).hexdigest() == hashes[name], "clock drift")
            runs.append(mixed.analyze(path, 4, PANEL))
    rows = {}
    for a, b, *group in zip(*(t["rows"] for t in traces), *runs, strict=True):
        key = group[0]["pattern"]
        check_trace(a, b, len(list(mixed.body(key))))
        prior = frozen["rows"][key]
        check(prior["source"] == group[0]["source"], "ISA drift")
        rows[key] = dict(
            pc=a["pc"],
            **compare(group),
            frozen_control=prior["control"],
            frozen_delayed=prior["scores"],
        )
    # Remove common clock drift using the same instruction pattern's zero-sled
    # case in each launch. Different PCs still make this a diagnostic only.
    for key, row in rows.items():
        zero = rows[key.rsplit("/", 1)[0] + "/0"]
        centered = [x[1] - y[1] for x, y in zip(row["phase_quantiles"], zero["phase_quantiles"])]
        row["centered_offsets"] = [centered[b] - centered[a] for a, b in PAIRS]
    summary = {}
    for name, negative in (("negative", True), ("intervention", False)):
        subset = [r for k, r in rows.items() if k.endswith("/0") == negative]
        summary[name] = dict(
            count=len(subset),
            stable=sum(not r["unstable"] for r in subset),
            consistent=sum(r["consistent"] for r in subset),
        )
    return dict(
        model=current["model"],
        frozen_model=frozen["model"],
        matches_frozen=same,
        runs=RUNS,
        pairs=PAIRS,
        summary=summary,
        rows=rows,
    )


def replay(archive):
    with lzma.open(archive, "rt") as f:
        obj = json.load(f)
    check(digest(obj["data"]) == obj["sha256"], "archive mismatch")
    return dict(archive=obj["sha256"], **analyze(obj["data"]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("forecast", "pack", "replay"))
    cli.add_argument("--archive", type=Path, default=ARCHIVE)
    cli.add_argument("--directory", type=Path)
    cli.add_argument("--frozen", type=Path)
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    if args.action == "forecast":
        check(args.out, "need --out")
        save(args.out, forecast())
    elif args.action == "pack":
        check(args.directory and args.frozen, "need --directory and --frozen")
        pack(args.directory, args.frozen, args.archive)
    else:
        report = replay(args.archive)
        if args.out:
            save(args.out, report)
        print(json.dumps(report["summary"], indent=2))
