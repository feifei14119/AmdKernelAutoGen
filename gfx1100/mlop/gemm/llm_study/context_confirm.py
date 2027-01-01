"""Optional second confirmation with balanced candidate slots in S6 external panels."""
import argparse
import csv
import fcntl
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from llm_study import search, serial
from llm_study.serial import check, data, digest, store
sys.path.insert(0, str(search.ROOT))
from S6_bench.external import fixed
from S1_design.dense import HW


def external(p):
    names = ["hipblas"]
    if p["dtype"] != "fp32":
        names.append("rocwmma")
    if serial.use_llama(p):
        names.append("llama.cpp")
    return names


def read_panel(p, path, choices, rounds, extra=()):
    names = [c["name"] for c in choices]
    order = names + list(extra)
    check(not (path/"failure.json").exists(), "failed panel")
    panel = serial.panel(path/"summary.json", p, order, rounds)
    check(panel["index"] == order, "wrong arm order")
    # Only candidate entries have CO receipts. All arms (including libraries)
    # must still match the original round-by-round CSV below.
    search._identities(p, choices, dict(panel, index=names))
    protocol = fixed.rotation(panel["mnk"], p["dtype"], panel["ring_cap"])
    check(panel["clock"] == "auto" and all(panel[k] == v for k, v in protocol.items()),
          "wrong timing protocol")
    with (path/"samples.csv").open() as stream:
        raw = fixed.summarize(list(csv.DictReader(stream)), order, rounds, panel["mnk"])
    for name in order:
        check(raw[name]["samples_us"] == panel["arms"][name]["samples_us"],
              f"raw samples disagree for {name}")
    return panel


PLAN = "expanded-context.json"


def plan(job, dest, expand=True):
    if expand == "waves":
        return dict(plan(job, dest), protocol="wave-strata-v1",
                    score="nearest-rank-p75-round-ratio", wave_size=HW["wave"])
    return dict(protocol="screen-extension-v1", job=str(job.resolve()),
                output=str(dest.resolve()), limit=search.FINALIST_LIMIT, rounds=24)


def declare(job, dest, *, expand=True):
    """Reserve one expanded experiment before generating any candidates."""
    check(not dest.exists() and not dest.parent.joinpath("external").exists()
          and not dest.resolve().is_relative_to(job.resolve()), "need a fresh context")
    job.mkdir()
    store(job/PLAN, plan(job, dest, expand))


def extend_field(finalists, ranked):
    # Keep the original confirmation in full. A duplicate binary gets only
    # one vote in this separate experiment. Add at most one equally sized
    # group in screen order, never using historical or external performance.
    seen = {}
    for entry in finalists:
        seen.setdefault(entry["co_sha256"], entry)
    budget = 2 * len(seen)
    for entry in ranked:
        if len(seen) >= budget:
            break
        seen.setdefault(entry["co_sha256"], entry)
    return list(seen.values())


def waves(entry):
    threads = int(entry["candidate"][4])
    check(threads > 0 and threads % HW["wave"] == 0, "expected whole gfx1100 waves")
    return threads // HW["wave"]


def cover_waves(field, ranked):
    """Append the first screened binary for each absent workgroup wave count."""
    result = list(field)
    seen = {c["co_sha256"] for c in field}
    groups = {waves(c) for c in field}
    for c in ranked:
        group = waves(c)
        if group not in groups and c["co_sha256"] not in seen:
            result.append(c)
            groups.add(group)
            seen.add(c["co_sha256"])
    return result


