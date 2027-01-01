"""Run a fresh flat-ISA experiment outside the delivery tree."""

import argparse
import fcntl
import json
import os
from pathlib import Path
from random import Random
from statistics import median
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1]), str(ROOT / "S1_design")]
from S3_asm.lower import admit, flat_program
from S3_asm.predict import stream
from S3_asm.static_search import StaticPaths, readback
from asm_opt_plugin.mapping import mapping_for
from asm_opt_plugin.semantics import check
from asm_opt_plugin.evaluator import build_host
from asm_opt.analysis import dependencies
from asm_opt.core import read, require, save, sha, digest, new
from asm_opt.frontend import parse
from asm_opt.harness import build, check_binary
from asm_opt.micro.proof import certify
from asm_opt.quality import quality
from asm_opt.reorder import edit
from gpu_sim.profile import load
from gpu_sim.engine import simulate
from gpu_sim.fast import Model
from gpu_sim.api import model_id
from asm_opt_plugin.static_search import shortlist
from asm_opt.micro.domain import Domain
from asm_opt.micro.scoped import focus
from asm_opt.micro.neighborhood import Limits, PRESETS

KS = (768, 1536, 2304)
M, N = 576, 768
SEED = 21100


def freeze(root, plan, limit, limits, only=None, seed=SEED, sweep=False, infer_groups=False):
    new(root)
    data = read(plan)
    bundle = plan.resolve().parent.parent
    portable = (bundle / "manifest.json").exists()
    if portable:
        from workflow.bundle import verify
        require(plan.resolve() == bundle / "design/plan.json", "wrong bundle plan")
        verify(bundle)
    else:
        from workflow.handoff import baselines
        baselines(plan)
    device = load()
    frozen = dict(
        plan=sha(plan),
        model=model_id(),
        profile=digest(device),
        fast_model=sha(ROOT.parents[1] / "gpu_sim/fast/__init__.py"),
        seed=seed,
        limits=vars(limits),
        ks=KS,
        limit=limit,
        sweep=sweep,
        infer_groups=infer_groups,
        panels=[],
    )
    require(not only or only in data["validation_order"], "unknown design")
    for symbol in data["validation_order"]:
        if only and symbol != only:
            continue
        b = admit(plan, data, symbol)
        name = b.cand["kernel_symbol"]
        base = bundle / "candidates" / symbol if portable else ROOT
        if portable:
            from S3_asm import gpu_baseline
            gpu_baseline.check(b.cand, base)
        src = base / "asm/kernels" / name
        p = parse(src.with_suffix(".s").read_text())
        m = mapping_for(p, b, read(src.with_suffix(".semantic.json")))
        fp = src.with_suffix(".flat.s")
        f = flat_program(p, fp.read_text())
        ids = list(range(len(p.code)))
        ctx = StaticPaths(m, ids)
        loops = ctx.loops()
        scopes = ctx.sync_scopes()
        graph = dependencies(f, ctx.constraints(f))
        folder = new(root / symbol)
        t = perf_counter()
        pool, stats = shortlist(
            f,
            graph,
            ctx.allowed,
            seed,
            device,
            "GL2",
            scopes,
            loops,
            limits,
            b,
            () if infer_groups else ctx.operation_groups(),
        )
        if sweep:
            require(limits.structural_hints, "sweep needs structural hints")
            domain = Domain(f, graph, ctx.allowed, scopes, () if infer_groups else ctx.operation_groups(),
                            free_reads=limits.free_reads, free_matrix=limits.free_matrix)
            pool = focus(
                f, graph, scopes, ctx.allowed, loops,
                Model(device, waves=b.pipe["waves_per_tg"], cache="GL2", allow_shared_simd_proxy=True),
                pool, stats, limit, domain, limits.relaxation == "strict"
            )
            require(len(pool) >= 3, "no eligible ordered run around detailed leader")
        stats["search_seconds"] = perf_counter() - t
        panel = dict(
            symbol=symbol,
            name=name,
            slots=b.slots,
            tile=b.pipe["block_mnk"][:2],
            shape=[b.cand["problem"][x] for x in ("m","n")],
            active_wgps=b.pipe["grid"],
            bk=b.bk,
            threads=b.cand["threads"],
            lds=b.cand["lds"],
            source=sha(fp),
            stats=stats,
            rows=[],
            rejected=[],
        )
        for row in pool:
            order, fixes = edit(len(ids), row["actions"], "L2", [])
            require(not fixes and digest(order) == row["id"], "order drift")
            try:
                proof = (
                    certify(f, graph, order, {}, ctx.allowed, wait_level=1, scopes=scopes)
                    if order != ids
                    else {}
                )
                proof["paths"] = digest(check(m, order))
                text = f.render(order) if order != ids else f.source
                child = readback(p, text, order)
            except ValueError as exc:
                panel["rejected"].append(dict(id=row["id"], family=row["family"], reason=str(exc)))
                continue
            index = len(panel["rows"])
            dest = folder / str(index)
            binary = build(dest, text, name, order)
            if index == 0:
                anchor = binary
                require(binary["source"] == sha(fp), "baseline drift")
            check_binary(anchor, binary, {})
            save(dest / "proof.json", proof)
            t = perf_counter()
            details = [
                simulate(
                    device,
                    stream(child, l, b.bk),
                    steps=l["period"],
                    waves=b.pipe["waves_per_tg"],
                    cache="GL2",
                    active_wgps=panel["active_wgps"],
                    iterations=8,
                )
                for l in loops
            ]
            row.update(
                index=index,
                co=binary["co"],
                source=binary["source"],
                detail=max(r["period"] for r in details),
                detail_ok=all(r["converged"] for r in details),
                detail_seconds=perf_counter() - t,
                warnings=[r["warnings"] for r in details],
            )
            panel["rows"].append(row)
            if len(panel["rows"]) == limit:
                break
        require(len(panel["rows"]) >= 3, "insufficient verified schedules")
        panel["pick"] = min(
            (r for r in panel["rows"] if r["converged"]),
            key=lambda r: (r["steady"], r["fast"], r["id"]),
        )["index"]
        panel["detail_pick"] = min(
            (r for r in panel["rows"] if r["detail_ok"]),
            key=lambda r: (r["detail"], r["index"] != 0, r["id"]),
        )["index"]
        frozen["panels"].append(panel)
        print(symbol, stats, [(r["family"], round(r["steady"])) for r in panel["rows"]], flush=True)
    save(root / "freeze.json", frozen)
    print(sha(root / "freeze.json"))


