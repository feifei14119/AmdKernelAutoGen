"""Score precommitted predictions against independent four-wave measurements."""

import argparse
import json
import lzma
from itertools import combinations
from pathlib import Path

from . import blind
from . import resource_data as rd
from .clock_model import require

ARCHIVE = rd.ARCHIVE.with_name("blind_v1.json.xz")


def score(raw):
    measured = rd.measure(raw, blind.configs)
    predictions = json.loads(ARCHIVE.with_name("blind_predictions.json").read_text())
    require(
        predictions == blind.predictions() and set(measured) == set(predictions), "prediction drift"
    )
    rows = {}
    for key, v in measured.items():
        pred = predictions[key]
        family = "gemm" if key.startswith("prefix") else "lds" if "D" in key else "other"
        rows[key] = dict(**v, family=family, predicted=pred, error=abs(pred / v["sclk"] - 1))
    summary = {}
    for group in ("all", "gemm", "lds", "other"):
        sub = [r for r in rows.values() if group == "all" or r["family"] == group]
        summary[group] = dict(
            total=len(sub),
            stable=sum(r["stable"] for r in sub),
            within2=sum(r["error"] <= 0.02 for r in sub),
            within5=sum(r["error"] <= 0.05 for r in sub),
            worst=max(r["error"] for r in sub),
        )
    ranking = {}
    for group in ("gemm", "lds"):
        totals = dict(correct=0, reversed=0, unresolved=0, unstable=0)
        for a, b in combinations([r for r in rows.values() if r["family"] == group], 2):
            if not (a["stable"] and b["stable"]):
                totals["unstable"] += 1
            elif any(max(a[k], b[k]) / min(a[k], b[k]) < 1.02 for k in ("sclk", "predicted")):
                totals["unresolved"] += 1
            elif (a["sclk"] - b["sclk"]) * (a["predicted"] - b["predicted"]) > 0:
                totals["correct"] += 1
            else:
                totals["reversed"] += 1
        ranking[group] = totals
    return dict(summary=summary, ranking=ranking, rows=rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive", type=Path, default=ARCHIVE)
    ap.add_argument("--collect", type=Path)
    a = ap.parse_args()
    if a.collect:
        raw = rd.collect(a.collect, blind.configs)
        score(raw)
        with lzma.open(a.archive, "xb") as f:
            f.write(json.dumps(raw, separators=(",", ":")).encode())
    if a.archive.resolve() == ARCHIVE.resolve():
        require(
            rd.sha(a.archive) == "2ac56b2f5a9e69d79906cf1507c940708abe855a9f50c37acbaeb748ad845ec1",
            "bad holdout evidence",
        )
    report = score(rd.read(a.archive))
    report["sha256"] = rd.sha(a.archive)
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
