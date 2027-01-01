"""Offline jobs, checkpoints and publication."""

import argparse
import re
from pathlib import Path
from time import time_ns
from asm_opt.micro.neighborhood import Limits, PRESETS
from asm_opt.core import read, require, save, sha
from contract import validate_plan
import import_reports
from gpu_sim.api import model_id
from gpu_sim.profile import DEFAULT
from workflow import clean
from workflow.result_portal import write_versions
from workflow.bundle import SCHEMA, publish, verify
from workflow.baseline import run, tool_hashes
from S5_isaOpt.offline import replay


def versions(offline):
    """Compare the published snapshot to this checkout without changing the bundle."""
    frozen = read(offline / "frozen.json")
    current = tool_hashes()

    def subset(files, prefix):
        return {k: v for k, v in files.items() if k.startswith(prefix)}

    def comparison(saved, live):
        return "未知" if not saved else "一致" if saved == live else "已变化"

    previous = {re.sub(r"^(?:mlop|op)/gemm/", "kernel_gen/gemm/", k): v
                for k, v in frozen.get("tools", {}).items()}
    status = {
        "gpu_sim": comparison(frozen.get("model_id"), model_id()),
        "gpu_sim.fast": comparison(subset(previous, "gpu_sim/fast/"), subset(current, "gpu_sim/fast/")),
        "asm_opt": comparison(subset(previous, "asm_opt/"), subset(current, "asm_opt/")),
        "ttrace_tools": comparison(subset(previous, "ttrace_tools/"), subset(current, "ttrace_tools/")),
        "GEMM": comparison(subset(previous, "kernel_gen/gemm/"), subset(current, "kernel_gen/gemm/")),
    }
    write_versions(offline.parent, status)
    print("版本核对", " · ".join(f"{k} {v}" for k,v in status.items()))
    return status


