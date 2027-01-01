#!/usr/bin/env python3
"""Sample gfx1100 shader and memory clocks under several loads.

The reference frequencies are the driver's maximums: KFD
max_engine_clk_fcompute for sclk, and amd-smi mem_0 max_clk for mclk.
Live values come from amd-smi metric. A percentage above 100 is possible
when the sampled clock exceeds the recorded maximum.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(ROOT, ".build")


def tool(name: str) -> str:
    rocm = os.environ.get("ROCM_PATH", "/opt/rocm")
    for path in (os.path.join(rocm, "bin", name), shutil.which(name) or ""):
        if path and os.access(path, os.X_OK):
            return path
    raise SystemExit(f"cannot find {name}")


def kfd_sclk() -> int:
    for ndir in sorted(glob.glob("/sys/class/kfd/kfd/topology/nodes/*")):
        props = {}
        try:
            lines = open(os.path.join(ndir, "properties"), encoding="utf-8")
        except OSError:
            continue
        for line in lines:
            parts = line.split(None, 1)
            if len(parts) == 2:
                props[parts[0]] = parts[1].strip()
        if props.get("gfx_target_version") == "110000":
            return int(props.get("max_engine_clk_fcompute", "0"))
    raise SystemExit("no gfx1100 KFD node")


def smi(args: list[str]) -> dict:
    proc = subprocess.run([tool("amd-smi"), *args, "--json"], capture_output=True, text=True, timeout=8)
    if proc.returncode or not proc.stdout.strip():
        return {}
    data = json.loads(proc.stdout)
    gpus = data.get("gpu_data", [])
    return gpus[0] if gpus else {}


def value(obj, *keys):
    cur = obj
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    if isinstance(cur, dict) and "value" in cur:
        cur = cur["value"]
    return cur if isinstance(cur, (int, float)) else None


def sample() -> dict:
    gpu = smi(["metric", "-g", "0"])
    return {"sclk": value(gpu, "clock", "gfx_0", "clk"), "mclk": value(gpu, "clock", "mem_0", "clk")}


def compile_load() -> str:
    os.makedirs(BUILD, exist_ok=True)
    exe = os.path.join(BUILD, "load")
    proc = subprocess.run([tool("hipcc"), "-O3", "--offload-arch=gfx1100", "-mno-wavefrontsize64",
                           os.path.join(ROOT, "load.hip"), "-o", exe], capture_output=True, text=True)
    if proc.returncode:
        raise SystemExit(proc.stderr)
    return exe


def watch(cmd: list[str], seconds: float | None = None) -> list[dict]:
    env = os.environ.copy()
    env["HIP_VISIBLE_DEVICES"] = env.get("HIP_VISIBLE_DEVICES", "0")
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    rows = []
    start = time.time()
    while proc.poll() is None and (seconds is None or time.time() - start < seconds):
        rows.append(sample())
        time.sleep(0.15)
    err = proc.communicate()[1]
    if proc.returncode:
        raise SystemExit(err)
    return rows


def summary(rows: list[dict], key: str) -> tuple[float | None, float | None, float | None]:
    vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    if not vals:
        return None, None, None
    return min(vals), sum(vals) / len(vals), max(vals)


def show(name: str, rows: list[dict], sclk_max: float, mclk_max: float) -> None:
    for key, limit in (("sclk", sclk_max), ("mclk", mclk_max)):
        lo, avg, hi = summary(rows, key)
        if hi is None:
            print(f"  {name:<10} {key:<5} no sample")
            continue
        print(f"  {name:<10} {key:<5} min {lo:7.0f}  avg {avg:7.0f}  max {hi:7.0f} MHz"
              f"   theoretical {limit:.0f}   {100.0 * hi / limit:5.1f}%")


def main() -> int:
    exe = compile_load()
    gpu = smi(["metric", "-g", "0"])
    sclk_max = value(gpu, "clock", "gfx_0", "max_clk") or float(kfd_sclk())
    mclk_max = value(gpu, "clock", "mem_0", "max_clk") or 0.0
    kfd_max = kfd_sclk()
    print("gfx1100 clocks")
    print(f"theoretical sclk {sclk_max:.0f} MHz   source: amd-smi metric gfx_0 max_clk"
          f" (KFD max_engine_clk_fcompute {kfd_max} MHz)")
    print(f"theoretical mclk {mclk_max:.0f} MHz   source: amd-smi metric mem_0 max_clk")
    print("This mclk is the reported memory clock, not the 16x GDDR6 pin rate.")
    print("Live samples: amd-smi metric -g 0, about four times a second.")
    print()
    cases = [
        ("idle", None),
        ("light", [exe, "fma", "1"]),
        ("medium", [exe, "fma", "48"]),
        ("heavy", [exe, "fma", "384"]),
        ("memory", [exe, "read"]),
    ]
    for name, cmd in cases:
        if cmd is None:
            rows = []
            end = time.time() + 2.0
            while time.time() < end:
                rows.append(sample())
                time.sleep(0.15)
        else:
            rows = watch(cmd)
        show(name, rows, float(sclk_max), float(mclk_max))
        print(f"    samples {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
