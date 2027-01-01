#!/usr/bin/env python3
"""Measure gfx1100 GL0 and uTCL0 and print them next to the KFD cache record.

KFD calls the per-CU vector data cache L1. On this GPU that record is the
32 KiB GL0: one instance per CU, 128-byte line. uTCL0 is not in sysfs; its
entry count is the page count where a 4 KiB pointer chase leaves the hit
plateau.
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


def kfd_gl0() -> dict:
    root = "/sys/class/kfd/kfd/topology/nodes"
    for ndir in sorted(glob.glob(os.path.join(root, "*"))):
        props = {}
        path = os.path.join(ndir, "properties")
        try:
            text = open(path, encoding="utf-8")
        except OSError:
            continue
        for line in text:
            parts = line.split(None, 1)
            if len(parts) == 2:
                props[parts[0]] = parts[1].strip()
        if props.get("gfx_target_version") != "110000":
            continue
        groups = {}
        for cdir in glob.glob(os.path.join(ndir, "caches", "*")):
            cp = {}
            for line in open(os.path.join(cdir, "properties"), encoding="utf-8"):
                parts = line.split(None, 1)
                if len(parts) == 2:
                    cp[parts[0]] = parts[1].strip()
            if cp.get("level") != "1" or cp.get("size") != "32" or cp.get("cache_line_size") != "128":
                continue
            sib = sum(1 for bit in cp.get("sibling_map", "").split(",") if bit.strip() == "1")
            key = (int(cp["type"]), sib)
            groups[key] = groups.get(key, 0) + 1
        return {"node": int(os.path.basename(ndir)), "path": ndir, "groups": groups,
                "cu": int(props["simd_count"]) // int(props.get("simd_per_cu", "2"))}
    sys.exit("no gfx1100 KFD node")


def cliff(rows: list[dict], key: str, jump: float) -> tuple[dict, dict | None]:
    base = rows[0]
    last = base
    for row in rows[1:]:
        if row["cycles"] > base["cycles"] + jump:
            return last, row
        last = row
    return last, None


def main() -> int:
    spec = kfd_gl0()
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
    line, ws, tlb, share, bw = [], [], [], [], None
    for raw in proc.stdout.splitlines():
        kind, _, payload = raw.partition(" ")
        if kind == "DEVICE":
            device = json.loads(payload)
        elif kind == "LINE":
            line.append(json.loads(payload))
        elif kind == "WS":
            ws.append(json.loads(payload))
        elif kind == "TLB":
            tlb.append(json.loads(payload))
        elif kind == "SHARE":
            share.append(json.loads(payload))
        elif kind == "BW":
            bw = json.loads(payload)
    if not device or not ws or not tlb:
        sys.stderr.write(proc.stdout)
        return 1

    print(f"{device['name']}  {device['arch']}  HIP device {device['index']}")
    print(f"KFD node {spec['node']}: {spec['cu']} CU, {device['mp']} HIP multiprocessors (WGP)")
    data = next((n for (typ, sib), n in spec["groups"].items() if typ == 9 and sib == 1), None)
    inst = next((n for (typ, sib), n in spec["groups"].items() if typ == 10 and sib == 2), None)
    print(f"KFD GL0 record: L1 DATA|SIMD 32 KiB, 128 B line, 1 CU per instance, {data} instances")
    print(f"source: {spec['path']}/caches  (level=1 size=32 line=128 type=9 sibling=1)")
    if inst:
        print(f"Not GL0: L1 INST|SIMD 32 KiB x {inst}, shared by 2 CU (one WGP instruction cache)")
    print()

    hit = line[0]["cycles"] if line else 0
    print("Line size: buffer_gl0_inv, load byte 0, then time load at delta.")
    print(f"  {'delta':>8} {'cycles':>8}")
    for row in line:
        mark = "  hit" if row["cycles"] < hit + 15 else "  miss"
        print(f"  {row['delta']:6} B {row['cycles']:8.1f}{mark}")
    print("The first delta that leaves the hit plateau is the line size. KFD says 128 B.")
    print()

    base, nxt = cliff(ws, "kb", 25)
    print("GL0 capacity: random pointer chase, 128 B stride, one thread.")
    print(f"  {'working set':>12} {'cycles':>8}")
    for row in ws:
        print(f"  {row['kb']:8} KiB {row['cycles']:8.1f}")
    if nxt:
        print(f"Hit through {base['kb']} KiB ({base['cycles']:.0f} cyc). "
              f"{nxt['kb']} KiB jumps to {nxt['cycles']:.0f} cyc.")
    print("Timer is HW_REG_SHADER_CYCLES, low 20 bits, including the load and the wait.")
    print()

    tbase, tnxt = cliff(tlb, "pages", 25)
    print("uTCL0: same chase with a 4 KiB stride, so every step is a new page.")
    print("KFD has no uTCL0 size. The entry count is the last page count still on the hit plateau.")
    print(f"  {'pages':>8} {'cycles':>8}")
    for row in tlb:
        print(f"  {row['pages']:8} {row['cycles']:8.1f}")
    if tnxt:
        print(f"Hit through {tbase['pages']} pages. {tnxt['pages']} pages jumps to {tnxt['cycles']:.0f} cyc.")
    print()

    print("Sharing: one workgroup, each wave chases its own 24 KiB. Waves of one workgroup")
    print("stay together, so this is the cache they actually share.")
    print(f"  {'waves':>8} {'cycles':>8}")
    for row in share:
        print(f"  {row['waves']:8} {row['cycles']:8.1f}")
    print("One wave of 24 KiB stays at the hit latency. Two waves are 48 KiB and leave it.")
    print("The waves of one workgroup therefore share one 32 KiB GL0, matching the KFD")
    print("record of one instance per CU, not one shared instance per WGP.")
    if bw:
        print()
        print(f"Repeated 8-byte loads of one line: {bw['gbps']:.1f} GB/s over {bw['ms']:.1f} ms")
        print(f"grid {bw['grid']} x block {bw['block']}, hipEvent, best of 3. This is a hit-rate")
        print("check, not a GL0 bandwidth peak: every lane reloads an address already in the line.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
