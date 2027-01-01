#!/usr/bin/env python3
from __future__ import annotations
import glob, json, os, shutil, subprocess, sys
from collections import Counter
ROOT = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(ROOT, ".build")

def tool(name):
    rocm = os.environ.get("ROCM_PATH", "/opt/rocm")
    for path in (os.path.join(rocm, "bin", name), shutil.which(name) or ""):
        if path and os.access(path, os.X_OK):
            return path
    sys.exit("cannot find " + name)

def kfd():
    base = "/sys/class/kfd/kfd/topology/nodes"
    for ndir in sorted(glob.glob(os.path.join(base, "*"))):
        props = {}
        try:
            lines = open(os.path.join(ndir, "properties"), encoding="utf-8")
        except OSError:
            continue
        for line in lines:
            parts = line.split(None, 1)
            if len(parts) == 2:
                props[parts[0]] = parts[1].strip()
        if props.get("gfx_target_version") != "110000":
            continue
        counts = Counter()
        for cdir in glob.glob(os.path.join(ndir, "caches", "*")):
            cp = {}
            for line in open(os.path.join(cdir, "properties"), encoding="utf-8"):
                parts = line.split(None, 1)
                if len(parts) == 2:
                    cp[parts[0]] = parts[1].strip()
            sib = sum(1 for bit in cp.get("sibling_map", "").split(",") if bit.strip() == "1")
            key = (int(cp["level"]), int(cp["size"]), int(cp["cache_line_size"]), int(cp["type"]), sib)
            counts[key] += 1
        return {"node": int(os.path.basename(ndir)), "path": ndir, "counts": counts,
                "cu": int(props["simd_count"]) // int(props.get("simd_per_cu", "2"))}
    sys.exit("no gfx1100 KFD node")

def cliff(rows):
    base = rows[0]["cycles"]
    last = rows[0]
    for row in rows[1:]:
        if row["cycles"] > base + 30:
            return last, row
        last = row
    return last, None

def lab(kb):
    return f"{kb / 1024:.0f} MiB" if kb >= 1024 else f"{kb} KiB"

def main():
    spec = kfd()
    os.makedirs(BUILD, exist_ok=True)
    exe = os.path.join(BUILD, "bench")
    proc = subprocess.run([tool("hipcc"), "-O3", "--offload-arch=gfx1100", "-mno-wavefrontsize64",
                           os.path.join(ROOT, "bench.hip"), "-o", exe], capture_output=True, text=True)
    if proc.returncode:
        sys.stderr.write(proc.stderr)
        return proc.returncode
    env = os.environ.copy()
    env["HIP_VISIBLE_DEVICES"] = env.get("HIP_VISIBLE_DEVICES", "0")
    proc = subprocess.run([exe], capture_output=True, text=True, env=env)
    if proc.returncode:
        sys.stderr.write(proc.stderr)
        return proc.returncode
    device, rows, lines, share = None, [], [], []
    bw = None
    for raw in proc.stdout.splitlines():
        kind, _, payload = raw.partition(" ")
        if kind == "DEVICE":
            device = json.loads(payload)
        elif kind == "BW":
            bw = json.loads(payload)
        elif kind == "WS":
            rows.append(json.loads(payload))
        elif kind == "LINE":
            lines.append(json.loads(payload))
        elif kind == "SHARE":
            share.append(json.loads(payload))
    if not device or not rows or not bw:
        sys.stderr.write(proc.stdout)
        return 1
    if "--json" in sys.argv[1:]:
        print(json.dumps(dict(device=device, ws=rows, line=lines, share=share, bw=bw)))
        return 0
    print(f"GL1 warmed 128 KiB, GL0 invalidated per burst: {bw['gbps']} GB/s")
    print(f"{device['name']}  {device['arch']}  HIP device {device['index']}")
    print(f"KFD node {spec['node']}: {spec['cu']} CU, {device['mp']} WGP")
    describe(spec)
    print(f"source: {spec['path']}/caches")
    print()
    explain()
    hit, miss = cliff(rows)
    print(f"  {'size':>10} {'cycles':>8}")
    for row in rows:
        print(f"  {lab(row['kb']):>10} {row['cycles']:8.1f}")
    if miss:
        print(f"Hit through {lab(hit['kb'])} ({hit['cycles']:.0f} cyc). {lab(miss['kb'])} jumps to {miss['cycles']:.0f} cyc.")
    print("Timer is HW_REG_SHADER_CYCLES, low 20 bits, including the load and the wait.")
    if lines:
        print()
        base = lines[0]["cycles"]
        print(f"  {'delta':>8} {'cycles':>8}")
        for row in lines:
            mark = "hit" if row["cycles"] < base + 20 else "miss"
            print(f"  {row['delta']:6} B {row['cycles']:8.1f}  {mark}")
        print("s_dcache_inv, then s_load at byte 0, then time s_load at delta.")
    if share:
        print()
        print(f"  {'waves':>8} {'cycles':>8}")
        for row in share:
            print(f"  {row['waves']:8} {row['cycles']:8.1f}")
        print("One workgroup. Each wave chases its own 12 KiB. Two waves are 24 KiB,")
        print("which does not fit in a 16 KiB scalar cache shared by the WGP.")
    return 0


def describe(spec):
    print("GL1: 256 KiB data cache, one shader array, 8 CUs.")
    for (level, size, line, typ, sib), n in sorted(spec["counts"].items()):
        if level == 1 and size == 256 and sib == 8:
            print(f"  L1 DATA {size} KiB x {n}, line {line} B, {sib} CUs share one instance")

def explain():
    print("128 B pointer chase. buffer_gl0_inv before every load, so GL0 cannot hide the set.")
    print("Plateau is a GL1 hit. The jump leaves the 256 KiB GL1.")


if __name__ == "__main__":
    raise SystemExit(main())
