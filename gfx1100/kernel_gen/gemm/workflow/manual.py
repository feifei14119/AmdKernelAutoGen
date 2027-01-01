#!/usr/bin/env python3
"""One GEMM run. A missing implementation is a named checkpoint for the author."""

import argparse
import subprocess
import sys
from pathlib import Path
from time import time_ns

from workflow import clean

ROOT = clean.ROOT
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT / "S1_design")]
from asm_opt.core import digest, read, require, save, sha, snapshot
from contract import load_candidate, validate_plan
from gemm_pipeline import build_pipeline

from workflow.handoff import dependencies
from S3_asm.lower import generate

STATE = ROOT / ".workflow/active.json"
STEPS = (
    "design",
    "hip",
    "hip_impl",
    "generate",
    "verify",
    "bench",
    "ttrace",
    "report",
    "impl",
    "asm",
    "isa_opt",
    "result",
)
MEASURE = ("hip", "generate", "verify", "bench", "ttrace", "isa_opt")


def execute(script, *args):
    subprocess.run(
        [sys.executable, "-B", str(ROOT / script), *map(str, args)], check=True, cwd=ROOT
    )


def design_files(plan):
    data = read(plan)
    validate_plan(data)
    files = [plan]
    for i, key in enumerate(data["validation_order"]):
        c = load_candidate(plan, key)
        require(Path(c["kernel_symbol"]).name == c["kernel_symbol"], "unexpected symbol")
        pipe = plan.with_suffix(("." + key if i else "") + ".pipeline.json")
        require(
            digest(read(pipe)) == digest(build_pipeline(data, sha(plan), key)),
            f"流水与计划不匹配 {pipe}",
        )
        files.append(pipe)
    return files


def stage_files(state, step):
    plan = Path(state["plan"])
    if step == "design":
        return design_files(plan)
    data = read(plan)
    if step == "result":
        return [
            ROOT / name
            for name in (
                "S5_isaOpt/out/hardware",
                "S5_isaOpt/diagnostics/online_report.py",
                "workflow/result_portal.py",
                "S5_isaOpt/diagnostics/final_report.py",
            )
        ]
    if step in ("generate", "asm"):
        return [ROOT / "S3_asm/kernels" / (r["kernel_symbol"] + suffix)
                for r in data["candidates"] if r["symbol"] in data["validation_order"]
                for suffix in (".s", ".flat.s")]
    if step == "isa_opt":
        folder = Path(state[step])
        if (folder / "checkpoint.json").is_file():
            return [folder]
        run = (ROOT / read(folder / "manifest.json")["run"]).resolve()
        require(run.is_relative_to((ROOT / "S5_isaOpt" / "runs").resolve()), "experiment outside runs")
        return [folder, run]
    folder = ROOT / "S3_asm/report" / sha(plan)
    files = []
    for i, key in enumerate(data["validation_order"]):
        d = folder / key
        name = data["candidates"][i]["kernel_symbol"]
        if step == "hip":
            files += [ROOT / "S2_hip" / (name + ".hip"), d / "hip.json"]
        if step == "hip_impl":
            files.append(ROOT / "S2_hip/report" / sha(plan) / key / "impl.md")
        if step == "verify":
            files += [ROOT / "S3_asm/kernels" / (name + ".s"), d / "verify.json", d / "verified.co",
                      ROOT / "S3_asm/kernels" / (name + ".flat.s"), d / "flat.json", d / "flat.co"]
        if step == "bench":
            files.append(d / "bench.json")
        if step == "ttrace":
            files += [d / "ttrace.json", d / "att"]
        if step == "report":
            files += [d / "gap.md", d / "gap.json"]
        if step == "impl":
            files.append(d / "impl.md")
    if step == "report":
        files.append(folder / "comparison.md")
    if step in ("hip", "verify"):
        files.append(ROOT / "common/preshuffle.inc")
    if step == "hip":
        files.extend([ROOT / "S2_hip/run.sh", ROOT / "S2_hip/verify.cpp"])
    if step == "verify":
        files.extend([ROOT / "S3_asm/run.sh", ROOT / "S3_asm/bench.py", ROOT / "S3_asm/bench.cpp"])
    if step == "report":
        files.append(ROOT / "S3_asm/gap.py")
    return files


