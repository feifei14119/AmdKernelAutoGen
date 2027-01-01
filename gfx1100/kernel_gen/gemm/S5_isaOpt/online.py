"""Optimize and confirm the core before scheduling its output suffix."""

import fcntl
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic

from asm_opt.core import digest, read, require, save, sha
from asm_opt import confirmation, online as engine, online_policy
from asm_opt.online import budget_elapsed, optimize
from asm_opt_plugin.core_worker import Clock, Regression, compile_hosts, OversizedWindow
from gpu_sim.profile import load
from gpu_sim.api import model_id
from asm_opt.micro import composite
from asm_opt.preschedule import warm_start
from . import source_guard, workpoint, wmma, stages
from asm_opt_plugin.online_space import Space
from S5_isaOpt.measure_core import ROOT
from workflow.bundle import verify as verify_bundle
from S5_isaOpt import prefetch, trace_policy


def configuration(preset, count, overrides=None):
    cfg = online_policy.configuration(
        read(preset), count, overrides, edits=composite.OPTIONS, primary="core_sclk",
    )
    cfg["store_graph"] = True
    cfg["protocol"] = workpoint.PROTOCOL
    cfg["dispatch_guard"] = "hip-event-envelope-v1"
    trace_policy.validate(cfg)
    prefetch.validate(cfg)
    return cfg


def archive_log(tmp, out):
    """Keep failed dispatch evidence when a checkpoint is resumed."""
    source = tmp / "worker.log"
    if not source.exists():
        return
    current = out / source.name
    if current.exists():
        current.rename(out / f"worker.interrupted-{os.getpid()}-{monotonic()}.log")
    shutil.copyfile(source, current)


def measure(clock, rows, seed, reps, blocks, folder=None):
    return confirmation.measure(clock, rows, seed, reps, blocks, folder,
                                invalid_window=OversizedWindow)


def rate(row, period):
    return 2 * row["m"] * row["n"] * row["k"] * row["clock"] / period / 1e6


def admissible(incumbent, trial):
    return workpoint.comparable(incumbent, trial) and (
        "point" not in incumbent[0] or
        median(a["point"]["outer_ns"] / b["point"]["outer_ns"]
               for a, b in zip(incumbent, trial, strict=True)) > 1
    )


def advances(rows, incumbent, epsilon):
    return engine.advances(rows, incumbent, epsilon, admissible)


def evaluate(space, history, n, rnd, fast, ctx, prepared=None):
    folder, clock, regression, built, executor = ctx
    evaluator = engine.Evaluator(
        build=lambda rows: executor.map(lambda row: space.build(folder, row, built), rows),
        validate=lambda row: regression.verify(folder / (row["id"] + ".co")),
        measure=lambda *args: measure(clock, *args),
        rate=rate,
        admissible=admissible,
    )
    return engine.evaluate(
        space, history, n, rnd, fast, evaluator, prefetch.seed(space.cfg, rnd), prepared
    )


def decide(rows, samples, cfg):
    return confirmation.decide(rows, samples, cfg, workpoint)


def finalize(space, hist, ctx, out):
    folder, clock, regression, _, _ = ctx
    rows, panels, pilot = confirmation.panels(
        space.base, hist, space.cfg, out, lambda *args: measure(clock, *args),
        lambda row: regression.verify(folder / (row["id"] + ".co")), workpoint,
    )
    return dict(selection(rows, panels), pilot=pilot)


def selection(rows, panels):
    winner, period, original = confirmation.select(rows, panels, workpoint)
    x = rows[winner]
    perf = rate(x, period)
    return dict(
        symbol=x["symbol"],
        **({"waves": x["waves"]} if "waves" in x else {}),
        winner=x["id"],
        stage="isa_opt" if winner else "asm",
        rate=perf,
        cycles=period,
        design=x["design"],
        design_percent=100 * perf / x["design"],
        peak_percent=wmma.peak_percent(x, period),
        baseline=rate(x, original),
        ids=[x["id"] for x in rows],
        panels=panels,
        **workpoint.describe(x, panels, winner),
    )


