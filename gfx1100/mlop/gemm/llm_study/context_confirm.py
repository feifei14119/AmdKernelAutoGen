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


def original(job):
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


def confirm(job, dest, gpu=False):
    check(not dest.is_relative_to(job), "output must be outside the original job")
    before = original(job)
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
    check(before == original(job), "source job changed")
    scores = {name: median(values) for name, values in samples.items()}
    # A tie retains the original confirmation order. No historical or external timings.
    winner = min(finalists, key=lambda c: scores[c["name"]])
    name, co, symbol, grid, threads = winner["candidate"]
    source = job/"compiled"/winner["directory"]/winner["flat"]["source"]
    summary = dict(baseline, winner=name, kernel=symbol, grid=int(grid), threads=int(threads),
                   co_sha256=winner["co_sha256"], isa=winner["isa"],
                   context=dict(original=baseline["winner"], median_us=scores, panels=panels))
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
    args = parser.parse_args()
    if args.gpu:
        with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = confirm(args.job.resolve(), args.out.resolve(), gpu=True)
    else:
        result = confirm(args.job.resolve(), args.out.resolve())
    print("verified", result["winner"], result["co_sha256"])