def fingerprint(state, step):
    return digest(
        [
            (str(p), clean.formal_snapshot(p) if p == ROOT / "S5_isaOpt/out/hardware" else snapshot(p))
            for p in stage_files(state, step)
        ]
    )


def save_state(state):
    STATE.parent.mkdir(exist_ok=True)
    save(STATE, state)


def finish(state, step):
    state["done"][step] = fingerprint(state, step)
    state.pop("waiting", None)
    save_state(state)
    print("完成", step, flush=True)


def invalidate(state, step):
    for later in STEPS[STEPS.index(step) :]:
        state["done"].pop(later, None)
        state.pop(later, None)
    state.pop("waiting", None)
    # Keep the last verified delivery available until its replacement passes.
    save_state(state)


def resume(state):
    require(
        not ({"optL1", "optL2"} & set(state["done"]) or "l2_config" in state),
        "旧版调度检查点不能直接续跑。保留原始基线并使用 optimize --plan "
        + str(state.get("plan", "PLAN"))
        + " --gpu，原有指令配置请用 --isa-config 指定。",
    )
    if "design" not in state["done"]:
        plan = Path(state["plan"])
        if not plan.exists():
            require(not state.get("imported"), "计划导入中断，请从归档重新指定 --plan")
            plan.parent.mkdir(exist_ok=True, parents=True)
            execute("S1_design/gemm_design.py", *state["design_args"], "--plan", plan)
        execute("S3_asm/validate.py", plan, "--stage", "all", "--dry-run")
        finish(state, "design")
    for step in STEPS:
        if step not in state["done"]:
            continue
        try:
            same = fingerprint(state, step) == state["done"][step]
        except (OSError, ValueError, KeyError):
            same = False
        if same:
            continue
        require(step != "design", "冻结 plan 或流水变化，请显式开始新批次")
        require(step not in state["frozen"], f"只读上游已变化 {step}，请核对原批次")
        print("失效，重新执行", step)
        invalidate(state, step)
        break


def begin(args, extra):
    token = str(time_ns())
    state = dict(mode=args.mode, run=token, done={}, frozen=[], device=args.device)
    if args.isa_config:
        cfg = args.isa_config.resolve()
        state.update(isa_config=str(cfg), isa_config_sha=sha(cfg))
    if args.mode == "optimize":
        require(args.plan is not None, "optimize 需要 --plan")
        plan = args.plan.resolve()
        design_files(plan)
        state["plan"] = str(plan)
        data = read(plan)
        dependencies(plan, data["validation_order"])
        from asm_opt_plugin.baseline import Baseline

        for key in data["validation_order"]:
            Baseline(plan, key)
        from workflow.handoff import baselines
        baselines(plan)
        end = "asm"
        state["frozen"] = list(STEPS[: STEPS.index(end) + 1])
        for step in state["frozen"]:
            state["done"][step] = fingerprint(state, step)
        clean.archive([STATE.parent] if STATE.parent.exists() else [])
        save_state(state)
    else:
        # Preserve only the explicitly supplied design, never its previous kernels.
        supplied = {}
        if args.plan:
            src = args.plan.resolve()
            files = design_files(src)
            files.extend(
                p
                for p in src.parent.glob(src.stem + ".*")
                if p.name.endswith(
                    (
                        ".md",
                        ".html",
                        ".jsonl.gz",
                        ".candidates.json",
                        ".missing_probes.json",
                        ".probe_requests.json",
                    )
                )
                and p.is_file()
            )
            supplied = {p.name: p.read_bytes() for p in files}
        inputs = {"config": args.isa_config}
        archive = clean.fresh("manual", inputs=inputs)
        if inputs["config"]:
            state["isa_config"] = str(inputs["config"].resolve())
        plan = (
            ROOT / "S1_design/plans" / ("run." + token) / (args.plan.name if supplied else "peak.json")
        )
        state.update(
            plan=str(plan),
            archive=str(archive) if archive else None,
            design_args=extra,
            imported=bool(supplied),
        )
        save_state(state)
        plan.parent.mkdir(parents=True)
        if supplied:
            for name, content in supplied.items():
                (plan.parent / name).write_bytes(content)
        else:
            execute("S1_design/gemm_design.py", *extra, "--plan", plan)
        execute("S3_asm/validate.py", plan, "--stage", "all", "--dry-run")
        finish(state, "design")
    return state