def inputs(plan, device):
    data = read(plan)
    bundle = plan.parent.parent
    queue = data["validation_order"]
    if plan == bundle / "design/plan.json" and (bundle / "manifest.json").exists():
        summary = verify_bundle(bundle)
        require(
            all(c["status"] == "generated" for c in summary["candidates"]),
            "incomplete baseline bundle",
        )
        folders = {s: bundle / "candidates" / s for s in queue}
        origin = sha(bundle / "manifest.json")
    else:
        from workflow.handoff import baselines
        from asm_opt_plugin.baseline import Baseline

        require([r["symbol"] for r in baselines(plan)] == queue, "baseline coverage")
        for s in queue:
            Baseline(plan, s)
        folders = dict.fromkeys(queue, ROOT)
        origin = digest(
            [
                sha(p)
                for s in queue
                for p in sorted((ROOT / "S3_asm/report" / sha(plan) / s).glob("*.json"))
            ]
        )
    require(
        data["profile"]["cache_scenario"].lower() == "dram",
        "online requires DRAM design",
    )
    return (
        data,
        folders,
        dict(
            plan=sha(plan),
            dep_mode=2,
            origin=origin,
            model=model_id(),
            device=device,
            tools=tools(),
            queue=queue,
        ),
    )


def tools():
    from S5_isaOpt.optimize import versions

    from workflow.baseline import tool_hashes

    return digest([versions(), tool_hashes()])


class _RegressionHost:
    """One live device reference, independent of the CPU space cache."""

    def __init__(self, workers, tmp, out, device):
        self.active = workers.enter_context(ExitStack())
        self.tmp, self.out, self.device = tmp, out, device
        self.symbol = self.regression = None

    def acquire(self, symbol, space):
        if self.symbol == symbol:
            return self.regression
        # Closing the previous reference before creating the next prevents
        # idle HIP contexts and their input allocations accumulating by round.
        self.symbol = self.regression = None
        self.active.close()
        with ExitStack() as opening:
            co = self.tmp / (space.base["id"] + ".co")
            reg = Regression(opening, self.tmp, space.mapped, co, self.device)
            receipt = self.out / (symbol + ".regression.json")
            if receipt.exists():
                require(read(receipt) == reg.receipt, "changed device or reference")
            else:
                save(receipt, reg.receipt)
            self.active.enter_context(opening.pop_all())
        self.symbol, self.regression = symbol, reg
        return reg