def execute(args, extra, mode):
    offline = clean.ROOT / "S5_isaOpt/out/offline"
    history = offline / "history"
    checkpoint = history / ".active.json"
    managed = args.out is None and args.until == "isa_opt"
    state = None
    if managed:
        clean.check(offline)
        require(not (offline.parent / "manifest.json").exists(), "legacy result layout requires migration")
    if mode == "resume":
        require(checkpoint.is_file(), "no active offline run")
        state = read(checkpoint)
        require(re.fullmatch(r"isa_opt-[0-9]+", state["batch"]), "invalid offline batch")
        args.out = history / state["batch"]
        extra = state["extra"]
        args.plan = Path(state["plan"]) if state["plan"] else None
        args.parent = Path(state["parent"]) if state["parent"] else None
        args.sim_profile = Path(state["sim_profile"])
        args.cache, args.isa_limit = state["cache"], state["isa_limit"]
        args.limits = Limits(**state["search_limits"])
        args.seed, args.compile = state["seed"], state["compile"]
        require(not (args.parent and args.gpu), "offline optimization resumes without --gpu")
        mode = state["mode"]
    elif mode == "optimize":
        args.parent = args.parent or offline
    if args.out is None:
        args.out = history / (args.until + "-" + str(time_ns()))
    if args.dry_run:
        if managed and mode == "fresh" and not state:
            clean.fresh("offline", preview=True)
        print("Offline", args.out)
        if mode == "fresh" and not state:
            print("Design", args.plan or extra)
        return None
    if args.out.resolve().parent == history and args.until == "isa_opt" and not state:
        require(not checkpoint.exists() or (managed and mode == "fresh"),
                "unfinished offline run, use offline resume or fresh")
    if args.parent and not (state and "manifest" in state):
        previous = verify(args.parent)
        frozen = read(args.parent / "frozen.json")
        require(
            frozen["schema"] == SCHEMA and previous.get("until") == frozen.get("until")
            and (frozen["until"] == "asm" and frozen["isa_limit"] == 0
                 or mode == "optimize" and frozen["until"] == "isa_opt")
            and frozen["model_id"] == model_id(),
            "expected compatible offline ASM package",
        )
        args.plan = args.parent / "design/plan.json"
        require(sha(args.plan) == frozen["plan_sha256"], "ASM plan drift")
        require(
            (state or not args.sim_profile) and (not args.cache or args.cache == frozen["cache"]),
            "ISA must inherit the ASM profile and cache",
        )
        args.cache = frozen["cache"]
        args.sim_profile = args.parent / "gpu_sim.json"
    args.sim_profile = args.sim_profile or DEFAULT
    # A single explicit cache choice controls both stages where the two
    # models share a level. An explicit pair can still test mismatched scenarios.
    if not state and args.plan and not args.cache:
        plan = read(args.plan)
        if plan["constraints"]["mode"] == "peek-perf":
            args.cache = plan["profile"].get("cache_scenario", "dram").upper()
    if not state and not args.plan and ("peek-perf" in extra or "--mode=peek-perf" in extra):
        layer = next((x.split("=", 1)[1] if "=" in x else extra[i+1]
                      for i, x in enumerate(extra) if x.split("=")[0] == "--cache"
                      and ("=" in x or i+1 < len(extra))), None)
        if layer and layer in ("dram", "mall", "gl2"):
            args.cache = args.cache or layer.upper()
        elif args.cache in ("GL2", "MALL", "DRAM"):
            extra = [*extra, "--cache", args.cache.lower()]
        args.cache = args.cache or "DRAM"
    args.cache = args.cache or "GL2"
    if managed and not state:
        if mode == "fresh":
            if args.plan:
                args.plan = args.plan.resolve()
                data = read(args.plan)
                validate_plan(data)
                import_reports.inputs(args.plan, data)
                for i, symbol in enumerate(data["validation_order"]):
                    suffix = ("." + symbol if i else "") + ".pipeline.json"
                    require(args.plan.with_suffix(suffix).is_file(), "missing companion pipeline")
            args.sim_profile = args.sim_profile.resolve()
            inputs = {"plan": args.plan, "sim_profile": args.sim_profile}
            clean.fresh("offline", inputs=inputs)
            args.plan, args.sim_profile = inputs["plan"], inputs["sim_profile"]
        history.mkdir(parents=True, exist_ok=True)
        require(not args.out.exists(), "duplicate offline batch")
        state = dict(
            mode=mode,
            batch=args.out.name,
            extra=extra,
            plan=str(args.plan.resolve()) if args.plan else None,
            parent=str(args.parent.resolve()) if args.parent else None,
            sim_profile=str(args.sim_profile.resolve()),
            cache=args.cache,
            seed=args.seed,
            search_limits=vars(args.limits),
            isa_limit=args.isa_limit,
            compile=args.compile,
        )
        save(checkpoint, state)
    if state and "manifest" in state:
        require(sha(args.out / "manifest.json") == state["manifest"], "offline manifest drift")
        result = verify(args.out)
    else:
        result = run(args, extra, checkpoint, state)
        if state:
            state["manifest"] = sha(args.out / "manifest.json")
            save(checkpoint, state)
    if args.until == "isa_opt" and args.out.resolve().parent == history:
        from workflow.stage_outputs import export as export_stages
        export_stages(args.out.resolve())
        publish(args.out.resolve())
        versions(offline)
        print("统一入口", clean.ROOT / "S5_isaOpt/out/index.html")
    if state:
        checkpoint.unlink()
    return result


