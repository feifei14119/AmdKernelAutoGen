#!/usr/bin/env python3
"""Print gfx1100 LDS size, bank behavior, and measured throughput.

Static sizes come from KFD lds_size_in_kb and HIP shared-memory attributes.
Bank count is inferred from ds_read_b32 stride: on a 32-bank x 4-byte LDS,
stride 4 is conflict-free and stride 128 puts all 32 lanes on one bank.
"""

from __future__ import annotations

import argparse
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
        version = int(props.get("gfx_target_version", "0") or 0)
        if version != 110000:
            continue
        simd = int(props["simd_count"])
        per = int(props.get("simd_per_cu", "2") or 2)
        return {
            "path": path,
            "node": int(os.path.basename(ndir)),
            "cu": simd // per,
            "lds_kb": int(props.get("lds_size_in_kb", "0") or 0),
            "wave": int(props.get("wave_front_size", "32") or 32),
        }
    sys.exit("no gfx1100 KFD node")


def run() -> dict:
    os.makedirs(BUILD, exist_ok=True)
    exe = os.path.join(BUILD, "bench")
    cmd = [tool("hipcc"), "-O3", "--offload-arch=gfx1100", "-mno-wavefrontsize64",
           os.path.join(ROOT, "bench.hip"), "-o", exe]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode:
        sys.stderr.write(proc.stderr)
        sys.exit(proc.returncode)
    env = os.environ.copy()
    env["HIP_VISIBLE_DEVICES"] = env.get("HIP_VISIBLE_DEVICES", "0")
    proc = subprocess.run([exe], capture_output=True, text=True, env=env)
    if proc.returncode:
        sys.stderr.write(proc.stderr)
        sys.exit(proc.returncode)
    out = {"device": None, "cap": None, "lat": None, "chip": None, "conc": [], "stride": [],
           "wave": [], "barrier": [], "stream": [], "completion": []}
    for line in proc.stdout.splitlines():
        kind, _, payload = line.partition(" ")
        key = kind.lower()
        if key not in out:
            continue
        obj = json.loads(payload)
        if isinstance(out[key], list):
            out[key].append(obj)
        else:
            out[key] = obj
    if not out["device"] or not out["cap"]:
        sys.stderr.write(proc.stdout)
        sys.exit("no LDS results")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit the measured samples and compiler version")
    if parser.parse_args().json:
        compiler = subprocess.check_output([tool("hipcc"), "--version"], text=True).strip()
        print(json.dumps({"compiler": compiler, "samples": run()}))
        return 0
    spec = kfd()
    data = run()
    dev = data["device"]
    print(f"{dev['name']}  {dev['arch']}  HIP device {dev['index']}")
    print(f"KFD node {spec['node']}: lds_size_in_kb={spec['lds_kb']}  CU={spec['cu']}  wave{spec['wave']}")
    print(f"source: {spec['path']}")
    print(f"HIP sharedMemPerBlock {dev['shared_per_block'] // 1024} KiB, "
          f"maxSharedMemoryPerMultiprocessor {dev['shared_per_mp'] // 1024} KiB")
    print(f"HIP attribute block {dev['attr_block'] // 1024} KiB, per multiprocessor {dev['attr_mp'] // 1024} KiB")
    print(f"HIP multiprocessors {dev['mp']} are WGPs. KFD LDS is per CU, so one WGP has {spec['lds_kb'] * 2} KiB.")
    print()
    print(f"Largest workgroup LDS that read back correctly: {data['cap']['max_wg_bytes'] // 1024} KiB")
    print("source: launch with dynamic shared memory, write/read first, middle, and last 256 words")
    print()
    print("Concurrent workgroups while holding LDS (spin so they overlap):")
    print(f"  {'request':>8} {'alive WGs':>10} {'WG / WGP':>10} {'KiB / WGP':>10}")
    for row in data["conc"]:
        print(f"  {row['kb']:6} KiB {row['max_wgs']:10} {row['per_mp']:10.2f} {row['kb_per_mp']:10.1f}")
    print("KiB/WGP is request * (alive WGs / HIP multiprocessors). It estimates resident LDS,")
    print("not a second copy. 64 KiB leaves 2 workgroups per WGP, one per CU.")
    print()
    print("One wave, ds_read_b32, 16 independent reads then s_waitcnt lgkmcnt(0).")
    print("Address is lane * stride. Timer is HW_REG_SHADER_CYCLES, low 20 bits.")
    base = next((r["cycles_per_inst"] for r in data["stride"] if r["stride"] == 4), None)
    print(f"  {'stride':>8} {'cyc/inst':>10} {'vs stride 4':>12}")
    for row in data["stride"]:
        delta = row["cycles_per_inst"] / base if base else 0
        print(f"  {row['stride']:6} B {row['cycles_per_inst']:10.2f} {delta:11.2f}x")
    if data["lat"]:
        print(f"Serial ds_read_b32 latency, wait after every read: {data['lat']['cycles']:.1f} cycles")
    print("stride 4 is one dword per lane: 32 banks of 4 bytes stay conflict-free.")
    print("stride 128 is 32 dwords: every lane hits the same bank, so the cost rises.")
    print()
    print("One wave, aligned LDS access followed immediately by s_waitcnt lgkmcnt(0).")
    print("GFX cycles per access + wait, median of 7 paired (96 - 32) instruction timings:")
    for row in data["completion"]:
        print(f"  {row['op']:5} {row['width_B']:2} B/lane   {row['cycles']:.2f} cycles")
    print()
    print("Several waves in one workgroup, same instruction mix:")
    print(f"  {'waves':>6} {'layout':<16} {'cyc/inst':>10} {'B/cycle':>10}")
    for row in data["wave"]:
        layout = "split 256B" if row["split"] else "same 128B"
        bpc = (row["waves"] * 32 * 4) / row["cycles_per_inst"] if row["cycles_per_inst"] else 0
        print(f"  {row['waves']:6} {layout:<16} {row['cycles_per_inst']:10.2f} {bpc:10.1f}")
    print("B/cycle = waves * 32 lanes * 4 bytes / cycles per instruction, inside that one workgroup.")
    if data["chip"]:
        c = data["chip"]
        print()
        print(f"Full chip, {c['grid']} workgroups x {c['block']} threads, "
              f"{c['lds_bytes'] // 1024} KiB LDS, best of 3 hipEvent runs:")
        print(f"  {c['gbps']:.1f} GB/s   {c['ms']:.1f} ms   {c['iters']} iterations")
        print("Each of 8 ds_read_b32 moves 32 lanes * 4 bytes. Waves in a workgroup use separate 256B regions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
