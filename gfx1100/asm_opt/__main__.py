import argparse
import sys
from pathlib import Path

from . import experiment, report
from .core import canonical, guard, new, save
from .isa import TARGETS
from ttrace_tools import decode


def main():
    parser = argparse.ArgumentParser("asm_opt")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("schedule", "schedule-replay"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--input", type=Path, required=True)
        cmd.add_argument("--out", type=Path, required=True)
    opt = commands.add_parser("optimize")
    opt.add_argument("--input", type=Path, required=True)
    opt.add_argument("--out", type=Path, required=True)
    opt.add_argument("--target", choices=["gfx1100"], default="gfx1100")
    opt.add_argument("--mode", choices=["offline"], default="offline")
    opt.add_argument("--plugin", default="generic")
    opt.add_argument(
        "--profile",
        type=Path,
        default=None,
        help="optional archived ATT diagnostics directory",
    )
    opt.add_argument("--waves", type=int, default=4)
    opt.add_argument("--groups", type=int, default=1)
    opt.add_argument("--cache", default="GL2")
    opt.add_argument("--width", type=int, default=12)
    opt.add_argument("--budget", type=int, default=256)
    opt.add_argument("--random-seed", type=int, default=1100)
    for name in (
        "analyze",
        "inspect",
        "tune",
        "replay",
        "evaluate",
        "batch",
        "confirm",
        "report",
        "trace",
    ):
        cmd = commands.add_parser(name)
        if name not in ("evaluate", "batch", "confirm"):
            cmd.add_argument("--out", required=True, type=Path)
            cmd.add_argument("--offline", action="store_true", help="offline by default")
        if name == "trace":
            cmd.add_argument("--input", required=True, type=Path)
        elif name in ("analyze", "inspect", "tune"):
            cmd.add_argument("--target", choices=TARGETS, default="gfx1100")
            cmd.add_argument("--plugin", default="generic")
            cmd.add_argument("--seed", type=Path)
            cmd.add_argument("--symbol")
            cmd.add_argument("--protect", nargs="+", type=Path)
            cmd.add_argument("--model", type=Path)
            cmd.add_argument("--advisor", type=Path)
            cmd.add_argument("--level", choices=["L1", "L2"], default="L2")
            cmd.add_argument("--width", type=int, default=3)
            cmd.add_argument("--budget", type=int, default=6)
            cmd.add_argument("--random-seed", type=int, default=1100)
            cmd.add_argument("--proposal-limit", type=int, default=256)
            cmd.add_argument("--region", type=int)
            cmd.add_argument("--allow-redundant-vm-wait", action="store_true")
            cmd.add_argument("--parent-run", type=Path)
            cmd.add_argument("--parent-variant")
            cmd.add_argument("--plan", type=Path)
            cmd.add_argument("--candidate")
            cmd.add_argument("--baseline", type=Path)
        else:
            cmd.add_argument("--run", type=Path, required=True)
            if name not in ("report", "batch"):
                cmd.add_argument("--variant", required=True)
            if name in ("evaluate", "batch", "confirm"):
                cmd.add_argument("--device", type=int, default=0)
                cmd.add_argument("--evaluator", type=Path)
                cmd.add_argument("--elements", type=int, required=name == "confirm")
                cmd.add_argument("--repeats", type=int, default=512)
            if name in ("evaluate", "batch"):
                cmd.add_argument("--compile-only", action="store_true")
                cmd.add_argument("--rounds", type=int, default=0)
                cmd.add_argument("--trace", action="store_true")
            if name == "confirm":
                cmd.add_argument("--policy", type=Path, required=True)
                cmd.add_argument("--reference", required=True)
                cmd.add_argument("--attempt", required=True)
    args = parser.parse_args()
    if args.command in ("schedule", "schedule-replay"):
        from .schedule import run
        return run(args.input, args.out, args.command == "schedule-replay")
    if args.command == "optimize":
        from .micro.offline import optimize

        return optimize(args)
    if args.command in ("inspect", "analyze", "tune"):
        if args.parent_run:
            if not args.parent_variant:
                parser.error("--parent-variant required")
            if not args.seed:
                args.seed = args.parent_run / "candidates" / args.parent_variant / "kernel.s"
        elif not args.seed:
            parser.error("--seed required")
        return experiment.start(args)
    if args.command == "trace":
        result = decode(args.input)
        save(new(args.out) / "trace.json", result)
        return {"complete": result["complete"], "rejected": result["rejected"]}
    if args.command == "report":
        return report.report(args)
    inputs = experiment.manifest(args.run)["inputs"]
    with guard(inputs):
        return getattr(experiment, args.command)(args)


if __name__ == "__main__":
    try:
        print(canonical(main()))
    except (ValueError, OSError, TypeError, KeyError, IndexError) as exc:
        sys.exit("asm_opt: " + str(exc))
