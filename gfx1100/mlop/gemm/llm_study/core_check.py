"""Diagnostic only. Use the isolated single-residency timer for <= one TG/WGP."""
import argparse
import json
from pathlib import Path
from statistics import median
from subprocess import run
from tempfile import TemporaryDirectory
from time import sleep

from asm_opt_plugin import measure_core as timer


def measure(root, dest, reps, extra=None):
    plan = json.loads((root / "design/plan.json").read_text())
    p, hw = plan["problem"], plan["profile"]
    m, n, k = [p[key] for key in "mnk"]
    if (p["dtype"], p["layout"], p["ld"]) != ("fp16", "rcr", [k, k, n]):
        raise ValueError("timer needs unpadded FP16 RCR")
    ring = max(128, timer.rotation(m, n, hw, k)["copies"])
    records = []
    with TemporaryDirectory() as work:
        tmp = Path(work)
        host = tmp / "clock"
        run([timer.ROCM/"bin/hipcc", "-O3", "--offload-arch=gfx1100",
             Path(timer.__file__).with_suffix(".cpp"), "-o", host], check=True)
        for c in plan["candidates"]:
            sym, name, ir = c["symbol"], c["kernel_symbol"], c["frozen_ir"]
            if sym not in plan["validation_order"] or extra and extra[0] != sym:
                continue
            grid, waves = ir["grid"], ir["waves_per_tg"]
            if grid > timer.WGPS:
                records.append(dict(symbol=sym, grid=grid, skipped="multi-TG/WGP"))
                continue
            folder = root / "candidates" / sym / "asm/kernels"
            source = Path(extra[1]) if extra else folder / (name + ".flat.s")
            build = timer.build(tmp, source.read_text(), sym, m, n, name)
            cmd = f"0 {name} {m} {n} {ring} {sym}.co {sym}.clock.co {k} {waves} {grid}\n"
            sleep(.005)
            r = run([host, str(reps), "37", "--geometry"], input=cmd, text=True,
                    cwd=tmp, stdout=-1, check=True)
            groups = {}
            for line in r.stdout.splitlines():
                _, _, dispatch, tg, wave, _, _, _, _, cycles = map(int, line.split(","))
                groups.setdefault((dispatch, tg), {})[wave] = cycles
            if len(groups) != reps*grid or any(len(g) != waves for g in groups.values()):
                raise ValueError("incomplete clock samples")
            elapsed = median(max(g.values()) for g in groups.values())
            # Useful WMMA work relative to calibrated issue throughput, not a hardware counter.
            inst = m*n*k//(16**3*grid*waves)
            active = min(hw["simds_per_wgp"], waves)
            busy = inst*hw["wmma_issue_cycles"]*waves/(active*elapsed)
            row = dict(symbol=sym, grid=grid, waves=waves, samples=reps, ring=ring,
                       cycles=elapsed, wmma_per_wave=inst, active_simd_peak_fraction=busy,
                       chip_peak_fraction=busy*active*grid/(hw["simds_per_wgp"]*hw["wgp"]), **build)
            records.append(row)
            print(sym, elapsed, busy, flush=True)
    dest.write_text(json.dumps(records, indent=2)+"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("baseline", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--optimized", nargs=2, metavar=("SYMBOL", "SOURCE"))
    cli.add_argument("--reps", type=int, default=11)
    args = cli.parse_args()
    measure(args.baseline, args.output, args.reps, args.optimized)
