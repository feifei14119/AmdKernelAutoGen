"""Audit archived whole-kernel comparisons. New experiments use workflow.py online."""

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT)]
from asm_opt.core import digest, guard, read, require, sha
from asm_opt.micro.profile import Profile

from workflow.handoff import check_pins, dependencies
from workflow.handoff import check_files, baselines
from S5_isaOpt.audit import Replay, audit
from S5_isaOpt.replay import ablation


def experiment(root, job):
    profile = Profile(job["profile"])
    rows = {r["symbol"]: r for r in baselines(Path(job["plan"]))}
    results = []
    for key in job["queue"]:
        session = Replay(root, job, profile, rows[key], audit=True)
        session.prepare()
        selection = ablation(session.pool, session.result, job["config"])
        pool = {v["id"]: v for v in session.pool}
        union = sorted(selection["rules"].keys() | selection["configured"].keys())
        random.Random(job["config"]["seed"]).shuffle(union)
        session.record(session.dir / "allocation.json", dict(queue=union, selection=selection))
        session.build("asm")
        session.attempts["l1"] = session.attempts["asm"]
        measured = {}
        for i, variant in enumerate(union):
            duplicate = session.build(variant, pool[variant])
            if not duplicate:
                measured[variant] = session.pairs(variant, "l1", "screen", 30000 + i)["ratio"]
            else:
                measured[variant] = measured.get(duplicate)

        def rank(name):
            return sorted(
                [v for v in selection[name] if measured[v] is not None],
                key=lambda v: (-measured[v], v),
            )

        result = dict(
            symbol=key,
            overlap=selection["overlap"],
            ratios=measured,
            rules=rank("rules"),
            configured=rank("configured"),
            stage="screen_only",
        )
        print(
            key,
            "overlap",
            result["overlap"],
            [(k, result[k][0], measured[result[k][0]]) for k in ("configured", "rules")],
            flush=True,
        )
        session.record(session.dir / "result.json", result)
        results.append(result)
    return results


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path)
    cli.add_argument("--audit", type=Path, required=True)
    args = cli.parse_args()
    run = args.run.resolve()
    audit(run)
    job = read(run / "run.json")
    require(
        job["gpu"] and job["model"]["identity"] != "null", "need a model-guided parent experiment"
    )
    job.update(source_evidence=sha(run / "evidence.json"), stage="screen_only")
    inputs = dependencies(job["plan"], job["queue"])
    with guard(inputs):
        root = args.audit.resolve()
        check_files(root)
        saved = read(root / "run.json")
        check_pins(root, saved, saved["tools"])
        require(
            all(
                saved[k] == v
                for k, v in job.items()
                if k not in ("inputs", "tools", "input_schema")
            )
            and sha(root / "host") == read(root / "host.json")["sha256"],
            "changed ablation",
        )
        require(
            digest(experiment(root, job)) == digest(read(root / "summary.json")),
            "screen drift",
        )


if __name__ == "__main__":
    main()
