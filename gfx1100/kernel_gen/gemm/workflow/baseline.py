"""Build and verify the same portable baseline for both Online and Offline."""

import shutil
import subprocess
import sys
from time import monotonic
from asm_opt.core import digest, read, require, save, sha, snapshot
from contract import validate_plan
import import_reports
from S3_asm import gpu_baseline
from gpu_sim.api import model_id, requests
from gpu_sim.profile import load
from workflow import clean
from S3_asm.generate import TEMPLATES, Unsupported, admit
from workflow.bundle import SCHEMA, alternatives, export, verify, wave_contract
from S3_asm.static_search import prepare


def design(plan, source, extra):
    if source:
        data = read(source)
        validate_plan(data)
        shutil.copyfile(source, plan)
        for i, sym in enumerate(data["validation_order"]):
            suffix = ("." + sym if i else "") + ".pipeline.json"
            shutil.copyfile(source.with_suffix(suffix), plan.with_suffix(suffix))
        import_reports.rebuild(source, plan, data)
    else:
        subprocess.run(
            [sys.executable, "-B", clean.ROOT / "S1_design/gemm_design.py", "--plan", plan, *extra],
            check=True,
        )
    data = read(plan)
    validate_plan(data)
    return data


def compile_sources(b, folder, rows):
    from asm_opt.harness import build, check_binary
    from asm_opt.bursts import check_hints, expanded_order

    name = b.cand["kernel_symbol"]
    out = folder / "build"
    out.mkdir()
    for row in rows:
        clauses = row["proof"].get("clauses", [])
        built = build(out / row["id"], (folder / row["source"]).read_text(), name,
                      expanded_order(row["order"], clauses))
        if row["parent"] is None:
            baseline = built
            flat = (folder / row["source"]).with_suffix(".flat.s")
            expanded = build(out / "flat", flat.read_text(), name, row["order"])
            check_binary(baseline, expanded, {})
        elif clauses:
            check_hints(baseline, built, clauses)
        else:
            fixes = {int(k): v for k, v in row["proof"].get("stronger_waits", {}).items()}
            check_binary(baseline, built, fixes)


def tool_hashes():
    files = {
        str(f.relative_to(clean.ROOT.parents[1])): sha(f)
        for src in (
            *TEMPLATES.values(),
            clean.ROOT / "asm_opt_plugin",
            clean.ROOT / "S4_preSchedule",
            clean.ROOT.parents[1] / "asm_opt",
            clean.ROOT.parents[1] / "ttrace_tools",
            clean.ROOT.parents[1] / "gpu_sim" / "fast",
            clean.ROOT / "S0_algorithm",
            clean.ROOT / "S1_design",
            clean.ROOT / "knowledge",
        )
        for f in src.rglob("*")
        if f.is_file()
        and (f.suffix in (".py", ".inc", ".in") or (src.name == "knowledge" and f.suffix in (".md", ".json")))
        and not set(f.relative_to(src).parts)
        & {"out", "test", "tests", "runs", "report", "plans", "selected"}
    }
    for name in ("bounds.py", "stream_bounds.py", "write_service.py", "profiles/write_service.json"):
        files["gpu_sim/" + name] = sha(clean.ROOT.parents[1] / "gpu_sim" / name)
    for tool in (
        "workflow.py", "common/preshuffle.inc",
        "workflow/clean.py",
        "workflow/replan.py", "workflow/baseline.py", "workflow/offline.py", "workflow/online.py",
        "workflow/handoff.py", "workflow/stage_outputs.py", "S5_isaOpt/offline.py",
        "S3_asm/gpu_baseline.py",
        "S2_hip/run.sh", "S2_hip/verify.cpp", "S3_asm/run.sh", "S3_asm/bench.py", "S3_asm/bench.cpp",
        "S3_asm/gap.py",
        "workflow/bundle.py", "S7_report/offline.py",
        "workflow/result_portal.py",
        "S3_asm/generate.py", "S3_asm/fragment.py", "S3_asm/fragment_isa.py", "S2_hip/fragment.py",
        "S3_asm/predict.py",
        "S3_asm/static_search.py",
        "S3_asm/annotations.py", "S3_asm/legacy.py", "S3_asm/lower.py", "S3_asm/product.py", "S3_asm/product_isa.py", "S2_hip/product.py",
        "S3_asm/inst_prefetch.py", "S3_asm/product_queue.py",
        "S2_hip/reference.py",
        "S3_asm/writeback.py", "S3_asm/wide_writeback.py", "S3_asm/legacy_writeback.py", "S3_asm/legacy_receipt.py",
        "S3_asm/sections.py", "S3_asm/product_source.py",
    ):
        files["kernel_gen/gemm/" + tool] = sha(clean.ROOT / tool)
    return files


