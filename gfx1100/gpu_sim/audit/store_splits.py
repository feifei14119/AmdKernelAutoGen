"""Independent forecasts of write cohorts split by matrix instructions."""

from dataclasses import replace
import argparse
from pathlib import Path
from statistics import mean
import json
from hw_prob.gpu_sim_prob import mixed
from ..api import model_id
from ..isa import parse
from ..engine import simulate
from ..profile import load, digest, check


def forecast():
    p = load()
    rows = []
    for key, split in mixed.cases("store-splits"):
        source = ".Lwindow:\n" + "\n".join(mixed.body(key))
        code = [replace(x, pc=x.pc + 4) for x in parse(source, branches={".Lwindow": True})]
        r = simulate(p, code, cache="GL0", active_wgps=48)
        rows.append(
            dict(
                pattern=key,
                source=source,
                split=split,
                period=r["period"],
                converged=r["converged"],
            )
        )
    return dict(rows=rows, model=model_id(), profile=digest(p))


def replay(prediction, measured):
    check(measured["waves"] == 4, "wrong launch")
    result = {}
    for a, b in zip(prediction["rows"], measured["rows"], strict=True):
        check(
            all(a[k] == b[k] for k in ("pattern", "source", "split")) and b["pc"] % 128 == 4,
            "probe drift",
        )
        item = result.setdefault(a["split"], dict(total=0, unstable=0, errors=[]))
        item["total"] += 1
        if a["converged"] and b["stable"]:
            item["errors"].append(abs(a["period"] / b["sclk"] - 1))
        else:
            item["unstable"] += 1
    for item in result.values():
        errors = item.pop("errors")
        item.update(mape=mean(errors) if errors else None, maximum=max(errors, default=None))
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--compare", nargs=2, type=Path)
    args = cli.parse_args()
    print(
        json.dumps(
            replay(*(json.loads(p.read_text()) for p in args.compare))
            if args.compare
            else forecast()
        )
    )
