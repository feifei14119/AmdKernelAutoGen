"""Run a serial, seed-balanced comparison. Never promote across experiments."""

import argparse
from pathlib import Path
from random import Random
from statistics import median
import subprocess
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1])]
from asm_opt.core import read, save, require
from S5_isaOpt.diagnostics.online_report import verify


def compare(root):
    jobs = read(root / "matrix.json")
    table = []
    for job in jobs:
        folder = root / job["name"]
        timing = read(folder / "elapsed.json")
        delivery = folder / "delivery"
        result = verify(delivery)
        rounds = [read(f) for f in sorted((delivery / "evidence").glob("round-*.json"))]
        cfg = read(delivery / "evidence/checkpoint.json")["context"]["config"]
        require(
            cfg["strategy"] == job["strategy"] and cfg["seed"] == job["seed"],
            "matrix changed",
        )
        for r in result["kernels"]:
            s = r["symbol"]
            f = read(delivery / "evidence" / (s + ".final.json"))
            trial = next(
                (i for i, x in enumerate(f["ids"][2:]) if x == r["winner"]), None
            )

            def ratios(k):
                if trial is None:
                    return []
                return [
                    p["trials"][trial][k]["ratio"]
                    for p in f["panels"]
                    if k in p["trials"][trial]
                ]

            sample = ratios("comparison")
            trials = [x for rec in rounds if rec["symbol"] == s for x in rec["rows"]]
            reference = cfg.get("references", {}).get(s, {}).get("id")
            confirmed = [x["id"] for x in trials if x["confirmed"]]
            table.append(
                dict(
                    **job,
                    symbol=s,
                    seconds=timing["seconds"],
                    tested=len(trials),
                    total_tested=result["tested"],
                    reference=reference,
                    confirmed=len(confirmed),
                    improved_reference=bool(ratios("vs_reference")),
                    first_screen_hit={
                        str(t): next(
                            (
                                i + 1
                                for i, x in enumerate(trials)
                                if x["gain"] > t and x["confirmed"]
                            ),
                            None,
                        )
                        for t in (0.01, 0.02)
                    },
                    search_seconds=sum(
                        rec["elapsed"] for rec in rounds if rec["symbol"] == s
                    ),
                    asm=r["baseline"],
                    final=r["rate"],
                    gain=median(sample) - 1 if sample else 0,
                    vs_reference=ratios("vs_reference"),
                    candidate=r["winner"],
                )
            )
    save(root / "comparison.json", table)
    return table


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--gpu", action="store_true")
    p.add_argument("--verify", action="store_true")
    p.add_argument("--from-asm", type=Path)
    p.add_argument("--reference", type=Path)
    p.add_argument("--seeds", type=int, nargs="+", default=[11, 29, 43])
    p.add_argument("--symbols", nargs="+")
    p.add_argument(
        "--strategies",
        nargs="+",
        choices=["random", "legacy", "structural", "feedback", "full"],
        default=["random", "legacy", "structural", "feedback", "full"],
    )
    p.add_argument("--max-seconds", type=int)
    p.add_argument("--per-design", type=int, default=32)
    p.add_argument(
        "--preset", choices=["smoke", "quick", "standard", "deep"], default="quick"
    )
    args = p.parse_args()
    root = args.out.resolve()
    if args.verify:
        print(len(compare(root)), "verified rows")
        return
    require(
        args.gpu and args.from_asm and not root.is_relative_to(ROOT),
        "use --gpu, a verified baseline and external root",
    )
    require(
        len(set(args.seeds)) == len(args.seeds)
        and len(set(args.strategies)) == len(args.strategies),
        "duplicate trial",
    )
    inputs = args.from_asm.resolve()
    symbols = args.symbols or read(inputs / "design/plan.json")["validation_order"]
    require(args.per_design >= 2, "budget too small")
    root.mkdir(parents=True)
    jobs = []
    for seed in args.seeds:
        order = args.strategies.copy()
        Random(seed).shuffle(order)
        for strategy in order:
            jobs.append(dict(name=f"{strategy}-{seed}", seed=seed, strategy=strategy))
    save(root / "matrix.json", jobs)
    for job in jobs:
        config = read(ROOT / "S5_isaOpt/config" / (args.preset + ".json"))
        cfg = config["online"]
        cfg.update(
            seed=job["seed"],
            strategy=job["strategy"],
            include_offline=False,
            max_gpu=args.per_design * len(symbols),
            att=False,
            equal_budget=True,
        )
        if args.max_seconds is not None:
            cfg["max_seconds"] = args.max_seconds
        first = (args.per_design + 1) // 2
        cfg["batches"] = [first, args.per_design - first]
        dest = root / job["name"]
        config_path = root / (job["name"] + ".json")
        save(config_path, config)
        cmd = [
            sys.executable,
            "-B",
            "workflow.py",
            "online",
            "optimize",
            "--gpu",
            "--out",
            dest,
            "--from-asm",
            inputs,
            "--isa-config",
            config_path,
            "--symbols",
            *symbols,
        ]
        if args.reference:
            cmd.extend(["--reference", args.reference.resolve()])
        start = monotonic()
        subprocess.run(cmd, check=True, cwd=ROOT)
        save(dest / "elapsed.json", dict(seconds=monotonic() - start))
    compare(root)


if __name__ == "__main__":
    main()