def run(args, extra, checkpoint=None, state=None):
    started = monotonic()
    root = args.out.resolve()
    dest = clean.ROOT / "S5_isaOpt/out" / "offline" / "history"
    if root.is_relative_to(clean.ROOT):
        require(
            root != clean.ROOT
            and (
                (root.parent == dest)
                or (root.parent.parent == clean.ROOT / "S5_isaOpt/out/online" and root.name == "baseline" and args.until == "asm")
                or root.relative_to(clean.ROOT).parts[0]
                not in {
                    "report",
                    "result",
                    ".workflow",
                    "design",
                    "hip",
                    "asm",
                    "isa_opt",
                    "asm_opt_plugin",
                    "workflow", "peekperf_regression", "S0_algorithm", "S1_design",
                    "S2_hip", "S3_asm", "S4_preSchedule", "S5_isaOpt", "S6_bench", "S7_report",
                    "offline",
                }
            ),
            "protected workflow directory",
        )
    if args.parent:
        require(
            args.parent.resolve() == dest.parent or not root.is_relative_to(args.parent.resolve()),
            "output inside frozen parent",
        )
    ready = state and "inputs" in state
    if not ready:
        if state and root.exists():
            # Interrupted before the first committed Design checkpoint.
            clean.archive([root])
        root.mkdir(parents=True, exist_ok=False)
    print("Baseline" if getattr(args, "preflight", None) else "Offline", root, flush=True)
    plan = root / "design/plan.json"
    profile_file = root / "gpu_sim.json"
    if ready:
        require(snapshot(plan.parent) == state["inputs"], "offline Design checkpoint drift")
        data = read(plan)
        validate_plan(data)
    else:
        plan.parent.mkdir()
        data = design(plan, args.plan, extra)
    if ready:
        require(sha(profile_file) == state["profile"], "offline profile drift")
    elif args.sim_profile.is_file():
        shutil.copyfile(args.sim_profile, profile_file)
    else:
        save(profile_file, dict(device={}, missing=str(args.sim_profile)))
    try:
        profile = load(profile_file)
        gaps = requests(profile)
    except (ValueError, KeyError, TypeError) as exc:
        device = read(profile_file).get("device", {}) or {}
        gaps = requests(device)
        gaps.append(dict(probe="gpu_sim_prob", reason=str(exc)))
        profile = None
    preflight = getattr(args, "preflight", None)
    if preflight and not ready and not args.plan and not args.parent:
        data = preflight(plan, data, profile)
    save(
        root / "probe_requests.json",
        dict(simulator=gaps, design=data["automatic"]["missing_probes"]),
    )
    files = tool_hashes()
    frozen = dict(
        schema=SCHEMA,
        execution="offline",
        baseline_validation="inherited" if args.parent else "gpu-required",
        until=args.until,
        parent_manifest_sha256=sha(args.parent / "manifest.json") if args.parent else None,
        plan_sha256=sha(plan),
        design_args=extra,
        profile_sha256=sha(profile_file),
        profile_valid=profile is not None,
        model_id=model_id(),
        tools=files,
        seed=args.seed,
        search_limits=vars(args.limits),
        isa_limit=args.isa_limit,
        cache=args.cache,
        iterations=[8, 16],
        groups=1,
        waves=wave_contract(data),
        compile_requested=args.compile,
        ai=False,
    )
    if ready:
        require(
            digest(frozen) == state["frozen"] == digest(read(root / "frozen.json")),
            "offline code, model or inputs changed, start offline fresh",
        )
    else:
        save(root / "frozen.json", frozen)
        if state:
            state.update(
                inputs=snapshot(plan.parent),
                profile=sha(profile_file),
                frozen=digest(frozen),
                done={},
                design_seconds=monotonic() - started,
            )
            save(checkpoint, state)
    if not args.parent and not args.gpu:
        print("Design 已完成。HIP 和 ASM 须真机验证，等待 --gpu 继续。")
        print("执行 python3 -B workflow.py offline resume --gpu" if state else
              f"使用新目录并传 --gpu --plan {plan} 继续")
        raise SystemExit(2)
    summary = dict(
        kind="offline_proposal",
        until=args.until,
        gpu_verified=False,
        baseline_validation="gfx1100-full",
        objective="steady_coreloop",
        cache=args.cache,
        unit="sclk/K",
        assumptions=[
            "estimated PCs",
            "contiguous lanes",
            "conflict-free LDS",
            "one TG per WGP",
            "homogeneous wave paths",
            "unknown error bound",
        ],
        candidates=[],
        coverage=data["automatic"]["coverage"]["groups"],
        design_seconds=state["design_seconds"] if state else monotonic() - started,
    )
    items = []
    for row, symbol in zip(data["candidates"], data["validation_order"]):
        t = monotonic()
        folder = root / "candidates" / symbol
        if ready and symbol in state["done"]:
            completed = state["done"][symbol]
            require(snapshot(folder) == completed["sha"], f"offline candidate drift {symbol}")
            info = completed["info"]
            summary["candidates"].append(info)
            b = admit(plan, data, symbol)
            rows = read(folder / "predictions.json")["rows"]
            items.extend(dict(x, group=info["group"]) for x in alternatives(b, rows))
            print(symbol, "resumed", flush=True)
            continue
        if ready and folder.exists():
            clean.archive([folder])
        info = dict(
            symbol=symbol,
            problem=row["problem"],
            kernel_symbol=row["kernel_symbol"],
            compiled=False,
        )
        summary["candidates"].append(info)
        try:
            b = admit(plan, data, symbol)
            if not args.parent:
                require(args.gpu, "GPU validation required")
                gpu_baseline.validate(plan, b, folder)
            if args.until == "asm":
                require(not args.parent and not args.isa_limit, "unexpected ASM search budget")
                *_, initial = prepare(b, folder, profile, args.cache)
                save(folder / "predictions.json", dict(**initial, isa_limit_per_parent=0))
                rows = initial["rows"]
            else:
                from S5_isaOpt.offline import explore
                rows = explore(b, folder, profile, args.isa_limit, args.seed, args.cache, args.parent, args.limits)
            if args.compile:
                compile_sources(b, folder, rows)
                info["compiled"] = True
            group = "dual-path" if b.bk == 16 else "single-path"
            if data["constraints"]["mode"] != "peek-perf":
                group += "-" + digest(row["problem"])[:12]
            static = read(folder / "static.json")
            stages = {}
            for stage in ("asm",) if args.until == "asm" else ("asm", "isa_opt"):
                subset = [r["prediction"] for r in rows if r["stage"] == stage]
                scores = [x["sclk_per_k"] for x in subset if "sclk_per_k" in x]
                stages[stage] = dict(count=len(subset), best_sclk_per_k=min(scores, default=None))
            info.update(
                static_checked=True,
                verified_stages=list(gpu_baseline.STAGES),
                design_sclk_per_k=static["design_sclk_per_k"],
                stages=stages,
                status="generated",
                variants=len(rows),
                group=group,
                slots=b.slots,
                tile_k=b.bk,
                staged=b.pipe["staged"],
                block_mnk=b.pipe["block_mnk"],
                fragment_depths=b.pipe.get("fragment_depths") or {side: [b.pipe["fragment_sets"]] * size for side, size in zip("AB", b.pipe["wave_repeat_mn"])},
            )
            items.extend(dict(x, group=group) for x in alternatives(b, rows))
        except Unsupported as e:
            info.update(status="unsupported", reason=str(e))
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            info.update(status="failed", reason=str(e))
        info["seconds"] = monotonic() - t
        if state and info["status"] == "generated":
            state["done"][symbol] = dict(sha=snapshot(folder), info=info)
            save(checkpoint, state)
        print(symbol, info["status"], info.get("reason", info.get("variants")), flush=True)
    summary["seconds"] = summary["design_seconds"] + sum(x["seconds"] for x in summary["candidates"])
    summary["simulation_status"] = (
        "unranked"
        if not any(x["sclk_per_k"] is not None for x in items)
        else ("partial" if any(x["sclk_per_k"] is None for x in items) else "experimental")
    )
    summary["status"] = (
        "failed"
        if not items
        else "partial"
        if any(x["status"] != "generated" for x in summary["candidates"])
        else "complete"
    )
    if any(x["status"] == "failed" for x in summary["candidates"]):
        save(root / "summary.json", summary)
        raise ValueError(f"candidate failed, see {root / 'summary.json'}")
    export(root, summary, items)
    require(items, f"no usable source, see {root / 'summary.json'}")
    return verify(root)
