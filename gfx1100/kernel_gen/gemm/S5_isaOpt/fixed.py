"""Search verified fixed-shape Flat ASM using uninstrumented HIP graph periods.

The periodic proposal engine uses a lower-is-better field named cycles. For
this task it holds an equivalent period (graph microseconds * nominal MHz).
No timestamped or external benchmark results participate in ranking.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import math
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT / "S1_design")]

from asm_opt import online as engine
from asm_opt.core import new, read, require, save, sha
from asm_opt.frontend import parse
from asm_opt_plugin.online_space import Space
from gpu_sim.profile import load
from S3_asm.bench import prepare_code_object
from S3_asm.lower import check_full_width
from S5_isaOpt import online, prefetch, writeback
from S5_isaOpt.core_prefix import verify_binary
from workflow import bundle


class FixedSpace(Space):
    objective = "kernel"

    def assemble(self, folder, row, original=None):
        child, proof = self.prove(row)
        check_full_width(child)
        with TemporaryDirectory(dir=folder) as work:
            built = self._assemble(Path(work), row, child, proof, original)
            for suffix in (".co", ".s"):
                shutil.copyfile(Path(work) / "build" / ("kernel" + suffix),
                                folder / (row["id"] + suffix))
        row.update(plain_sha256=built["co"], source_sha256=built["source"], proof=proof)
        return built


def check_problem(data):
    p = data["problem"]
    require(data["constraints"]["mode"] == "fixed" and data["objective"] == "kernel",
            "require a fixed --objective kernel plan")
    require(data["output_type"] == "fp32" and p["dtype"] in ("fp16", "bf16")
            and p["layout"] in ("rcr", "rrr") and not any(p["padding"]),
            "unsupported fixed benchmark ABI")
    queue = data["validation_order"]
    by_id = {c["symbol"]: c for c in data["candidates"]}
    require(queue and len(set(queue)) == len(queue), "empty or repeated validation queue")
    for key in queue:
        c = by_id[key]
        ir = c["frozen_ir"]
        require(c["problem"] == p and not ir.get("pre_shuffle")
                and c["launch_contract"]["shape"] == "full_tiles"
                and ir.get("writeback", {}).get("n_permutation") == 16,
                "need native full-tile N16 products with the same MNK and storage")
    return p


def measure(problem, folder, entries, rounds, *, external=False):
    """Entries are (label, path to CO, candidate). Verify every arm in the timer."""
    cmd = [sys.executable, "-B", "-m", "S6_bench.external.fixed",
           "--mnk", *(str(problem[x]) for x in "mnk"), "--dtype", problem["dtype"],
           "--layout", problem["layout"], "--rounds", str(rounds), "--out", str(folder)]
    if not external:
        cmd.append("--ours-only")
    for label, co, c in entries:
        cmd.extend(["--candidate", label, str(co), c["kernel_symbol"], str(c["grid"]), str(c["threads"])])
    subprocess.run(cmd, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    result = read(folder / "summary.json")
    require(result["verified"] and all(
        result["candidates"][label]["sha256"] == sha(co)
        and len(result["arms"][label]["samples_us"]) == rounds for label, co, _ in entries
    ), "benchmark evidence mismatch")
    return result["arms"]


def ranked(arms, labels):
    """Use real uninstrumented elapsed time, without cross-shape scaling."""
    def score(label):
        us = arms[label]["median_us"]
        require(math.isfinite(us) and us > 0, "invalid whole-kernel elapsed time")
        return us
    return min(labels, key=score)


def optimize_design(sp, folder, args, executor):
    folder.mkdir()
    candidate = sp.mapped.base.cand
    problem = candidate["problem"]
    original = sp.assemble(folder, sp.base)

    def co(row):
        return folder / (row["id"] + ".co")

    def validate(row):
        require(sha(co(row)) == row["plain_sha256"], "binary drift before graph verification")

    def build(rows):
        # Replay mutates a cache of transformations. Populate it on the caller
        # thread before running independent assembly transactions.
        for row in rows:
            sp.restore_control(row["family"], row["order"])
        return executor.map(lambda row: sp.assemble(folder, row, original), rows)

    def time_batch(rows, seed, reps, blocks):
        nonlocal panel
        entries = [(f"arm{i}", co(row), candidate) for i, row in enumerate(rows)]
        panel += 1
        result = measure(problem, folder / f"panel-{panel}", entries, blocks)
        return [[dict(p50=us * sp.clock, us=us) for us in result[key]["samples_us"]]
                for key, _, _ in entries]

    work = 2 * math.prod(problem[x] for x in "mnk")
    evaluator = engine.Evaluator(
        build=build, validate=validate, measure=time_batch,
        rate=lambda row, period: work * sp.clock / period / 1e6,
        admissible=lambda a, b: median(x["us"] / y["us"] for x, y in zip(a, b, strict=True)) > 1,
    )
    history, panel = [], 0
    for rnd in range(args.generations + 1):
        count = sp.cfg["periodic_seeds"] if rnd == 0 else args.variants
        result = engine.evaluate(sp, history, count, rnd, args.fast, evaluator, prefetch.seed(sp.cfg, rnd))
        save(folder / f"round-{rnd}.json", result)
        history.extend(result["rows"])
        print(sp.symbol, "preschedule" if not rnd else f"ISA {rnd}",
              len(result["rows"]), "trials", flush=True)
    # Re-measure the original and the selected finalists in a fresh, balanced panel.
    finalists = [sp.base, *engine.nominees(history, sp.cfg)]
    entries = [(row["id"], co(row), candidate) for row in finalists]
    arms = measure(problem, folder / "confirm", entries, args.confirm)
    best = ranked(arms, [row["id"] for row in finalists])
    selected = next(r for r in finalists if r["id"] == best)
    validate(selected)
    result = dict(symbol=sp.symbol, variant=best, family=selected["family"],
                  trials=len(history), baseline_us=arms[sp.base["id"]]["median_us"],
                  median_us=arms[best]["median_us"], grid=candidate["grid"], threads=candidate["threads"],
                  co_sha256=selected["plain_sha256"], source_sha256=selected["source_sha256"])
    save(folder / "selection.json", result)
    print(sp.symbol, result["baseline_us"], "->", result["median_us"], "us", flush=True)
    return result, candidate, co(selected)


def optimize_store(folder, candidate, parent, confirm):
    problem = candidate["problem"]
    source = parent.with_suffix(".s").read_text()
    jobs, report = writeback.search(source, reserved=("v0",), exclusive_output=True,
                                    waves=candidate["threads"] // 32)
    folder.mkdir()
    save(folder / "search.json", report)
    entries = [("original", parent, candidate)]
    for i, (text, proof) in enumerate(jobs):
        label = f"store{i}"
        trial = folder / (label + ".s")
        trial.write_text(text)
        check_full_width(parse(text))
        with TemporaryDirectory(dir=folder) as work:
            built = prepare_code_object(candidate["kernel_symbol"], trial, None, Path(work))
            co = trial.with_suffix(".co")
            shutil.copyfile(built["code_object"], co)
        prefix = verify_binary(parent, co, source)
        save(folder / (label + ".json"), dict(proof=proof, core_sha256=prefix, co_sha256=sha(co)))
        entries.append((label, co, candidate))
    if not jobs:
        return entries[0]
    arms = measure(problem, folder / "screen", entries, confirm)
    best = ranked(arms, [entry[0] for entry in entries])
    if best == "original":
        return entries[0]
    trial = next(e for e in entries if e[0] == best)
    for panel, pair in enumerate(([entries[0], trial], [trial, entries[0]])):
        arms = measure(problem, folder / f"confirm-{panel}", pair, confirm)
        if ranked(arms, ["original", best]) != best:
            return entries[0]
    return trial


def run(args):
    baseline = args.baseline.resolve()
    data = read(baseline / "design/plan.json")
    p = check_problem(data)
    audit = bundle.verify(baseline)
    require(all(c["status"] == "generated" for c in audit["candidates"]), "incomplete S3 baseline")
    folder = new(args.out.resolve())
    queue = data["validation_order"]
    cfg = online.configuration(ROOT / "S5_isaOpt/config/online_joint.json", len(queue))
    save(folder / "job.json", dict(schema="fixed-graph/1", plan=sha(baseline / "design/plan.json"),
         baseline=str(baseline), manifest=sha(baseline / "manifest.json"), config=cfg,
         generations=args.generations, variants=args.variants, fast=args.fast, confirm=args.confirm,
         metric="whole-kernel HIP graph us", feedback_cycles="us * nominal MHz"))
    model, results, entries = load(), [], []
    with ThreadPoolExecutor(max_workers=cfg["workers"]) as executor:
        for symbol in queue:
            sp = FixedSpace(baseline / "design/plan.json", data, baseline / "candidates" / symbol,
                            symbol, model, cfg)
            result, cand, co = optimize_design(sp, folder / symbol, args, executor)
            results.append(result)
            entries.append((symbol, co, cand))
    arms = measure(p, folder / "cross-design", entries, args.confirm)
    winner = ranked(arms, queue)
    _, parent, candidate = next(e for e in entries if e[0] == winner)
    selection = next(r for r in results if r["symbol"] == winner)
    require(sha(parent) == selection["co_sha256"] and
            sha(parent.with_suffix(".s")) == selection["source_sha256"], "core winner drift")
    save(folder / "core.json", dict(winner=winner, designs=results))
    store, co, _ = optimize_store(folder / "store", candidate, parent, args.confirm)
    for ext in (".s", ".co"):
        shutil.copyfile(co.with_suffix(ext), folder / ("recommended" + ext))
    final = measure(p, folder / "final", [("ours", folder / "recommended.co", candidate)],
                    args.confirm, external=True)
    summary = dict(problem=p, output=data["output_type"], symbol=winner, kernel=candidate["kernel_symbol"],
                   grid=candidate["grid"], threads=candidate["threads"], designs=results, store=store,
                   asm_sha256=sha(folder / "recommended.s"), co_sha256=sha(folder / "recommended.co"),
                   arms=final, objective="whole-kernel HIP graph us")
    save(folder / "summary.json", summary)
    print(folder / "summary.json", {k: v["median_us"] for k, v in final.items()}, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gpu", action="store_true", required=True)
    ap.add_argument("--baseline", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--generations", type=int, default=1)
    ap.add_argument("--variants", type=int, default=8)
    ap.add_argument("--fast", type=int, default=256)
    ap.add_argument("--confirm", type=int, default=12)
    args = ap.parse_args(argv)
    if min(args.generations, args.variants, args.fast) <= 0 or args.confirm < 2:
        ap.error("positive budgets and at least two confirmation rounds required")
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args)


if __name__ == "__main__":
    main()
