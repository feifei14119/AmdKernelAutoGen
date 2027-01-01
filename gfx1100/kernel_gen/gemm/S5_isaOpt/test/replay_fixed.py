"""Post-freeze diagnostic. Rebuild prior edits with the current proof engine.

Never called by optimization. This process has no measurement, selection or
publication path. It checks expressibility, not discovery within a budget.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from asm_opt.core import digest, read, require
from asm_opt.test.lineage_audit import inspect
from asm_opt_plugin.online_space import Space
from gpu_sim.profile import load
from S5_isaOpt.online import configuration


def replay(space, base, rows):
    require(digest(space.program.source.encode()) == base["source_sha256"],
            "different original Flat ISA")
    proven = Counter()
    for key, row in rows.items():
        # Only the recorded edit and permutation enter proof replay.
        child, receipt = space.prove(dict(order=row["order"], family=row["family"]))
        require(digest(child.source.encode()) == row["source_sha256"],
                f"source drift for {key}")
        require(digest(receipt) == digest(row["proof"]), f"proof drift for {key}")
        proven[row["round"]] += 1
    return dict(source=base["source_sha256"], count=sum(proven.values()), by_round=proven)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="completed full run containing baseline and search")
    parser.add_argument("symbol")
    args = parser.parse_args()
    run, symbol = args.run.resolve(), args.symbol
    baseline = run / "baseline"
    plan = baseline / "design/plan.json"
    base, rows, _ = inspect(run / "search", symbol)
    require(symbol in read(plan)["validation_order"] and Path(symbol).name == symbol,
            "unadmitted baseline")
    cfg = configuration(run / "config.json", 1)
    require(not cfg.get("references") and not cfg.get("hints") and not cfg.get("include_offline", True),
            "requires clean inputs")
    space = Space(plan, read(plan), baseline / "candidates" / symbol, symbol, load(), cfg)
    print(json.dumps(replay(space, base, rows), indent=2))


if __name__ == "__main__":
    main()