def stability(field, samples):
    # Compare only concurrent candidates from the same round. Each rotation
    # has equal weight, and the external libraries never enter this score.
    fastest = [min(row) for row in zip(*samples.values(), strict=True)]
    result = {}
    for c in field:
        name = c["name"]
        ratios = sorted(x/y for x,y in zip(samples[name],fastest,strict=True))
        result[name] = dict(waves=waves(c), median_ratio=median(ratios),
                            p75_ratio=ratios[(3*len(ratios)-1)//4],
                            worst_ratio=ratios[-1])
    return result


def original(job, *, expand=False):
    run = job/"search"
    p, entries = search.inspect(job/"compiled")
    live, rejected = search.history(p, entries, run)
    screen = read_panel(p, run/"screen", live, 8)
    ranked = search._rank(p, live, run/"screen", 8)
    finalists = ranked[:search.FINALIST_LIMIT][::-1]
    confirm = read_panel(p, run/"confirm", finalists, 24)
    check(screen["executable"] == confirm["executable"] and
          conditions(screen) == conditions(confirm), "original environment drift")
    best = search._rank(p, finalists, run/"confirm", 24)[0]
    summary = data(run/"summary.json")
    check(summary["rejected"] == rejected and summary["trials"] == len(ranked) and
          summary["problem"] == dict(p, ld=confirm["ld"]) and summary["output"] == p["output"]
          and summary["winner"] == best["name"] and summary["sched_mode"] == 0
          and summary["co_sha256"] == digest(run/"recommended.co") == best["co_sha256"]
          and digest(run/"recommended.s") == best["flat"]["sha256"]
          and [summary["kernel"], summary["grid"], summary["threads"]] ==
          [best["candidate"][2], *map(int, best["candidate"][3:])],
          "original winner mismatch")
    if expand:
        finalists = extend_field(finalists, ranked)
        if expand == "waves":
            finalists = cover_waves(finalists, ranked)
    return p, finalists, summary, conditions(confirm)


def conditions(panel):
    return ([panel[k] for k in ("device", "clock", "ring", "warm", "ring_cap", "graph_execution")],
            [panel["benchmark"][k] for k in ("source", "rocWMMA", "hipcc")])


def measure(p, path, choices):
    cmd = [sys.executable, "-B", "-m", "S6_bench.external.fixed",
           "--mnk", *(str(p[k]) for k in "mnk"),
           "--ld", *(str(p[k]) for k in ("lda", "ldb", "ldc")),
           "--dtype", p["dtype"], "--output", p["output"], "--layout", p["layout"],
           "--rounds", "24", "--out", str(path)]
    if serial.use_llama(p):
        cmd.append("--llama")
    for c in choices:
        cmd.extend(["--candidate", *map(str, c["candidate"])])
    with path.with_suffix(".log").open("x") as log:
        subprocess.run(cmd, cwd=search.ROOT, check=True, stdout=log, stderr=log)


def check_plan(job, dest, expand, gpu):
    check(bool(expand) == (job/PLAN).exists(), "expansion requires a matching prior declaration")
    if expand:
        check(data(job/PLAN) == plan(job, dest, expand), "changed expansion plan")
        # External acceptance belongs to the frozen supplemental winner.
        # A failed or completed default panel can never be replaced here.
        check(not (job/"external").exists() and not (job/"score.json").exists()
              and not (job/"external.log").exists(), "prior external panel")
        if gpu:
            check(not (dest.parent/"external").exists(), "prior external panel")


def confirm(job, dest, gpu=False, *, expand=False):
    check(not dest.is_relative_to(job), "output must be outside the original job")
    check_plan(job, dest, expand, gpu)
    before = original(job, expand=expand)
    p, finalists, baseline, expected = before
    check(all(c["candidate"][2].endswith("__"+search.GUARD) for c in finalists),
          "unguarded finalist")
    if gpu:
        dest.mkdir()
    samples = {c["name"]: [] for c in finalists}
    panels = []
    for i in range(len(finalists)):
        choices = finalists[i:] + finalists[:i]
        path = dest/f"rotation-{i:02d}"
        if gpu:
            measure(p, path, choices)
        panel = read_panel(p, path, choices, 24, external(p))
        check(conditions(panel) == expected, "incompatible working point")
        if i == 0:
            executable = panel["executable"]
        check(panel["executable"] == executable, "changed confirmation host")
        panels.append(dict(order=panel["index"], summary_sha256=digest(path/"summary.json"),
                           samples_sha256=digest(path/"samples.csv")))
        for name in samples:
            samples[name].extend(panel["arms"][name]["samples_us"])
    check(before == original(job, expand=expand), "source job changed")
    scores = {name: median(values) for name, values in samples.items()}
    # A tie retains the original confirmation order. No historical or external timings.
    if expand == "waves":
        stats = stability(finalists, samples)
        winner = min(finalists, key=lambda c: stats[c["name"]]["p75_ratio"])
    else:
        winner = min(finalists, key=lambda c: scores[c["name"]])
    name, co, symbol, grid, threads = winner["candidate"]
    source = job/"compiled"/winner["directory"]/winner["flat"]["source"]
    summary = dict(baseline, winner=name, kernel=symbol, grid=int(grid), threads=int(threads),
                   co_sha256=winner["co_sha256"], isa=winner["isa"],
                   context=dict(original=baseline["winner"], median_us=scores, panels=panels))
    check_plan(job, dest, expand, gpu)
    if expand:
        summary["context"]["plan"] = plan(job, dest, expand)
        if expand == "waves":
            summary["context"]["stability"] = stats
        summary["context"]["field"] = [c["name"] for c in finalists]
    if gpu:
        shutil.copyfile(co, dest/"recommended.co")
        shutil.copyfile(source, dest/"recommended.s")
    check(digest(dest/"recommended.co") == summary["co_sha256"] and
          digest(dest/"recommended.s") == winner["flat"]["sha256"], "delivery mismatch")
    if gpu:
        store(dest/"summary.json", summary)
    check(data(dest/"summary.json") == summary, "changed context summary")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--gpu", action="store_true", help="measure into a new directory, otherwise verify only")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--declare-expanded", action="store_true",
                       help="reserve a new job before generation, without GPU")
    group.add_argument("--expand-screen", action="store_true",
                       help="use the predeclared additional screen group")
    group.add_argument("--declare-waves", action="store_true",
                       help="reserve wave-stratified confirmation before generation")
    group.add_argument("--expand-waves", action="store_true",
                       help="use the predeclared wave-stratified confirmation")
    args = parser.parse_args()
    mode = "waves" if args.declare_waves or args.expand_waves else args.expand_screen
    if args.declare_expanded or args.declare_waves:
        if args.gpu:
            parser.error("declaration is CPU-only")
        declare(args.job.resolve(), args.out.resolve(), expand=mode or True)
        parser.exit()
    if args.gpu:
        with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = confirm(args.job.resolve(), args.out.resolve(), gpu=True, expand=mode)
    else:
        result = confirm(args.job.resolve(), args.out.resolve(), expand=mode)
    print("verified", result["winner"], result["co_sha256"])