def run(plan, out, preset, device=0, overrides=None):
    from clock_control.lease import current, guarded
    if current() is None and not workpoint.auto_requested():
        log = guarded(device, out, lambda _: run(plan, out, preset, device, overrides))
        shutil.copyfile(log, out / ("lock-" + log.name))
        return read(out / "summary.json")
    plan = plan.resolve()
    data, folders, context = inputs(plan, device)
    if current() is not None:
        context["clock_lock"] = current()
    keys = data["validation_order"]
    subset = read(preset).get("online", {}).get("symbols")
    if subset is not None:
        require(
            subset and len(set(subset)) == len(subset) and set(subset) <= set(keys),
            "invalid experimental subset",
        )
        keys = context["queue"] = subset
    cfg = configuration(preset, len(keys), overrides)
    if current() is None:
        cfg["protocol"] = workpoint.SHORT_AUTO
        cfg["search_protocol"] = workpoint.SHORT_SEARCH
        cfg["feedback_protocol"] = workpoint.FEEDBACK
        selected = set(keys)
        if len({c["frozen_ir"]["waves_per_tg"] for c in data["candidates"] if c["symbol"] in selected}) > 1:
            cfg["clock_band"] = workpoint.MIXED_BAND
    require(set(cfg["references"]) <= set(keys), "reference does not match this queue")
    out.mkdir(parents=True, exist_ok=True)
    state = out / "checkpoint.json"
    # Historical imports retain their original baseline and replay protocol.
    if data.get("knowledge_manifest"):
        cfg["store_protocol"] = stages.PROTOCOL
    else:
        cfg.pop("store_graph", None)
    context.update(config=cfg, source_guard=source_guard.VERSION)
    if state.exists():
        job = read(state)
        require(job["context"] == context, "changed online inputs, tools or policy")
    else:
        require(not list(out.iterdir()), "nonempty online run")
        job = dict(context=context, steps={}, elapsed=0)
        save(state, job)
    records = []
    for key, h in job["steps"].items():
        require(
            Path(key).name == key and sha(out / key) == h, "checkpoint evidence changed"
        )
        if key.startswith("round"):
            records.append(read(out / key))
    records.sort(key=lambda r: r["sequence"])
    for rec in records:
        workpoint.verify_search(rec, cfg)
    prefetch.audit(context, records)

    if (out / "summary.json").is_file():
        from S5_isaOpt.diagnostics.online_report import audit

        return audit(out, raw=True)[0]

    def checkpoint(name, result, t):
        source_guard.check()
        if name.startswith("round-"):
            workpoint.verify_search(result, cfg)
            result["stage_seconds"] = monotonic() - t
        save(out / name, result)
        job["steps"][name] = sha(out / name)
        job["elapsed"] += monotonic() - t
        if (cfg.get("time_scope") == "feedback" and name.startswith("round-")
                and result["round"] == 0):
            # Persist atomically with the final first-pass receipt, also on resume.
            job["feedback_start"] = job["elapsed"]
        save(state, job)

    with ExitStack() as stack:
        lock = stack.enter_context(open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a"))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        workers = stack.enter_context(ExitStack())
        tmp = Path(workers.enter_context(TemporaryDirectory()))
        workers.callback(archive_log, tmp, out)
        compile_hosts(tmp)
        worker = Clock(workers, tmp, device)
        executor = stack.enter_context(ThreadPoolExecutor(max_workers=cfg["workers"]))
        model = load()
        spaces = {}
        reference = _RegressionHost(workers, tmp, out, device)

        def ready(s):
            source_guard.check()
            if s not in spaces:
                # Keep the existing CPU cache and its eviction order.
                if len(spaces) >= 3:
                    spaces.pop(next(iter(spaces)))
                sp = Space(plan, data, folders[s], s, model, cfg)
                spaces[s] = sp, sp.build(tmp, sp.base)
            sp, original = spaces[s]
            reg = reference.acquire(s, sp)
            return sp, (tmp, worker, reg, original, executor)

        ahead = prefetch.FirstRound(tmp, plan, folders, context)
        workers.callback(ahead.close)
        later = prefetch.LaterRounds(tmp, plan, folders, context)
        workers.callback(later.close)

        def run_round(task):
            task = workpoint.feedback_task(cfg, records, task)
            s, hist, rnd, n, fast = task
            print("online", s, "round", rnd, "budget", n, flush=True)
            if rnd == 0:
                ahead.fill(records, s)
            else:
                ahead.close()
                later.fill(records, task)
            sp, ctx = ready(s)
            prepared, status = None, "serial"
            if rnd == 0 and not hist and ahead.limit:
                prepared, status = ahead.take(sp, n, fast)
                ahead.fill(records, s)
            for r in hist:
                if r["confirmed"] and not (tmp / (r["id"] + ".co")).exists():
                    rebuild(sp, ctx, r)
            fresh = None
            if cfg.get("trace_policy"):
                fresh = trace_policy.guide(sp, ctx, plan, out, device, hist, records, rnd)
            if rnd and later.limit:
                prepared, status = later.take(sp, n, fast, rnd, hist)
                later.fill(records, task)
            source_guard.check()
            result = evaluate(sp, hist, n, rnd, fast, ctx, prepared)
            if fresh:
                result["stats"]["capture"] = fresh
            if cfg.get("round_prefetch_workers" if rnd else "prefetch_workers"):
                result["stats"]["prefetch"] = dict(
                    status=status, ticket=prefetch.task_key(
                        context, task, result["stats"].get("trace", {}).get("receipt")),
                    effort=prepared[2] if prepared else 0,
                )
            return result

        from S4_preSchedule import stage
        def elapsed():
            return budget_elapsed(cfg, job)

        if stages.FREEZE in job["steps"]:
            # A resumed writeback run cannot spend unused budget on a different core.
            stop = read(out / stages.FREEZE)["stop"]
        else:
            stage.run(cfg, keys, records, elapsed, evaluate, checkpoint, ready, out, ahead, context)
            stop = optimize(cfg, keys, records, elapsed, run_round, checkpoint)
        ahead.close()
        later.close()
        finals = []
        for s in keys:
            t = monotonic()
            name = s + ".final.json"
            hist = workpoint.final_history(cfg, records, s)
            path = out / s
            if name not in job["steps"]:
                sp, ctx = ready(s)
                for r in hist:
                    if r["confirmed"] and not (tmp / (r["id"] + ".co")).exists():
                        rebuild(sp, ctx, r)
                if path.exists():
                    path.rename(
                        out
                        / (
                            s
                            + ".interrupted-"
                            + str(os.getpid())
                            + "-"
                            + str(monotonic())
                        )
                    )
                path.mkdir()
                print("confirm", s, flush=True)
                # Isolate each confirmation from search and preceding designs.
                # Never retry a fault, replace a row, or splice partial panels.
                worker.worker.close()
                with ExitStack() as panel:
                    fresh_clock = Clock(panel, tmp, device)
                    final = finalize(sp, hist, (tmp, fresh_clock, *ctx[2:]), path)
                for k in set(final["ids"]):
                    for ext in ("s", "co"):
                        shutil.copyfile(tmp / (k + "." + ext), path / (k + "." + ext))
                checkpoint(name, final, t)
            final = read(out / name)
            finals.append(final)
        best = workpoint.best_of(finals, cfg.get("clock_band"))
        from . import store_selection
        store = None
        if cfg.get("store_graph"):
            stages.freeze(out, job, best, stop, checkpoint)
            if stages.WRITEBACK not in job["steps"]:
                t = monotonic()
                print("core frozen", best["symbol"], best["winner"], "writeback search", flush=True)
                space, ctx = ready(best["symbol"])
                writeback = store_selection.run(out, best, space, ctx, device)
                writeback["freeze_sha256"] = job["steps"][stages.FREEZE]
                checkpoint(stages.WRITEBACK, writeback, t)
        winner = store_selection.delivery(out, best, cfg)
        if cfg.get("store_graph"):
            store = stages.verify_output(out, job, best, stop, winner)
            print("writeback confirmed", store, flush=True)
        workers.close()
        if cfg["att"]:
            s = best["symbol"]
            for label, k in (("asm", best["ids"][0]), ("winner", best["winner"])):
                name = label + ".att.json"
                if name in job["steps"]:
                    continue
                t = monotonic()
                co = out / s / (k + ".co")
                row = next(
                    (x for rec in records for x in rec["rows"] if x["id"] == k),
                    next(rec["base"] for rec in records if rec["symbol"] == s),
                )
                require(sha(co) == row["plain_sha256"], "trace CO drift")
                if label == "winner":
                    co = winner.with_suffix(".co")
                dest = out / (label + "-att-" + str(os.getpid()))
                subprocess.run(
                    [
                        ROOT / "S3_asm/run.sh",
                        "ttrace",
                        plan,
                        "--kernel",
                        s,
                        "--code-object",
                        co,
                        "--out-dir",
                        dest,
                        "--json",
                        out / name,
                    ],
                    check=True,
                    env=dict(os.environ, HIP_VISIBLE_DEVICES=str(device)),
                )
                checkpoint(name, read(out / name), t)
    source_guard.check()
    require(tools() == context["tools"] and model_id() == context["model"]
            and sha(plan) == context["plan"], "online inputs changed during search")
    save(
        out / "summary.json",
        dict(
            schema="core-online/1",
            tools=context["tools"],
            **({"search_protocol": cfg["search_protocol"]} if "search_protocol" in cfg else {}),
            **({"feedback_protocol": cfg["feedback_protocol"]} if "feedback_protocol" in cfg else {}),
            dep_mode=context["dep_mode"],
            objective="core_sclk",
            stop=stop,
            elapsed=job["elapsed"],
            stage_seconds=stage.timing(records),
            **({"writeback": store} if store is not None else {}),
            time_scope=cfg.get("time_scope", "search"),
            initial_seconds=job.get("feedback_start"),
            tested=sum(len(r["rows"]) for r in records),
            periodic=warm_start.review(records, cfg),
            **({"clock_band": cfg["clock_band"]} if "clock_band" in cfg else {}),
            winner=best["winner"],
            kernels=[
                {k: v for k, v in r.items() if k not in ("panels", "pilot")}
                for r in finals
            ],
        ),
    )
    return read(out / "summary.json")


def rebuild(sp, ctx, row):
    old = row.copy()
    sp.build(ctx[0], old, ctx[3])
    require(
        all(
            digest(old[k]) == digest(v) for k, v in row.items() if k != "build_seconds"
        ),
        "replay changed binary or proof",
    )
    ctx[2].verify(ctx[0] / (row["id"] + ".co"))
