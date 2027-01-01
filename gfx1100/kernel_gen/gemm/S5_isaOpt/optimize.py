"""Read the one verified ASM baseline per Design entry."""

import argparse
import sys
import traceback
from pathlib import Path
from time import time_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT)]
from asm_opt.comparison import validate
from asm_opt.core import digest, event, guard, new, read, require, save, sha
from asm_opt.micro.profile import Profile
from asm_opt.micro.neighborhood import Limits
from asm_opt.micro import portfolio

from asm_opt_plugin.evaluator import build_host
from workflow.handoff import dependencies as frozen_inputs
from workflow.handoff import baselines
from S5_isaOpt.engine import Session
from workflow.experiment import generate

HERE = ROOT / "S5_isaOpt"
PROFILE = ROOT.parents[1] / "hw_prob/gpu_sim_prob/baseline"


def versions():
    files = [
        p
        for d in (ROOT.parents[1] / "ttrace_tools", ROOT.parents[1] / "asm_opt", ROOT / "asm_opt_plugin", ROOT / "S4_preSchedule", ROOT / "S3_asm", HERE)
        for p in d.rglob("*")
        if p.suffix in (".py", ".cpp", ".html") and not {"out", "runs", "test", "selected", "report", ".build"} & set(p.relative_to(d).parts)
    ]
    return {
        str(p): sha(p)
        for p in [
            *files,
            ROOT / "S1_design/pipeline_timing.js",
            ROOT / "workflow.py",
            *sorted((ROOT / "workflow").glob("*.py")),
            *sorted((ROOT / "workflow").glob("*.html")),
            ROOT / "S1_design/contract.py",
            ROOT / "S3_asm/bench.cpp",
            ROOT / "common/preshuffle.inc",
        ]
    }


def options():
    a = argparse.ArgumentParser()
    a.add_argument("plan", type=Path)
    a.add_argument("--candidate", nargs="+")
    a.add_argument("--out", type=Path)
    a.add_argument("--device", type=int, default=0)
    a.add_argument("--gpu", action="store_true")
    a.add_argument("--config", type=Path, default=HERE / "config/default.json")
    a.add_argument("--profile", type=Path, default=PROFILE)
    a.add_argument("--no-model", action="store_true")
    return a.parse_args()


def main():
    args = options()
    plan = args.plan.resolve()
    if args.gpu:
        from S5_isaOpt.online import run
        from S5_isaOpt.diagnostics.online_report import audit
        require(not args.candidate and not args.no_model and args.profile == PROFILE,
                "online uses the frozen queue and shared model")
        root = (args.out or ROOT / "S5_isaOpt/out/online" / str(time_ns()) / "search").resolve()
        require(not root.is_relative_to(ROOT) or root.is_relative_to(ROOT / "S5_isaOpt/out/online"),
                "online runs belong under S5_isaOpt/out/online")
        run(plan, root, args.config, args.device)
        audit(root)
        print(root)
        return
    rows = {v["symbol"]: v for v in baselines(plan)}
    queue = args.candidate or list(rows)
    require(set(queue) <= rows.keys() and len(set(queue)) == len(queue), "invalid parent queue")
    cfg = read(args.config)
    cfg["policy"]["max_confirmations"] = len(queue)*(1+7*cfg["scheduler"]["top_k"])
    limits = Limits.preset(cfg["search_mode"], **cfg["search_limits"])
    require(not limits.cpu_seconds and type(cfg.get("use_groups", True)) is bool,
            "expected deterministic search limits and boolean use_groups")
    validate(cfg["policy"])
    validate(cfg["policy"] | dict(confirm_pairs=cfg["screen_pairs"]))
    require(
        cfg["policy"]["max_confirmations"] >= 8 * len(queue)
        and cfg["wait_level"] in (0, 1, 2)
        and cfg["batches"]
        and all(
            type(x) == int and x > 0
            for x in [
                cfg["proposal_limit"],
                cfg["width"],
                cfg["repeats"],
                *cfg["batches"],
            ]
        )
        and cfg["width"] <= 64
        and cfg["proposal_limit"] <= 10000,
        "bad budget",
    )
    if cfg.get("scheduler"):
        portfolio.validate(cfg, len(queue))
    protected = [ROOT / "S3_asm", ROOT / "S2_hip", plan.parent]
    inputs = frozen_inputs(plan, queue)
    path = args.out or HERE / "runs" / sha(plan) / str(time_ns())
    require(
        not any(
            path.resolve().is_relative_to(p) for p in [*protected, HERE / "selected"]
        ),
        "protected inputs",
    )
    root = new(path)
    print(root, flush=True)
    with guard(inputs) as frozen:
        profile = None if args.no_model else str(args.profile.resolve())
        model = Profile(profile)
        job = dict(
            plan=str(plan),
            kernels=str(ROOT / "S3_asm/kernels"),
            queue=queue,
            input_schema=2,
            inputs=frozen,
            tools=versions(),
            device=args.device,
            gpu=args.gpu,
            config=cfg,
            profile=profile,
            model=model.info,
            baseline_sha256=digest(list(rows.values())),
            advisor=None,
        )
        save(root / "run.json", job)
        if args.gpu:
            save(root / "host.json", dict(sha256=sha(build_host(root))))
        errors = []
        results = []
        for key in queue:
            try:
                s = Session(root, job, model, rows[key])
                results.append(s.run())
            except Exception:
                errors.append(key)
                traceback.print_exc()
                event(root, "INVALID", symbol=key, error=traceback.format_exc())
        save(root / "summary.json", dict(results=results, failed=errors))
        generate(root, root)
        save(
            root / "evidence.json",
            {str(f.relative_to(root)): sha(f) for f in root.rglob("*") if f.is_file()},
        )
        require(not errors, "incomplete candidates: " + str(errors))


if __name__ == "__main__":
    main()