def call(host, root, panel, row, mode, ks, sequence):
    base = root / panel["symbol"] / "0/kernel.co"
    co = root / panel["symbol"] / str(row["index"]) / "kernel.co"
    require(sha(base) == panel["rows"][0]["co"] and sha(co) == row["co"], "CO drift")
    args = [
        host,
        mode,
        base,
        co,
        panel["name"],
        panel["threads"],
        panel["lds"],
        0,
        *panel.get("tile", [96, 96]),
        panel["bk"],
    ]
    m, n = panel.get("shape", [M, N])
    lines = [f"{m} {n} {k} {k} {k} {n} rcr 192 {sequence}" for k in ks]
    if mode == "verify":
        bm, bn = panel.get("tile", [96, 96])
        lines.append(f"{bm} {bn} 768 776 776 {bn+8} rcr 1 0")
    out = subprocess.check_output(
        list(map(str, args)), input="\n".join(lines) + "\n", text=True, timeout=180, cwd=root
    )
    result = [json.loads(line) for line in out.splitlines() if line.startswith(("{", "[["))]
    info = result[0]
    require(
        info["co"] == row["co"]
        and info["base"] == panel["rows"][0]["co"]
        and len(result) == 1 + len(lines),
        "host response",
    )
    return result


def measure(root, expected):
    require(sha(root / "freeze.json") == expected, "freeze mismatch")
    frozen = read(root / "freeze.json")
    require(frozen["ks"] == list(KS), "shape drift")
    work = new(root / "measurement")
    host = build_host(work)
    rng = Random(SEED)
    tasks = [(p, r) for p in frozen["panels"] for r in p["rows"]]
    for p, r in tasks:
        result = call(host, root, p, r, "verify", KS, "0")
        require(
            all(
                x["verification"]["passed"] and x["verification"]["mode"] == "full"
                for x in result[1:]
            ),
            "incomplete verification",
        )
        save(work / (r["id"] + ".verify.json"), result)
        print("verified", p["slots"], r["index"], flush=True)
    for rep in range(4):
        rng.shuffle(tasks)
        for p, r in tasks:
            ks = list(KS)
            rng.shuffle(ks)
            info, *samples = call(
                host, root, p, r, "pairs", ks, "01101001" if rep % 2 == 0 else "10010110"
            )
            save(work / (r["id"] + f".{rep}.json"), dict(zip(ks, samples)))
        print("pass", rep, flush=True)
    report(root)


def report(root):
    work = root / "measurement"
    result = read(root / "freeze.json")
    for p in result["panels"]:
        for r in p["rows"]:
            rates = []
            ratios = []
            for rep in range(4):
                times = read(work / (r["id"] + f".{rep}.json"))
                points = [[median(x[i] for x in times[str(k)]) for k in KS] for i in (0, 1)]
                delta = [pts[-1] - pts[0] for pts in points]
                require(min(delta) > 0, "invalid timing")
                m, n = p.get("shape", [M, N])
                rates.append(2 * m * n * (KS[-1] - KS[0]) / delta[1] / 1e6)
                ratios.append(delta[1] / delta[0])
            r.update(tflops=median(rates), ratios=ratios, ratio=median(ratios), passes=rates)
        obs = [r["ratio"] if r["index"] else 1.0 for r in p["rows"]]
        p["quality"] = {
            key: quality(obs, [r[key] for r in p["rows"]]) for key in ("fast", "steady", "detail")
        }
        print(
            p["slots"],
            p["pick"],
            [(r["family"], round(r["tflops"], 2), round(r["ratio"], 4)) for r in p["rows"]],
        )
    save(root / "report.json", result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["freeze", "measure", "report"])
    cli.add_argument("out", type=Path)
    cli.add_argument("--plan", type=Path, default=ROOT / "S5_isaOpt/out/offline/design/plan.json")
    cli.add_argument("--limit", type=int, default=10)
    cli.add_argument("--gpu", action="store_true")
    cli.add_argument("--expected")
    cli.add_argument("--mode", choices=PRESETS, default="standard")
    cli.add_argument("--limits", type=Path)
    cli.add_argument("--symbol")
    cli.add_argument("--sweep", action="store_true")
    cli.add_argument("--infer-groups", action="store_true")
    cli.add_argument("--seed", type=int, default=SEED)
    a = cli.parse_args()
    root = a.out.resolve()
    if a.action == "freeze":
        require(3 <= a.limit <= 512, "invalid limit")
        freeze(
            root,
            a.plan.resolve(),
            a.limit,
            Limits.preset(a.mode, **(read(a.limits) if a.limits else {})),
            a.symbol,
            a.seed,
            a.sweep,
            a.infer_groups,
        )
    elif a.action == "measure":
        require(a.gpu and a.expected, "need --gpu and --expected")
        with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            measure(root, a.expected)
    else:
        report(root)
