#!/usr/bin/env python3
"""Print gfx1100 device-memory bandwidth across size, access, layout, and engine.

GB/s is decimal (1e9). Copy counts both the read and the write. The peak is
the GDDR6 bus: KFD mem_clk_max is the base clock, and the pin rate is 16 times
that. PCIE is intentionally absent.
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
    for path in (os.path.join(rocm, "bin", name), shutil.which(name) or ""):
        if path and os.access(path, os.X_OK):
            return path
    sys.exit(f"cannot find {name}")


def kfd() -> dict:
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
        if props.get("gfx_target_version") != "110000":
            continue
        banks = []
        for mdir in glob.glob(os.path.join(ndir, "mem_banks", "*")):
            mp = {}
            for line in open(os.path.join(mdir, "properties"), encoding="utf-8"):
                parts = line.split(None, 1)
                if len(parts) == 2:
                    mp[parts[0]] = parts[1].strip()
            banks.append(mp)
        return {"node": int(os.path.basename(ndir)), "props": path, "banks": banks}
    sys.exit("no gfx1100 KFD node")


def mib(n: int) -> str:
    return f"{n / (1 << 20):.0f} MiB"


def main() -> int:
    spec = kfd()
    os.makedirs(BUILD, exist_ok=True)
    exe = os.path.join(BUILD, "bench")
    cmd = [tool("hipcc"), "-O3", "--offload-arch=gfx1100", "-mno-wavefrontsize64",
           os.path.join(ROOT, "bench.hip"), "-o", exe]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode:
        sys.stderr.write(proc.stderr)
        return proc.returncode
    env = os.environ.copy()
    env["HIP_VISIBLE_DEVICES"] = env.get("HIP_VISIBLE_DEVICES", "0")
    proc = subprocess.run([exe], capture_output=True, text=True, env=env)
    if proc.returncode:
        sys.stderr.write(proc.stderr)
        return proc.returncode
    device = None
    alloc = None
    rows = []
    for line in proc.stdout.splitlines():
        kind, _, payload = line.partition(" ")
        if kind == "DEVICE":
            device = json.loads(payload)
        elif kind == "ALLOC":
            alloc = json.loads(payload)
        elif kind == "ROW":
            rows.append(json.loads(payload))
    if not device or not rows:
        sys.stderr.write(proc.stdout)
        return 1
    if "--json" in sys.argv[1:]:
        print(json.dumps({"device": device, "rows": rows}, allow_nan=False))
        return 0
    bank = spec["banks"][0]
    width = int(bank["width"])
    clk = int(bank["mem_clk_max"])
    pin_gbps = clk * 16 / 1000.0
    dram_peak = pin_gbps * width / 8.0
    print(f"{device['name']}  {device['arch']}  HIP device {device['index']}")
    print(f"VRAM {int(bank['size_in_bytes']) / (1 << 30):.2f} GiB, {width}-bit, mem_clk_max {clk} MHz")
    print(f"source: {spec['props'].rsplit('/', 1)[0]}/mem_banks")
    print(f"Theoretical DRAM bandwidth {dram_peak:.1f} GB/s = {clk} MHz x 16 x {width}/8.")
    print("Source: KFD mem_clk_max and mem_banks width. GDDR6 pin rate is 16x the base clock.")
    print("Every row uses that same peak. The percentage is measured traffic divided by it.")
    print("GL2 and Infinity Cache can exceed 100%. A wide stride moves fewer bytes, so its percentage falls.")
    print("GB/s uses 1e9. Copy counts the read and the write. PCIE is not measured.")
    if alloc:
        print(f"Buffers: {mib(alloc['bytes'])} each, {mib(alloc['free'])} free when allocated.")
    print()
    groups = [
        ("gl2", "1-4 MiB, 16 B contiguous. Repeated so the launch is not the measurement. Fits in the 6 MiB GL2."),
        ("infinity", "16-64 MiB, 16 B contiguous. Larger than GL2, inside the 96 MiB Infinity Cache."),
        ("dram", "256 MiB and the large buffer, 16 B contiguous. Misses Infinity Cache."),
        ("width", "Access width at 256 MiB. 4/8/16 B is one lane's global_load or global_store."),
        ("granularity", "Threads per workgroup at 256 MiB, 16 B contiguous reads."),
        ("stride", "Byte stride between lanes' 16 B reads. 16 is contiguous; larger strides skip bytes."),
        ("align", "First-byte offset of a 16 B contiguous read, 256 MiB buffer."),
        ("dma", "hipMemcpy device-to-device or hipMemset. Engine is SDMA, not a compute kernel."),
    ]
    for key, note in groups:
        got = [r for r in rows if r["group"] == key]
        if not got:
            continue
        print(note)
        print(f"  {'op':<6} {'engine':<7} {'bytes':>8} {'width':>5} {'threads':>7} {'stride':>6} {'align':>5} "
              f"{'measured':>9} {'theoretical':>12} {'%':>7}")
        for r in got:
            print(f"  {r['op']:<6} {r['engine']:<7} {mib(r['bytes']):>8} {r['width']:5} {r['threads']:7} "
                  f"{r['stride']:6} {r['align']:5} {r['gbps']:9.1f} {dram_peak:12.1f} "
                  f"{100.0 * r['gbps'] / dram_peak:7.1f}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