def main(argv):
    if argv == ["status"]:
        with clean.locked():
            offline = clean.ROOT / "S5_isaOpt/out/offline"
            clean.check(offline)
            if not (offline / "manifest.json").is_file():
                print("无已发布离线批次")
                return 0
            verify(offline)
            versions(offline)
            return 0
    parser = argparse.ArgumentParser(
        prog="workflow.py offline",
        description=__doc__,
        allow_abbrev=False,
        epilog=(
            "Default fresh archives S5_isaOpt/out/offline before a full managed run. "
            "Resume restores the active batch. Optimize reuses the published ASM baseline. "
            "Pass Design options after --. Default: --mode peek-perf --portfolio --synthesize --materialize-seeds"
        ),
    )
    mode = "fresh"
    explicit = argv and argv[0] in ("fresh", "resume", "optimize")
    if explicit:
        mode, argv = argv[0], argv[1:]
    parser.prog += " [fresh|resume|optimize|status]"
    parser.add_argument("--dry-run", action="store_true", help="preview without archiving or running")
    parser.add_argument("--until", choices=("asm", "isa_opt"), default="isa_opt")
    parser.add_argument("--gpu", action="store_true", help="run mandatory HIP and ASM correctness checks on gfx1100, keep ISA search offline")
    parser.add_argument("--entry", choices=("asm", "isa_opt"), help=argparse.SUPPRESS)
    parser.add_argument("--offline", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("input", nargs="?", type=Path, help=argparse.SUPPRESS)
    parser.add_argument(
        "--from-asm", dest="parent", type=Path, help="verified offline ASM proposal directory"
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--out", type=Path, help="new output directory")
    output.add_argument(
        "--verify", type=Path, help="check an existing offline bundle without running Design"
    )
    parser.add_argument(
        "--plan", type=Path, help="import frozen plan, pipelines and verified Design evidence"
    )
    parser.add_argument(
        "--replay", action="store_true", help="re-run proofs and gpu_sim during --verify"
    )
    parser.add_argument("--sim-profile", type=Path)
    parser.add_argument("--search-mode",choices=PRESETS,default="standard")
    parser.add_argument("--search-limits",type=Path)
    parser.add_argument("--isa-limit", type=int, default=16, help="distinct legal schedules per parent")
    parser.add_argument("--cache", choices=("GL0", "GL1", "GL2", "MALL", "DRAM"), default=None)
    parser.add_argument("--seed", type=int, default=21100)
    parser.add_argument(
        "--compile", action="store_true", help="add binary equivalence checks, never replaces GPU validation"
    )
    sep = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:sep])
    args.limits = Limits.preset(args.search_mode,**(read(args.search_limits) if args.search_limits else {}))
    require(not args.limits.cpu_seconds,"use count budgets for replayable workflow")
    extra = argv[sep + 1 :]
    if explicit:
        require(not args.entry and not args.verify, "mode cannot be combined with stage or verify")
        if mode == "resume":
            require(argv in ([], ["--dry-run"], ["--gpu"]), "resume uses the active offline configuration")
        if mode == "optimize":
            require(not args.plan and not extra and args.until == "isa_opt",
                    "optimize requires an existing offline baseline")
        if mode == "fresh":
            require(not args.parent, "fresh cannot extend a parent")
    elif args.parent or args.entry == "isa_opt":
        mode = "extend"
    if args.entry:
        require(
            args.input and not (args.plan or args.parent or extra or args.verify)
            and (args.entry == "asm" and args.gpu and not args.offline or args.entry == "isa_opt" and args.offline),
            "expected S3_asm/run.sh --gpu PLAN or S5_isaOpt/run.sh --offline VERIFIED_DIRECTORY",
        )
        args.until = args.entry
        if args.entry == "asm":
            args.plan = args.input
        else:
            args.parent = args.input
    else:
        require(not args.input and not args.offline, "unexpected input")
    require(not args.gpu or not (args.verify or args.parent or mode == "optimize"),
            "--gpu only validates new HIP/ASM baselines")
    if args.verify:
        require(not args.parent and not args.dry_run, "cannot verify and extend or preview simultaneously")
        require(not extra and not args.plan and not args.compile, "verify takes only a bundle")
        result = verify(args.verify)
        if args.replay:
            replay(args.verify, result)
    else:
        require(not args.replay, "--replay requires --verify")
        require(
            args.isa_limit > 0 and not (args.plan and extra),
            "invalid limit or conflicting design input",
        )
        require(
            not args.parent or (args.until == "isa_opt" and not args.plan and not extra),
            "ISA parent takes the place of a new Design",
        )
        if args.until == "asm":
            args.isa_limit = 0
        keys = {x.split("=")[0] for x in extra}
        require(
            not keys
            & {
                "--plan",
                "--json",
                "--report",
                "--log",
                "--check-profile",
                "--list-strategies",
                "--help",
                "-h",
            },
            "Design output managed by offline",
        )
        if mode == "fresh" and not args.plan:
            from S1_design.fresh_design import fresh_options
            extra = fresh_options(extra)
        with clean.locked():
            result = execute(args, extra, mode)
            if result is None:
                return 0
    print(result["status"], result["variants"], "variants, HIP/ASM GPU verified, ISA search simulated")
    for pick in result["recommendations"]:
        if pick["group"] == result["default_group"]:
            print("Default", (args.verify or args.out).resolve() / (pick["label"] + ".s"))
        print(
            (args.verify or args.out).resolve() / pick["file"],
            pick["stage"],
            pick["sclk_per_k"],
            "simulated sclk/K", pick.get("flop_per_sclk"), "FLOP/sclk",
        )
    return 0 if result["status"] == "complete" else 2
