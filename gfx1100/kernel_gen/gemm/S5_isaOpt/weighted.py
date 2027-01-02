"""Cold one-shot scheduling from an admitted Peek Perf baseline bundle.

Run from GEMM with PYTHONPATH=../..:.:S1_design. Offline by default. No
search history, proposals, generated control variants or performance feedback.
"""
import argparse
from contextlib import ExitStack
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
from time import monotonic, process_time, time_ns
import traceback

from . import source_guard

ROOT = Path(__file__).resolve().parents[1]


def construct(space, mode, folder, original):
    """Emit exactly one order and keep failures distinct from the baseline."""
    from asm_opt.core import require, save
    from asm_opt.micro.tiered import proposal_model
    from asm_opt.micro.weighted import schedule

    t, cpu = monotonic(), process_time()
    record = dict(mode=mode, candidates=0, status="construct")
    try:
        order, metrics = schedule(space.domain, proposal_model(space), mode, loops=space.loops)
        record.update(order=order, metrics=metrics, candidates=1, status="proof",
                      construct_seconds=monotonic()-t, construct_cpu=process_time()-cpu)
        require(space.domain.accepts(order), "weighted domain rejected permutation")
        if order == space.ids:
            # certify() accepts edits only. The verified flat parent is identical.
            record.update(row=space.base, unchanged=True)
        else:
            row = space.spec("permutation", order, space.base["id"])
            space.prove(row)
            record.update(row=row, unchanged=False)
    except ValueError as exc:
        record.update(rejected=str(exc), trace=traceback.format_exc())
    record.update(elapsed=monotonic()-t, cpu=process_time()-cpu)
    save(folder / f"{mode}.json", record)
    if "rejected" in record:
        return None
    if not record["unchanged"]:
        # Any assembler, binary or repeated proof drift aborts the experiment.
        space.build(folder, row, original)
    record.update(status="built", elapsed=monotonic()-t, cpu=process_time()-cpu)
    save(folder / f"{mode}.json", record)
    return record["row"]


def panel(folder, rows, cfg, clock):
    """Confirm all distinct binaries, with no ranking or shortlist before timing."""
    from asm_opt.core import save, require
    from asm_opt.online import cycles, freeze_panel
    from . import online, workpoint
    from .diagnostics.online_report import replay_samples

    arms = [rows[0], *rows]
    pilot_path = folder / "pilot/panel0"
    pilot_path.mkdir(parents=True)
    pilot = online.measure(clock, arms[:2], cfg["seed"] + 400000003,
                           cfg["final_reps"], cfg["pilot_blocks"], pilot_path)
    save(folder / "pilot.json", pilot)
    cfg = freeze_panel(cfg, pilot)
    panels = []
    for i in range(2):
        source_guard.check()
        path = folder / f"panel{i}"
        path.mkdir()
        samples = online.measure(clock, arms, cfg["seed"] + 500000003 + i,
                                 cfg["final_reps"], cfg["blocks"], path)
        aa, trials, stable = online.decide(arms, samples, cfg)
        panels.append(dict(samples=samples, aa=aa, trials=trials, stable=stable))
        save(folder / f"panel{i}.json", panels[-1])
    waves = rows[0]["waves"]
    replay_samples(folder, "pilot", [dict(samples=pilot)], cfg, waves=waves)
    replay_samples(folder.parent, folder.name, panels, cfg, waves=waves)
    result = {}
    for j, row in enumerate(arms):
        if j == 1:
            continue
        samples = [s for p in panels for s in p["samples"][j]]
        require(all(s["point"]["copies"] == row["rotation"]["copies"] for s in samples),
                "changed input ring")
        period = cycles(samples)
        comparisons = [p["trials"][j-2]["comparison"] for p in panels] if j else []
        report = workpoint.describe(row, panels, j)
        result[row["id"]] = dict(
            **report, cycles=period, rate=online.rate(row, period), prediction=row["prediction"],
            paired_win=bool(j and report["eligible"] and all(map(workpoint.win, comparisons))),
            comparable_to_A=all(d["comparable"] for d in comparisons),
            panel_cycles=[cycles(p["samples"][j]) for p in panels],
        )
    return dict(arms=[r["id"] for r in arms], measurements=result,
                blocks=cfg["blocks"], stable=[p["stable"] for p in panels])


