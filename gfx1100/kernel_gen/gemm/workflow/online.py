"""Automatic online workflow. One immutable job and one recoverable active pointer."""

import argparse
from pathlib import Path
from time import time_ns
from types import SimpleNamespace

from workflow import clean
from asm_opt.core import read, save, require, sha
from asm_opt.micro.neighborhood import Limits
from gpu_sim.profile import DEFAULT
from S5_isaOpt.online import ROOT, run, tools
from S5_isaOpt import source_guard
from S5_isaOpt.diagnostics.online_report import audit, publish, verify


def search_config(args, extra):
    """Use the full joint search for fresh peak portfolios only."""
    if args.isa_config:
        return args.isa_config
    mode = None
    for i, item in enumerate(extra):
        if item == "--mode" and i+1 < len(extra):
            mode = extra[i+1]
        elif item.startswith("--mode="):
            mode = item.partition("=")[2]
    peak = args.mode == "fresh" and mode == "peek-perf" and "--portfolio" in extra
    name = args.preset or ("online_joint" if peak else "default")
    return ROOT / "S5_isaOpt/config" / (name + ".json")


def main(argv):
    p = argparse.ArgumentParser(
        prog="workflow.py online", description=__doc__, allow_abbrev=False
    )
    p.add_argument(
        "mode",
        nargs="?",
        default="fresh",
        choices=["fresh", "resume", "optimize", "status", "verify", "report"],
    )
    p.add_argument("--from-asm", type=Path)
    p.add_argument("--gpu", action="store_true")
    p.add_argument("--plan", type=Path)
    p.add_argument(
        "--reference",
        type=Path,
        help="verified delivery to rebuild and challenge on the same ASM",
    )
    p.add_argument(
        "--history",
        type=Path,
        help="transfer only operator-independent mechanism hints",
    )
    p.add_argument(
        "--strategy", choices=["random", "legacy", "structural", "feedback", "full"]
    )
    p.add_argument("--symbols", nargs="+", help="external optimize experiments only")
    p.add_argument("--device", type=int, default=0)
    p.add_argument(
        "--preset",
        choices=[
            "smoke",
            "quick",
            "default",
            "standard",
            "deep",
            "peak_perf",
            "online_joint",
            "online_joint_trace",
            "research",
        ],
    )
    p.add_argument("--isa-config", type=Path)
    p.add_argument(
        "--out", type=Path, help="new external experiment directory, no publication"
    )
    p.add_argument("--dry-run", action="store_true")
    for key in ("max-seconds", "max-gpu", "max-fast", "max-rounds"):
        p.add_argument("--" + key, type=int)
    p.add_argument("--first-round-fast", type=int, help="cap fast evaluations per design in round zero")
    p.add_argument("--prefetch-workers", type=int, help="0 to 4 CPU workers for fixed first-round quotas")
    p.add_argument("--round-prefetch-workers", type=int, help="0 to 4 CPU workers within later sweeps")
    p.add_argument("--round-fast-cap", type=int, help="optional per-design fast cap after the first sweep")
    p.add_argument("--prefetch-seconds", type=int, help="discard late speculative CPU work")
    sep = argv.index("--") if "--" in argv else len(argv)
    args = p.parse_args(argv[:sep])
    extra = argv[sep + 1 :]
    if args.reference or args.history:
        require(args.mode == "optimize" and args.out,
                "historical transfer is restricted to external optimize experiments")
    home = ROOT / "S5_isaOpt/out/online"
    active = home / "active.json"
    with clean.locked():
        clean.check(home)
        if args.mode == "report":
            from workflow.stage_outputs import publish_report
            require(not args.out, "report requires the formal delivery")
            delivery = home.parent / "hardware"
            verify(delivery)
            publish_report(home / read(delivery / "manifest.json")["batch"], delivery)
            return 0
        if args.mode == "verify":
            print(
                "verified",
                verify(
                    (args.out / "delivery") if args.out else ROOT / "S5_isaOpt/out/hardware"
                )["winner"],
            )
            return 0
        if args.mode == "status":
            print(read(active) if active.exists() else "no online job")
            return 0
        if args.out:
            root = args.out.resolve()
            require(
                not root.is_relative_to(ROOT),
                "use default destination or external folder",
            )
        elif args.mode == "resume":
            root = home / read(active)["batch"]
            require(root.parent == home and root.name.isdecimal(), "invalid job")
        else:
            root = home / str(time_ns())
        if args.mode == "fresh" and not args.plan:
            from S1_design.fresh_design import fresh_options
            extra = fresh_options(extra)
        if args.dry_run:
            print("Online", root, "publish", not args.out)
            if args.mode == "fresh":
                if not args.out:
                    clean.fresh("online", preview=True)
                print("Design", args.plan or extra)
                print("ISA config", search_config(args, extra))
            return 0
        require(args.gpu, "online requires --gpu")
        if args.mode == "resume":
            require(
                not extra
                and not any(
                    [
                        args.plan,
                        args.reference,
                        args.history,
                        args.strategy,
                        args.symbols,
                        args.from_asm,
                        args.isa_config,
                        args.preset,
                        args.max_gpu,
                        args.max_seconds,
                        args.max_fast,
                        args.max_rounds,
                        args.first_round_fast is not None,
                        args.prefetch_workers is not None,
                        args.round_prefetch_workers is not None,
                        args.round_fast_cap is not None,
                        args.prefetch_seconds is not None,
                    ]
                ),
                "resume uses frozen options",
            )
            job = read(root / "job.json")
        else:
            require(not (args.preset and args.isa_config), "choose one config")
            require(
                not (extra and (args.plan or args.from_asm or args.mode == "optimize")),
                "conflicting inputs",
            )
            require(
                not args.from_asm or args.mode == "optimize", "use optimize --from-asm"
            )
            require(not (args.from_asm and args.plan), "duplicate inputs")
            require(
                not {x.split("=")[0] for x in extra}
                & {
                    "--plan",
                    "--json",
                    "--report",
                    "--log",
                    "--check-profile",
                    "--list-strategies",
                },
                "managed Design output",
            )
            require(
                args.device == 0 or args.mode == "optimize",
                "fresh baseline worker uses device 0",
            )
            cfg = search_config(args, extra)
            print("ISA config", cfg, flush=True)
            config = read(cfg)
            online = config.setdefault("online", {})
            require(
                not ({"references", "hints", "symbols"} & online.keys()),
                "use verified transfer options",
            )
            require(not (args.reference and args.history), "choose one evidence source")
            if args.strategy:
                online["strategy"] = args.strategy
            if args.symbols:
                require(
                    args.out and args.mode == "optimize",
                    "subset only allowed in external optimize",
                )
                online["symbols"] = args.symbols
            if args.reference or args.history:
                from S5_isaOpt.lineage import transfer

                require(
                    args.mode == "optimize", "fresh may not consume historical results"
                )
                online.update(
                    transfer(
                        args.reference or args.history, reference=bool(args.reference)
                    )
                )
                if args.symbols and args.reference:
                    online["references"] = {
                        k: v
                        for k, v in online["references"].items()
                        if k in args.symbols
                    }
            if args.max_rounds is not None:
                require(args.max_rounds > 0, "invalid rounds")
                online["adaptive_tail"] = False
                online["max_rounds"] = args.max_rounds
            opts = {
                k: v
                for k, v in vars(args).items()
                if k in ("max_gpu", "max_fast", "max_seconds", "first_round_fast",
                         "prefetch_workers", "prefetch_seconds",
                         "round_prefetch_workers", "round_fast_cap") and v is not None
            }
            if args.mode == "optimize":
                plan = (
                    args.plan
                    or (args.from_asm or ROOT / "S5_isaOpt/out/offline") / "design/plan.json"
                )
            else:
                plan = root / "baseline/design/plan.json"

        from S5_isaOpt import workpoint
        device = job["device"] if args.mode == "resume" else args.device

        def measure(target):
            frozen_tools = tools()
            source_guard.check()
            if args.mode != "resume":
                root.mkdir(parents=True)
                save(root / "config.json", config)
                job = dict(
                    mode=args.mode, tools=frozen_tools,
                    clock_lock=target, timing=workpoint.PROTOCOL if target else workpoint.SHORT_AUTO,
                    **({} if target else {"search_protocol": workpoint.SHORT_SEARCH}),
                    plan=str(plan.resolve()),
                    options=opts,
                    extra=extra,
                    device=args.device,
                    config=sha(root / "config.json"),
                    source=str(args.plan.resolve()) if args.plan else None,
                )
                save(root / "job.json", job)
                if not args.out:
                    save(active, dict(batch=root.name))
            else:
                job = read(root / "job.json")
            require(job.get("tools") == frozen_tools, "online source version changed")
            print("Online", root, flush=True)
            require(job["config"] == sha(root / "config.json"), "configuration changed")
            if not args.out:
                frozen = read(root / "config.json").get("online", {})
                require(not frozen.get("references") and not frozen.get("hints"),
                        "historical transfer cannot enter formal publication")
            selected_plan = Path(job["plan"])
            if job["mode"] == "fresh" and not (root / "baseline/manifest.json").exists():
                from workflow.baseline import run as baseline

                state = root / "baseline.json"
                args0 = SimpleNamespace(
                    out=root / "baseline",
                    parent=None,
                    until="asm",
                    gpu=True,
                    plan=Path(job["source"]) if job["source"] else None,
                    sim_profile=DEFAULT,
                    cache="DRAM",
                    isa_limit=0,
                    seed=21100,
                    compile=False,
                    limits=Limits.preset("smoke"),
                )
                from functools import partial
                from workflow.replan import preflight
                args0.preflight = partial(preflight, preset=root / "config.json", overrides=job["options"])
                baseline(
                    args0,
                    [] if job["source"] else job["extra"],
                    state,
                    read(state) if state.exists() else dict(mode="fresh"),
                )
            if not args.out and job["mode"] == "fresh":
                from workflow.stage_outputs import export
                export(root / "baseline")
            path = root / "search"
            source_guard.check()
            require(tools() == frozen_tools, "online tools changed during baseline")
            run(selected_plan, path, root / "config.json", job["device"], job["options"])

        source_guard.check()
        if args.mode == "fresh" and not args.out:
            inputs = {"plan": args.plan}
            clean.fresh("online", inputs=inputs)
            args.plan = inputs["plan"]
        log = workpoint.measure(device, root, measure, resume=args.mode == "resume")
        import shutil
        if log is not None:
            shutil.copyfile(log, root / "search" / ("lock-" + log.name))
        job = read(root / "job.json")
        plan = Path(job["plan"])
        path = root / "search"
        audit(path)
        source_guard.check()
        require(read(path / "checkpoint.json")["context"]["tools"] == job["tools"] == tools(),
                "online tools changed before publication")
        dest = publish(path, plan, external=bool(args.out))
        print("verified", verify(dest)["winner"], dest / "index.html")
        if not args.out and (root / "baseline/manifest.json").exists():
            from workflow.stage_outputs import publish_report
            publish_report(root, dest)
            # No archive data crosses into generation, scoring or measurement.
            job = read(root / "job.json")
            if (job["mode"] == "fresh" and not job.get("source")
                    and read(plan)["constraints"]["mode"] == "peek-perf"
                    and (ROOT / "peekperf_regression/records.py").is_file()):
                import subprocess
                import sys
                subprocess.run([sys.executable, "-B", "-m", "peekperf_regression", "--snapshot-only"],
                               cwd=ROOT, check=True)
        return 0
