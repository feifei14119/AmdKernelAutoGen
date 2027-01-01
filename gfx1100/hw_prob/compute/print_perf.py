#!/usr/bin/env python3
"""Measure gfx1100 sustained throughput and print it next to the architectural peak.

Peak formula (same model as amdgpu-asm-tool hwprobe/hierarchy):

    TFLOPS = simd_count * lanes * flops_per_lane_per_cycle * clock_GHz / 1000

lanes is 32 on RDNA3. clock is KFD max_engine_clk_fcompute, the boost cap,
not the clock sampled during the run. WMMA has no published
"one instruction per SIMD per cycle" rate, so its peak column is omitted.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys


ROOT = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(ROOT, ".build")


def tool(name: str) -> str:
    rocm = os.environ.get("ROCM_PATH", "/opt/rocm")
    for path in (os.path.join(rocm, "bin", name), os.path.join(rocm, "llvm", "bin", name), shutil.which(name) or ""):
        if path and os.access(path, os.X_OK):
            return path
    sys.exit(f"cannot find {name}")


def kfd_gfx1100() -> dict:
    root = "/sys/class/kfd/kfd/topology/nodes"
    for ndir in sorted(glob.glob(os.path.join(root, "*"))):
        props = {}
        path = os.path.join(ndir, "properties")
        try:
            lines = open(path, encoding="utf-8")
        except OSError:
            continue
        for line in lines:
            parts = line.split(None, 1)
            if len(parts) == 2:
                props[parts[0]] = parts[1].strip()
        version = int(props.get("gfx_target_version", "0") or 0)
        if version // 10000 != 11 or (version // 100) % 100 != 0:
            continue
        simd = int(props["simd_count"])
        simd_per_cu = int(props.get("simd_per_cu", "2") or 2)
        return {
            "path": path,
            "node": int(os.path.basename(ndir)),
            "simd": simd,
            "cu": simd // simd_per_cu,
            "simd_per_cu": simd_per_cu,
            "clock_mhz": int(props.get("max_engine_clk_fcompute", "0") or 0),
            "wave": int(props.get("wave_front_size", "32") or 32),
        }
    sys.exit("no gfx1100 KFD node")


def compile_bench() -> str:
    os.makedirs(BUILD, exist_ok=True)
    exe = os.path.join(BUILD, "bench")
    src = os.path.join(ROOT, "bench.hip")
    cmd = [tool("hipcc"), "-O3", "--offload-arch=gfx1100", "-mno-wavefrontsize64", src, "-o", exe]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        sys.exit(proc.returncode)
    return exe


def run_bench(exe: str) -> tuple[dict, list[dict]]:
    env = os.environ.copy()
    # Keep the iGPU out of the process. The binary still checks gcnArchName.
    env["HIP_VISIBLE_DEVICES"] = env.get("HIP_VISIBLE_DEVICES", "0")
    proc = subprocess.run([exe], capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        sys.exit(proc.returncode)
    device = None
    rows = []
    for line in proc.stdout.splitlines():
        if line.startswith("DEVICE "):
            device = json.loads(line[len("DEVICE ") :])
        elif line.startswith("RESULT "):
            rows.append(json.loads(line[len("RESULT ") :]))
    if not device or not rows:
        sys.stderr.write(proc.stdout + proc.stderr)
        sys.exit("benchmark produced no results")
    return device, rows


# ops per lane per cycle, assuming the instruction issues every cycle on every SIMD.
# dual-issue is two FP32 FMACs in one VOPD instruction. Packed FP16 FMA is two
# FMAs per lane. dot4 is counted as 8 integer ops (4 mul + 4 add) per lane.
PEAK = {
    "fp32_fma": 2.0,
    "fp32_dual": 4.0,
    "fp16_pk": 4.0,
    "int8_dot4": 8.0,
}

LABEL = {
    "fp32_fma": "FP32 FMA, 1 issue",
    "fp32_dual": "FP32 dual-issue FMAC",
    "fp16_pk": "FP16 packed FMA",
    "int8_dot4": "INT8 dot4",
    "wmma_f16": "WMMA FP16 16x16x16",
    "wmma_bf16": "WMMA BF16 16x16x16",
    "wmma_i8": "WMMA INT8 16x16x16",
}

UNIT = {
    "int8_dot4": "TOPS",
    "wmma_i8": "TOPS",
}


def main() -> int:
    spec = kfd_gfx1100()
    device, rows = run_bench(compile_bench())
    if "--json" in sys.argv[1:]:
        print(json.dumps({"device": device, "clock_MHz": spec["clock_mhz"], "rows": rows}))
        return 0
    lanes = 32
    clk = spec["clock_mhz"] / 1000.0
    print(f"{device['name']}  {device['arch']}  HIP device {device['index']}")
    print(f"KFD node {spec['node']}: {spec['simd']} SIMD, {spec['cu']} CU, "
          f"{spec['simd_per_cu']} SIMD/CU, wave{spec['wave']}")
    print(f"boost clock {spec['clock_mhz']} MHz   source: {spec['path']} max_engine_clk_fcompute")
    print(f"HIP multiprocessors {device['multiprocessor']} (WGP, not CU), warp {device['warp']}")
    print()
    print("Peak = SIMD count x 32 lanes x ops/lane/cycle x boost_GHz / 1000.")
    print("That is the hwprobe VALU model: one VALU instruction issued per SIMD per cycle,")
    print("or two FP32 FMACs when the instruction is VOPD. It is not a measured clock.")
    print("WMMA peak is left blank: 8192 ops/instruction is the math, not an issue rate.")
    print("Measured is the best of 3 full-chip runs, hipEvent wall time, HIP_VISIBLE_DEVICES selects the GPU.")
    print("single-wave cycles/inst uses HW_REG_SHADER_CYCLES (low 20 bits) on one wave.")
    print()
    print("acc RAW is the single-wave interval when every instruction updates the same accumulator (GFX cycles).")
    print(f"{'op':<24} {'ISA':<28} {'measured':>10} {'peak':>10} {'%':>7} {'cyc/inst':>8} {'acc RAW':>8}")
    for row in rows:
        unit = UNIT.get(row["op"], "TFLOPS")
        rate = PEAK.get(row["op"])
        peak = spec["simd"] * lanes * rate * clk / 1000.0 if rate else None
        pct = 100.0 * row["measured"] / peak if peak else None
        peak_s = f"{peak:8.2f}" if peak else "       -"
        pct_s = f"{pct:6.1f}" if pct else "     -"
        acc = f"{row['acc_reuse_cycles']:8.2f}" if "acc_reuse_cycles" in row else "       -"
        print(f"{LABEL[row['op']]:<24} {row['isa']:<28} {row['measured']:8.2f} {unit:<5} "
              f"{peak_s} {pct_s} {row['single_wave_cycles_per_inst']:8.2f} {acc}")
        print(f"    grid {row['grid']} x {row['block']}  iters {row['iters']}  {row['ms']:.1f} ms  "
              f"ops/inst/wave {row['ops_per_inst']:.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
