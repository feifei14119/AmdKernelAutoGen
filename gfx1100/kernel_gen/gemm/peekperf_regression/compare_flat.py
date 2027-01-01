"""Match actual offline selections to the frozen paired measurements by source and order."""

import argparse
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from asm_opt.core import read, require, save, sha, digest


def compare(root, delivery):
    report = read(root / "report.json")
    frozen = read(root / "freeze.json")
    summary = read(delivery / "summary.json")
    result = dict(frozen=sha(root / "freeze.json"), offline_seconds=summary["seconds"], panels=[])
    for panel, prior in zip(report["panels"], frozen["panels"], strict=True):
        symbol = panel["symbol"]
        exported = next(c["exported"] for c in summary["candidates"] if c["symbol"] == symbol)
        rows = panel["rows"]
        base = delivery / "candidates" / symbol
        schedules = read(base / "predictions.json")["rows"]
        for r, b, s in zip(rows, prior["rows"], schedules, strict=True):
            require(
                all(r[k] == v for k, v in b.items()) and r["id"] == s["id"] == digest(s["order"]),
                "different schedule",
            )
            src = base / s["source"]
            if s["stage"] == "asm":
                src = src.with_suffix(".flat.s")
            require(sha(src) == r["source"], "different source")
            verify = read(root / "measurement" / (r["id"] + ".verify.json"))
            require(
                verify[0]["co"] == r["co"]
                and verify[0]["base"] == rows[0]["co"]
                and len(verify) == 5
                and all(
                    x["verification"]["passed"] and x["verification"]["mode"] == "full"
                    for x in verify[1:]
                ),
                "verification missing",
            )
        selected = next(r for r in rows if r["id"] == exported["variant"])
        require(
            selected["source"] == sha(delivery / exported["file"]) == exported["sha256"],
            "export drift",
        )

        def ratio(row):
            return row["ratio"] if row["index"] else 1.0

        best = min(rows, key=ratio)
        r = rows[panel["pick"]]
        result["panels"].append(
            dict(
                slots=panel["slots"],
                symbol=symbol,
                count=len(rows),
                baseline_tflops=rows[0]["tflops"],
                selected=selected["index"],
                selected_tflops=selected["tflops"],
                selected_hash=selected["source"],
                selected_ratio=ratio(selected),
                selected_passes=selected["ratios"],
                measured_best=best["index"],
                best_ratio=ratio(best),
                regret=ratio(selected) / ratio(best) - 1,
                steady_pick=r["index"],
                steady_ratio=ratio(r),
                steady_regret=ratio(r) / ratio(best) - 1,
                noise=median(abs(v - 1) for v in rows[0]["ratios"]),
            )
        )
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("delivery", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    require(not args.output.exists(), "new output required")
    save(args.output, compare(args.root, args.delivery))
