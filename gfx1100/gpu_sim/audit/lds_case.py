"""Inspect one measured loop. ATT ticks and modeled shader clocks stay separate."""

import argparse
import json
from pathlib import Path

from . import lds_sync as audit
from ..engine import simulate
from ..isa import parse
from ..profile import check, load
from ..web import render
from hw_prob.gpu_sim_prob import lds_sync, mixed


def inspect(key, p):
    for archive, names in (
        (audit.ARCHIVE, lds_sync.ORIGINAL),
        (audit.CONFIRM, lds_sync.CONFIRM),
        (audit.VERIFY, lds_sync.VERIFY),
        (audit.RECHECK, lds_sync.RECHECK),
        (audit.BLIND, lds_sync.BLIND),
    ):
        if any(k == key for name in names for k, _ in mixed.cases(name)):
            break
    else:
        raise ValueError("unknown LDS sync window")
    report = audit.replay(p, archive, names)
    row, = (r for group in report["panels"].values() for r in group["rows"] if r["name"] == key)
    code = parse(".Lwindow:\n" + "\n".join(mixed.body(key)), branches={".Lwindow": True})
    sim = simulate(p, code, waves=4, cache="GL0", detail=True)
    check(sim["period"] == row["predicted"], "case replay mismatch")
    summary = dict(
        archive=archive.name, sha256=report["sha256"], unit="sclk/iteration",
        comparison=row, periods=sim["periods"], warnings=sim["warnings"],
        instructions=[inst.text for inst in code],
        wave0_last_iteration=[
            e for e in sim["events"] if not e["wave"] and e["iteration"] == len(sim["periods"])
        ],
    )
    return summary, sim


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pattern")
    parser.add_argument("--html", type=Path)
    args = parser.parse_args()
    summary, result = inspect(args.pattern, load())
    if args.html:
        with args.html.open("x") as f:
            f.write(render(result, tail=2))
    print(json.dumps(summary, indent=2))