def attempt(plan, data, symbol, src, cfg, folder, modes, device):
    from asm_opt.core import save, sha, require
    from asm_opt_plugin.online_space import Space
    from asm_opt_plugin.core_worker import Clock, Regression
    from gpu_sim.profile import load

    class FlatOnly(Space):
        def initialize_controls(self):
            self.controls = {}
            self.base = self.spec("asm", self.ids, None)

    folder.mkdir()
    start, cpu = monotonic(), process_time()
    sp = FlatOnly(plan, data, src, symbol, load(), cfg)
    report = dict(symbol=symbol, setup_seconds=monotonic()-start,
                  setup_cpu=process_time()-cpu, rejected=[], ids={}, predictions={})
    original = sp.build(folder, sp.base)
    save(folder / "A.json", sp.base)
    require(sp.base["plain_sha256"] == sha(src / "verification/flat.co"),
            "rebuilt A differs from verified Flat CO")
    variants = {"A": sp.base}
    for mode in modes:
        variants[mode] = construct(sp, mode, folder, original)
    unique = {}
    for mode, row in variants.items():
        if row is None:
            report["rejected"].append(mode)
            continue
        key = row["plain_sha256"], row["clock_sha256"]
        report["ids"][mode] = unique.setdefault(key, row)["id"]
        report["predictions"][mode] = row["prediction"]
    rows = list(unique.values())
    report.update(unique_co=len(rows), timed_co=0)
    save(folder / "frozen.json", report)
    source_guard.check()
    if device is not None:
        for host in ("host", "clock"):
            shutil.copy2(folder.parent / host, folder / host)
        with ExitStack() as stack:
            reg = Regression(stack, folder, sp.mapped, folder / (sp.base["id"] + ".co"), device)
            save(folder / "reference.json", reg.receipt)
            for row in rows:
                co = folder / (row["id"] + ".co")
                require(sha(co) == row["plain_sha256"], "CO changed before verification")
                reg.verify(co)
            save(folder / "verified.json", [r["plain_sha256"] for r in rows])
        with ExitStack() as stack:
            report.update(panel(folder, rows, cfg, Clock(stack, folder, device)), timed_co=len(rows))
    return report


def inventory(folder):
    from asm_opt.core import sha
    return {str(p.relative_to(folder)): sha(p) for p in folder.rglob("*") if p.is_file()}


def run(args):
    from asm_opt.core import read, require, save, sha
    from asm_opt_plugin.core_worker import compile_hosts
    from . import online, workpoint
    from clock_control.lease import current

    root, out = args.baseline.resolve(), args.out.resolve()
    require((root / "manifest.json").is_file(), "completed baseline bundle required")
    require(not out.is_relative_to(root), "output would contaminate baseline")
    plan = root / "design/plan.json"
    device = 0 if args.gpu else None
    data, folders, context = online.inputs(plan, device)
    require(data["constraints"]["mode"] == "peek-perf" and
            read(root / "summary.json")["until"] == "asm", "requires Peek Perf Flat bundle")
    cfg = online.configuration(ROOT / "S5_isaOpt/config/online_joint.json", len(folders))
    cfg.update(protocol=workpoint.SHORT_AUTO, include_offline=False)
    require(not cfg["references"] and not cfg["hints"], "external hints prohibited")
    context.update(modes=args.modes, config=cfg, schema="weighted-peek/1")
    state = out / "checkpoint.json"
    if args.resume:
        job = read(state)
        require(job["context"] == context, "checkpoint context changed")
        require(not (out / "failure.txt").exists(), "failed attempt requires investigation")
    else:
        out.mkdir(parents=True)
        job = dict(context=context, done={})
        save(state, job)

    def process(_):
        if args.gpu and len(job["done"]) < len(folders):
            compile_hosts(out)
        summaries = []
        for symbol, src in folders.items():
            source_guard.check()
            path = out / symbol
            require(path.parent == out and path.name == symbol and symbol not in (".", ".."),
                    "unsafe symbol")
            if symbol in job["done"]:
                require(inventory(path) == job["done"][symbol], "changed completed attempt")
                result = read(path / "result.json")
            else:
                if path.exists():
                    path.rename(out / f"{symbol}.interrupted-{time_ns()}")
                print("weighted", symbol, args.modes, flush=True)
                try:
                    result = attempt(plan, data, symbol, src, cfg, path, args.modes, device)
                except Exception:
                    (out / "failure.txt").write_text(traceback.format_exc())
                    raise
                source_guard.check()
                save(path / "result.json", result)
                job["done"][symbol] = inventory(path)
                save(state, job)
            summaries.append(result)
            rates = {arm: result["measurements"][key]["rate"]
                     for arm, key in result["ids"].items() if result["timed_co"]}
            print(symbol, "rejected", result["rejected"], "TFLOPS", rates, flush=True)
        require(sha(root / "manifest.json") == context["origin"], "baseline changed")
        source_guard.check()
        save(out / "summary.json", summaries)

    if not args.gpu:
        process(None)
        return
    require(workpoint.auto_requested() and current() is None, "AUTO only")
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        busy = subprocess.run(["fuser", "/dev/kfd"], capture_output=True)
        require(busy.returncode == 1 and not busy.stdout and not busy.stderr,
                "GPU busy or unable to verify occupancy")
        workpoint.measure(device, out, process)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--modes", nargs="+", choices=list("CDE"), default=list("CDE"))
    args = parser.parse_args()
    if len(set(args.modes)) != len(args.modes):
        parser.error("duplicate modes")
    with source_guard.observe(ROOT):
        run(args)


if __name__ == "__main__":
    main()
