"""Steady paths only. No measured timing, code objects or legacy issue tables."""

import re
from collections import Counter

from asm_opt.core import digest, require
from gpu_sim.bounds import dag
from gpu_sim.engine import simulate
from gpu_sim.isa import decode, encoded_size, metadata
from gpu_sim.profile import residency


def design_bound(pipe):
    # Design assigns lags to edges, gpu_sim assigns duration to nodes.
    # Split each edge once to preserve distinct lags from the same producer.
    bound = pipe["macro_bound"]
    nodes = {str(w["id"]): dict(id=str(w["id"]), after=[]) for w in bound["windows"]}
    links = []
    for j, e in enumerate(bound["edges"]):
        src, dst, key = str(e["source"]), str(e["target"]), f"lag{j}"
        nodes[key] = dict(id=key, cycles=e["lag"], after=[src])
        if e["distance"]:
            links.append({"from": key, "to": dst, "distance": e["distance"]})
        else:
            nodes[dst]["after"].append(key)
    return dag([*nodes.values(), dict(id="resource", work=bound["services"])], recurrences=links)


def resources(profile, b, source):
    usage = metadata(source)
    usage["lds"] = int(re.search(r"\.group_segment_fixed_size:\s+(\d+)", source)[1])
    require(usage["lds"] == b.cand["lds"], "static LDS mismatch")
    r = residency(profile, b.pipe["waves_per_tg"], grid=b.pipe["grid"], **usage)
    require(r["capacity"] > 0, "no resident workgroup")
    return dict(**r, declared=usage)


def stream(p, loop, bk):
    positions = loop["positions"]
    active = set(positions)
    decoded = {}
    pc = 0
    for i, x in enumerate(p.code):
        if i in active:
            decoded[i] = decode(x.text, pc, dep_mode=x.dep_mode)
            pc += decoded[i].size
        else:
            # Unexecuted prologue/alternate arms still occupy instruction space.
            pc += encoded_size(x.text)
    code = []
    for i, nxt in zip(positions, positions[1:] + positions[:1]):
        x = decoded[i]
        if x.unit == "branch":
            target = p.labels[x.text.split()[-1]]
            require(nxt == target or (x.op != "s_branch" and nxt == i + 1), "broken dynamic branch")
            x = decode(x.text, x.pc, nxt == target, dep_mode=x.dep_mode)
        else:
            require(nxt == i + 1, "broken dynamic path")
        code.append(x)
    require(
        sum(x.unit == "matrix" for x in code) == loop["period"] * loop["wmma_per_tile"],
        "steady WMMA count",
    )
    return code


def predict(profile, p, loops, bk, grid, cache):
    paths = []
    try:
        require(grid <= profile["wgp"], "multiple groups per WGP not modeled")
        for loop in loops:
            code = stream(p, loop, bk)
            for n in (8, 16):
                result = simulate(
                    profile,
                    code,
                    waves=loop["waves"],
                    groups=1,
                    active_wgps=grid,
                    steps=loop["period"],
                    iterations=n,
                    cache=cache,
                )
                if result["converged"]:
                    break
            require(result["converged"], "non-converged path")
            scenarios = {}
            for scenario, level, ordered in [
                ("ordered_lds_dispatch", cache, True),
                ("alternate_cache", "DRAM" if cache != "DRAM" else "GL2", False),
            ]:
                alt = simulate(
                    profile,
                    code,
                    waves=loop["waves"],
                    groups=1,
                    active_wgps=grid,
                    steps=loop["period"],
                    iterations=n,
                    cache=level,
                    ordered_lds_dispatch=ordered,
                )
                scenarios[scenario] = dict(
                    cache=level, converged=alt["converged"], sclk_per_k=alt["period"] / bk
                )
            paths.append(
                dict(
                    name=loop["name"],
                    scenarios=scenarios,
                    entry_pc=code[0].pc,
                    steps=loop["period"],
                    iterations=n,
                    stream_sha256=digest(code),
                    counts=dict(Counter(x.unit for x in code)),
                    **{k: v for k, v in result.items() if k not in ("events", "status")},
                )
            )
        require(paths and all(x["converged"] for x in paths), "non-converged path")
        return dict(
            status="experimental",
            cache=cache,
            paths=paths,
            scope="homogeneous_wave_proxy" if len(paths) > 1 else "single_tg",
            sclk_per_k=max(x["period"] for x in paths) / bk,
        )
    except ValueError as e:
        return dict(status="unranked", reason=str(e), paths=paths, cache=cache)
