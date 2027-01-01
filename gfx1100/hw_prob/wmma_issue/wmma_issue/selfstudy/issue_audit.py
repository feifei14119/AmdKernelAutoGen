"""Compare a new independent GPU study with static predictions and historical ATT medians."""

import argparse
import gzip
import json
import lzma
from collections import Counter
from pathlib import Path

from . import model, paths, provenance
from .provenance import require

BUNDLED = Path(paths.BUNDLED)
EVIDENCE = BUNDLED / "issue_repeat_v1.json.xz"
ROLES = ("warm", "W", "sentinel", "item")


def collect(directory):
    data = {}
    hashes = set()
    runs = {}
    for f in sorted((directory / "raw").glob("*.json.gz")):
        with gzip.open(f) as fh:
            cases = json.load(fh)
        family = f.name.split(".")[0]
        for r in cases.values():
            p = r.get("provenance", {})
            run = p.get("run_id")
            require(run and not r.get("error") and r["quality"]["valid"], f"incomplete {family}")
            if run not in runs:
                m = json.loads((directory / "runs" / run / "manifest.json").read_text())
                require(m["target"] == "gfx1100" and m["run_id"] == run, "identity")
                runs[run] = {
                    k: m[k]
                    for k in (
                        "assembly_hash",
                        "code_object_hash",
                        "environment_hash",
                        "source_hash",
                    )
                }
            require(runs[run]["environment_hash"] == p["environment_hash"], "environment mismatch")
            hashes.add(p["environment_hash"])
        data[family] = cases
    require(len(hashes) == 1 and data, "mixed environment")
    return dict(runs=runs, families=data)


def audit(raw):
    per = {}
    totals = Counter()
    params = model.load_params()
    for fam, cases in raw["families"].items():
        c = Counter()
        oldfile = BUNDLED / "raw" / (fam + ".json.gz")
        if oldfile.exists():
            with gzip.open(oldfile) as f:
                old = json.load(f)
        else:
            old = {}
        for name, r in cases.items():
            require(r["provenance"]["run_id"] in raw["runs"], "missing run")
            pred, obs, rows = model.predict_case(r, params)
            c["cases"] += 1
            c["exact_cases"] += model.score_case(r, params)["abs"] == 0
            prev = old.get(name)
            same = bool(
                prev and not prev.get("error") and model.case_seq(prev) == model.case_seq(r)
            )
            if same:
                prior = [
                    x["issue"] for x in prev["rows"] if x["role"] not in ("ctrl", "branch", "label")
                ]
                c["matched_cases"] += 1
            for j, (p, t, x) in enumerate(zip(pred, obs, rows)):
                if t is None or x["role"] not in ROLES:
                    continue
                require(p is not None, "missing issue")
                c["rows"] += 1
                c["exact"] += p == t
                c["within_one"] += abs(p - t) <= 1
                c["absolute_ticks"] += abs(p - t)
                c["variable"] += x["min"] != x["max"]
                if same and prior[j] is not None:
                    c["paired_rows"] += 1
                    c["paired_equal"] += prior[j] == t
        per[fam] = dict(c)
        totals.update(c)
    require(totals["rows"] > 0, "empty")
    return dict(
        totals=dict(totals),
        families=per,
        unit="ATT ticks",
        runs=len(raw["runs"]),
        row_exact=totals["exact"] / totals["rows"],
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--collect", type=Path)
    ap.add_argument("--archive", type=Path, default=EVIDENCE)
    a = ap.parse_args()
    if a.collect:
        raw = collect(a.collect)
        with lzma.open(a.archive, "xb") as f:
            f.write(json.dumps(raw, separators=(",", ":")).encode())
    if a.archive.resolve() == EVIDENCE.resolve():
        require(
            provenance.file_hash(EVIDENCE)
            == "ae586b84ca159e4e0bd4efa43890224107e1394ebd15d16746c846fccaa8fa49",
            "issue evidence drift",
        )
    with lzma.open(a.archive) as f:
        report = audit(json.load(f))
    report["sha256"] = provenance.file_hash(a.archive)
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
