"""CPU acceptance of search quality and an independent replay of public timings."""

from collections import defaultdict
from pathlib import Path
from statistics import mean
import argparse
import json
import lzma

from gpu_sim import create_state
from gpu_sim.api import model_id
from gpu_sim.isa import parse as decode_path
from gpu_sim.profile import ROOT as SIM, digest, load
from gpu_sim.validation import ranking

from .. import schedule
from ..core import ROOT, read, require
from ..frontend import parse
from ..reorder import verify
from ..schedule import constraints


def benchmark(request, count):
    rows = {}
    for mode in ("exhaustive", "exact", "beam", "local", "hybrid"):
        result = schedule(
            **(
                request
                | dict(algorithm=mode, budget=count if mode in ("exact", "exhaustive") else 48)
            )
        )
        best = result["ranked"][0]
        if mode == "exhaustive":
            require(
                result["complete"] and len(result["ranked"]) == count, "unexpected search space"
            )
            oracle = {r["order"]: r["score"] for r in result["ranked"]}
            optimum = best["score"]
        require(all(oracle[r["order"]] == r["score"] for r in result["ranked"]), "prefix drift")
        if mode == "exact":
            require(result["complete"] and optimum == best["score"], "exact search drift")
        rows[mode] = dict(
            **result["stats"],
            score=best["score"],
            order=best["order"],
            stop=result["stop"],
            relative_loss=best["score"] / optimum - 1,
            model_optimal=result["model_optimal"],
        )
    return dict(request=request, rows=rows)


def measured(device):
    with lzma.open(SIM / "reports/odd-20261217.json.xz", "rt") as f:
        source = json.load(f)
    require(digest(source["data"]) == source["sha256"], "capture drift")
    groups = defaultdict(list)
    baselines = {}
    for panel in source["data"]["panels"]:
        require(panel["waves"] == 4, "unexpected wave count")
        for x in panel["rows"]:
            pattern = x["pattern"]
            key = (
                x["pc"] % 128,
                pattern.count("D"),
                len(pattern.lstrip("D").split("D")[0]),
                pattern.endswith("TB"),
            )
            code = decode_path(x["source"], branches={".Lwindow": True})
            # Restrict movement to the measured packet. Replay the fixed trailing
            # synchronization, control instructions and taken branch as well.
            n = pattern.count("D") + pattern.count("M")
            body = [inst.text for inst in code[:n]]
            tail = [inst.text for inst in code[n:]]
            if key not in baselines:
                require(len(set(body)) == n, "ambiguous capture IDs")
                p = parse("\n".join(body))
                graph, _, split = constraints(p, [], [])
                baselines[key] = (p, graph, split, body, tail)
            p, graph, split, ids, suffix = baselines[key]
            require(tail == suffix, "unequal path")
            verify(p, graph, [ids.index(text) for text in body], [], "L2", split_reads=split)
            state = create_state(device, pc=x["pc"], waves=4, cache="GL0", detail=False)
            for inst in code:
                state.step(inst)
            r = state.steady_state()
            groups[key].append(
                dict(
                    name=pattern,
                    pc=x["pc"],
                    predicted=r["period"],
                    observed=x["sclk"],
                    converged=r["converged"],
                    stable=x["stable"],
                )
            )
    reports = []
    for key, bucket in groups.items():
        rows = sorted(bucket, key=lambda r: (r["predicted"], r["name"]))
        stable = [r for r in rows if r["stable"] and r["converged"]]
        require(len(stable) >= 3, "insufficient stable candidates")
        best = min(x["observed"] for x in stable)
        ties = [x for x in stable if x["predicted"] <= 1.02 * stable[0]["predicted"]]
        reports.append(
            dict(
                group=key,
                rows=rows,
                ranking=ranking(rows),
                top3_hits_best=any(x["observed"] == best for x in stable[:3]),
                regret=stable[0]["observed"] / best - 1,
                tie_regret_range=[f(x["observed"] for x in ties) / best - 1 for f in (min, max)],
            )
        )
    return dict(
        capture=source["sha256"],
        scope="public regression, measured candidates only",
        panels=reports,
        count=sum(len(r["rows"]) for r in reports),
        top3_hits_best=sum(x["top3_hits_best"] for x in reports),
        mean_regret=mean(x["regret"] for x in reports),
        worst_regret=max(x["regret"] for x in reports),
        significant=sum(x["ranking"]["significant"] for x in reports),
        correct=sum(x["ranking"]["correct"] for x in reports),
        ties=sum(x["ranking"]["ties"] for x in reports),
        inversions=sum(len(x["ranking"]["inversions"]) for x in reports),
    )


def audit():
    device = load()
    sample = read(ROOT / "examples/packets.json")
    ten = [f"ds_load_b128 v[{i}:{i+3}], v80" for i in range(40, 64, 4)] + sample["instructions"][
        2:4
    ] * 2
    return dict(
        model=model_id(),
        profile=digest(device),
        two_packets=benchmark(dict(instructions=ten), 210),
        four_packets=benchmark(sample, 630),
        measured=measured(device),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    output = parser.parse_args().out
    result = audit()
    with output.open("x") as f:
        json.dump(result, f, indent=2, sort_keys=True)
        print(file=f)
    print({k: v for k, v in result["measured"].items() if k != "panels"})