def advance(state, args):
    plan = Path(state["plan"])
    print("plan", plan, flush=True)
    for step in STEPS[1 : STEPS.index(args.until) + 1]:
        if step in state["done"]:
            continue
        state["waiting"] = step
        save_state(state)
        if step in ("hip", "hip_impl", "verify", "impl"):
            todo = [
                p
                for p in stage_files(state, step)
                if p.suffix in (".hip", ".s", ".md")
                and (not p.is_file() or not p.read_bytes().strip())
            ]
            if todo:
                print("请按本阶段 AGENTS.md 编写以下文件，完成后执行 resume", *todo, sep="\n")
                return 2
        if step in MEASURE and not args.gpu:
            print("待实机执行", step, "，执行 resume --gpu 继续")
            return 2
        if step == "generate":
            generate(plan, ROOT / "S3_asm/kernels")
        elif step == "asm":
            from workflow.handoff import baselines
            baselines(plan)
        elif step in ("hip", "verify", "bench", "ttrace", "report"):
            execute(
                "S3_asm/validate.py",
                plan,
                "--stage",
                step,
                *(["--cache-check", "--rounds", 51] if step == "bench" else []),
            )
        elif step == "isa_opt":
            from S5_isaOpt.online import run
            cfg = Path(state.get("isa_config", ROOT / "S5_isaOpt/config/default.json"))
            if state.get("isa_config"):
                require(sha(cfg) == state["isa_config_sha"], "ISA configuration changed")
            folder = ROOT / "S5_isaOpt/out/online" / state["run"] / "search"
            run(plan, folder, cfg, state["device"])
            state[step] = str(folder)
        elif step == "result":
            from S5_isaOpt.diagnostics.online_report import publish
            dest = publish(Path(state["isa_opt"]), plan)
            print("统一交付", dest.parent / "index.html")
        finish(state, step)
    print("本次已完成", list(state["done"]), flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, epilog="GPU-verified baselines and offline ISA search: workflow.py offline --help"
    )
    parser.add_argument(
        "mode", nargs="?", choices=["fresh", "resume", "optimize", "status"], default="fresh"
    )
    parser.add_argument("--until", choices=[s for s in STEPS if s != "generate"], default="result")
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--isa-config", type=Path)
    parser.add_argument("--device", type=int, default=0, help="优化阶段使用的设备序号")
    parser.add_argument("--dry-run", action="store_true")
    argv = sys.argv[1:]
    sep = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:sep])
    extra = argv[sep + 1 :]
    require(not args.isa_config or args.mode in ("fresh", "optimize"), "ISA 配置需在任务开始时指定")
    require(args.device >= 0, "设备序号无效")
    require(not args.plan or args.mode in ("fresh", "optimize"), "resume 只能使用当前批次")
    require(not extra or (args.mode == "fresh" and not args.plan), "搜索参数只能传给新搜索")
    require(
        not any(
            x.split("=")[0] in ("--plan", "--json", "--report", "--check-profile", "--log")
            for x in extra
        ),
        "输出位置由流程管理",
    )
    if args.mode == "fresh" and not args.plan:
        from S1_design.fresh_design import fresh_options
        extra = fresh_options(extra)
    with clean.locked():
        if args.mode == "status" or args.dry_run:
            if args.mode == "fresh":
                clean.fresh("manual", preview=True)
                print("输入", args.plan or extra)
            elif args.mode == "optimize":
                print("只读基线", args.plan)
            else:
                print(STATE.read_text() if STATE.exists() else "无活动批次")
            return 0
        if args.mode == "resume":
            require(STATE.is_file(), "无活动批次，请使用 fresh 或 optimize --plan")
            state = read(STATE)
            resume(state)
        else:
            state = begin(args, extra)
        return advance(state, args)
