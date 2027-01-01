"""Compare a newly costed Design with an immutable GEMM delivery, on CPU only."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from peekperf_regression import deliver
from asm_opt.core import read, require, sha
from contract import load_candidate, validate_plan
from gemm_pipeline import build_pipeline

from peekperf_regression import cost_gap


def compare(before, after, folder):
    folder = folder.absolute()
    receipt = deliver.verify(folder)
    plans = [read(p) for p in (before, after)]
    for p in plans:
        validate_plan(p)
    require(receipt["plan_sha256"] == sha(before), "delivery does not belong to old plan")
    order = plans[1]["validation_order"]
    rows = []
    for info in read(folder / "summary.json")["rows"]:
        key = info["symbol"]
        result = dict(symbol=key, adopted=info["level"], source_sha256=info["source_sha256"])
        rows.append(result)
        if key not in order:
            result["status"] = "not_selected"
            continue
        old, new = [load_candidate(plan, key) for plan in (before, after)]
        require(
            all(
                old[k] == new[k]
                for k in ("problem", "semantic_sha256", "launch_contract", "kernel_symbol")
            ),
            "incompatible semantics or ABI",
        )
        evidence = read(folder / "evidence" / (key + ".l2.json"))
        require(
            evidence["problem"] == new["problem"] == info["problem"], "different measured problem"
        )
        series = evidence["timings"]["series"]
        for tag, cand, plan in zip(("before", "after"), (old, new), plans, strict=True):
            pipe = build_pipeline(plan, cand["plan_sha256"], key)
            gap = cost_gap.analyze(SimpleNamespace(cand=cand, pipe=pipe), series, info)
            if tag == "before":
                require(gap == info["gap"], "original gap mismatch")
            result[tag] = dict(
                order=pipe["schedule"]["order"],
                native_us=cand["model"]["model_us"],
                dispatch_us=gap["dispatch_us"],
                points=gap["points"],
            )
        result["status"] = "recomputed"
    return dict(
        before=sha(before),
        after=sha(after),
        delivery=sha(folder / "manifest.json"),
        new_unmeasured=[k for k in order if k not in receipt["queue"]],
        rows=rows,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--result", type=Path, default=deliver.ROOT / "S5_isaOpt/out/hardware")
    args = parser.parse_args()
    print(
        json.dumps(
            compare(args.before, args.after, args.result),
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
    )
