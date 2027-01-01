"""Freeze an independent fixed-pool comparison before collecting GPU timings."""

import argparse
from dataclasses import replace
from pathlib import Path
from statistics import mean
from time import perf_counter
from gpu_sim.api import model_id
from gpu_sim.fast import State, Model, steady
from gpu_sim.isa import parse
from gpu_sim.engine import simulate
from gpu_sim.profile import load
from hw_prob.gpu_sim_prob import mixed, schedule_panel as panel
from ..core import digest, read, require, save, sha
from ..quality import quality


def freeze(name=panel.NAME):
    p = load()
    m = Model(p, cache="GL0")
    old = Model(p, cache="GL0", shared_dispatch=False)
    rows = []
    for key, _ in panel.cases(name):
        source = ".Lwindow:\n" + "\n".join(mixed.body(key))
        code = [replace(x, pc=x.pc + 4) for x in parse(source, branches={".Lwindow": True})]
        ops = list(map(m.compile, code))
        start = perf_counter()
        s = State()
        for x in ops:
            s.step(x)
        first = perf_counter()
        r = steady(ops)
        second = perf_counter()
        detail = simulate(p, code, cache="GL0")
        end = perf_counter()
        # Simple latency hiding baseline: advance the last long-latency issue.
        early = max([j + x.latency for j, x in enumerate(ops) if x.counter >= 0], default=1)
        rows.append(
            dict(
                pattern=key,
                independent=steady(list(map(old.compile, code)))["period"],
                source=source,
                fast=max(s.clock, s.tail),
                early=early,
                steady=r["period"],
                detail=detail["period"],
                steady_ok=r["converged"],
                detail_ok=detail["converged"],
                timings=[first - start, second - first, end - second],
            )
        )
    return dict(
        model=model_id(),
        panel=name,
        profile=digest(p),
        fast_model=sha(Path(__file__).parents[2] / "gpu_sim/fast/__init__.py"),
        rows=rows,
    )


def assess(data, capture):
    require(
        capture["waves"] == 4
        and capture["iterations"] == [64, 192, 320]
        and len(capture["att"]) == 8,
        "invalid panel",
    )
    rows = data["rows"]
    for r, x in zip(rows, capture["rows"], strict=True):
        require(
            x["pattern"] == r["pattern"] and x["source"] == r["source"] and x["pc"] % 128 == 4,
            "probe drift",
        )
        r.update(stable=x["stable"], sclk=x["sclk"], pc=x["pc"])
    groups = []
    for i in range(0, len(rows), panel.SIZE):
        group = rows[i : i + panel.SIZE]
        stable = [x for x in group if x["stable"]]
        require(len(stable) >= 3, "insufficient stable rows")
        obs = [x["sclk"] for x in stable]
        groups.append(
            {
                key: quality(obs, [x[key] for x in stable])
                for key in (
                    ("fast", "steady", "detail", "early", "independent")
                    if "independent" in rows[0]
                    else ("fast", "steady", "detail", "early")
                )
            }
        )
    data.update(groups=groups, hashes=capture["hashes"])
    for name in groups[0]:
        print(
            name,
            [
                round(mean(g[name]["top"][k]["random_tie"] for g in groups) * 100, 3)
                for k in ("1", "3", "5")
            ],
        )
    print("unstable", sum(not x["stable"] for x in rows))
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--capture", type=Path)
    cli.add_argument("--frozen", type=Path)
    cli.add_argument("--confirm", action="store_true")
    args = cli.parse_args()
    require(not args.out.exists(), "new output required")
    if args.capture:
        require(args.frozen, "missing predictions")
        data = read(args.frozen)
        capture = read(args.capture / "mixed.json")
        for name in ("bench", "ticks", "loops.inc"):
            require(sha(args.capture / name) == capture["hashes"][name], "capture drift")
        raw = mixed.analyze(args.capture / "ticks", 4, data.get("panel", panel.NAME))
        require(
            all(
                all(x[k] == v for k, v in r.items())
                for x, r in zip(capture["rows"], raw, strict=True)
            ),
            "timing mismatch",
        )
        result = assess(data, capture)
        result["frozen"] = sha(args.frozen)
    else:
        result = freeze(panel.CONFIRM if args.confirm else panel.NAME)
    save(args.out, result)
