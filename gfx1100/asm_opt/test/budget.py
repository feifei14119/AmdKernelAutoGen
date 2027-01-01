"""Same CPU time cap on a shared, already decoded and timed candidate pool."""

import argparse
from dataclasses import replace
from pathlib import Path
from random import Random
from statistics import mean
from time import process_time_ns
from gpu_sim.fast import Model, State, steady
from gpu_sim.engine import simulate
from gpu_sim.isa import parse
from gpu_sim.profile import load
from hw_prob.gpu_sim_prob.schedule_panel import SIZE
from ..core import read, require, save


def compare(rows, cap_ms, repeats):
    require(len(rows) % SIZE == 0 and cap_ms > 0 and repeats > 0, "invalid groups or budget")
    profile = load()
    model = Model(profile, cache="GL0")

    def score(kind, code, ops):
        if kind == "random":
            return 1
        if kind == "early":
            return max([j + x.latency for j, x in enumerate(ops) if x.counter >= 0], default=1)
        if kind == "detail":
            return simulate(profile, code, cache="GL0")["period"]
        if kind == "steady":
            return steady(ops)["period"]
        s = State()
        for op in ops:
            s.step(op)
        return max(s.clock, s.tail)

    out = {}
    for kind in ("random", "early", "fast", "steady", "detail"):
        rng = Random(19022)
        losses = []
        counts = []
        for i in range(0, len(rows), SIZE):
            group = rows[i : i + SIZE]
            require(all(x["stable"] for x in group), "unstable inputs")
            compiled = []
            for x in group:
                code = [
                    replace(inst, pc=inst.pc + 4)
                    for inst in parse(x["source"], branches={".Lwindow": True})
                ]
                compiled.append((code, list(map(model.compile, code))))
            best = min(x["sclk"] for x in group)
            for _ in range(repeats):
                order = rng.sample(range(len(group)), len(group))
                ranked = []
                deadline = process_time_ns() + cap_ms * 1e6
                for j in order:
                    cost = score(kind, *compiled[j])
                    if process_time_ns() > deadline:
                        break
                    ranked.append((j, cost))
                winner = min(ranked, key=lambda x: x[1])[0] if ranked else order[0]
                losses.append(group[winner]["sclk"] / best - 1)
                counts.append(len(ranked))
        out[kind] = dict(mean_loss=mean(losses), mean_scored=mean(counts), fallback=counts.count(0))
    return dict(cap_ms=cap_ms, repeats=repeats, results=out)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--ms", type=float, default=20)
    cli.add_argument("--repeats", type=int, default=20)
    args = cli.parse_args()
    result = compare(read(args.report)["rows"], args.ms, args.repeats)
    print(result)
    require(not args.out.exists(), "new output required")
    save(args.out, result)
