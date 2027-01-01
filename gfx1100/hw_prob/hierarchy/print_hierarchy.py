#!/usr/bin/env python3
"""Print the local AMD GPU compute hierarchy, counts, and memory at each level.

Sources, in priority order:
  * KFD sysfs  /sys/class/kfd/kfd/topology/nodes/<id>/{properties,caches,mem_banks}
  * rocminfo   cross-check of CU / SE / SA / wavefront / L1-L2-L3 summary
  * HIP        hipDeviceProp_t (multiProcessorCount is the WGP count on RDNA)
  * LLVM       GCNProcessors.td: gfx1100 == FeatureISAVersion11_0_0 (RDNA3)

No power, clock-under-load, or microbenchmark data is collected.
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional


def find_tool(name: str) -> Optional[str]:
    rocm = os.environ.get("ROCM_PATH", "/opt/rocm")
    for path in (
        os.path.join(rocm, "bin", name),
        os.path.join(rocm, "llvm", "bin", name),
        shutil.which(name) or "",
    ):
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def read_kv(path: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    try:
        text = open(path, "r", encoding="utf-8", errors="replace").read()
    except OSError:
        return out
    for line in text.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2:
            out[parts[0]] = parts[1].strip()
    return out


def sib_ones(sibling_map: str) -> int:
    return sum(1 for bit in sibling_map.split(",") if bit.strip() == "1")


def fmt_bytes(n: int) -> str:
    if n >= 1 << 30:
        gib = n / (1 << 30)
        mib = n / (1 << 20)
        gib_s = f"{gib:.2f}".rstrip("0").rstrip(".")
        mib_s = f"{mib:.0f}" if mib == int(mib) else f"{mib:.2f}"
        return f"{gib_s} GiB ({mib_s} MiB)"
    if n >= 1 << 20:
        mb = n / (1 << 20)
        return f"{mb:.2f} MiB" if mb != int(mb) else f"{int(mb)} MiB"
    if n >= 1 << 10:
        kb = n / (1 << 10)
        return f"{kb:.1f} KiB" if kb != int(kb) else f"{int(kb)} KiB"
    return f"{n} B"


def gfx_name(version: int) -> str:
    if version <= 0:
        return "unknown"
    major = version // 10000
    minor = (version // 100) % 100
    step = version % 100
    return f"gfx{major}{minor:x}{step:x}"


def kfd_bdf(domain: int, location_id: int) -> str:
    bus = (location_id >> 8) & 0xFF
    dev = (location_id >> 3) & 0x1F
    fn = location_id & 0x7
    return f"{domain:04x}:{bus:02x}:{dev:02x}.{fn}"


def load_kfd_gpus() -> List[Dict[str, Any]]:
    root = "/sys/class/kfd/kfd/topology/nodes"
    gpus: List[Dict[str, Any]] = []
    if not os.path.isdir(root):
        return gpus
    for ndir in sorted(glob.glob(os.path.join(root, "*")), key=lambda p: int(os.path.basename(p))):
        props = read_kv(os.path.join(ndir, "properties"))
        if int(props.get("simd_count", "0") or 0) <= 0:
            continue
        node = int(os.path.basename(ndir))
        domain = int(props.get("domain", "0"))
        location = int(props.get("location_id", "0"))
        caches = []
        for cdir in glob.glob(os.path.join(ndir, "caches", "*")):
            cp = read_kv(os.path.join(cdir, "properties"))
            if not cp:
                continue
            caches.append(
                {
                    "level": int(cp.get("level", "0")),
                    "size_kb": int(cp.get("size", "0")),
                    "line": int(cp.get("cache_line_size", "0")),
                    "type": int(cp.get("type", "0")),
                    "siblings": sib_ones(cp.get("sibling_map", "")),
                }
            )
        banks = []
        for mdir in sorted(glob.glob(os.path.join(ndir, "mem_banks", "*"))):
            mp = read_kv(os.path.join(mdir, "properties"))
            if mp:
                banks.append(
                    {
                        "heap_type": int(mp.get("heap_type", "0")),
                        "size": int(mp.get("size_in_bytes", "0")),
                        "width": int(mp.get("width", "0")),
                        "clk_mhz": int(mp.get("mem_clk_max", "0")),
                    }
                )
        version = int(props.get("gfx_target_version", "0"))
        gpus.append(
            {
                "node": node,
                "path": ndir,
                "bdf": kfd_bdf(domain, location),
                "props": props,
                "gfx": gfx_name(version),
                "gfx_version": version,
                "caches": caches,
                "banks": banks,
            }
        )
    return gpus


def load_rocminfo() -> List[Dict[str, str]]:
    tool = find_tool("rocminfo")
    if not tool:
        return []
    try:
        proc = subprocess.run([tool], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    agents: List[Dict[str, str]] = []
    cur: Optional[Dict[str, str]] = None
    cache_level = ""
    for raw in proc.stdout.splitlines():
        line = raw.rstrip()
        if re.match(r"^\s*Agent \d+", line):
            if cur is not None:
                agents.append(cur)
            cur = {}
            cache_level = ""
            continue
        if cur is None:
            continue
        stripped = line.strip()
        if stripped.startswith("L1:"):
            cache_level = "L1"
        elif stripped.startswith("L2:"):
            cache_level = "L2"
        elif stripped.startswith("L3:"):
            cache_level = "L3"
        if cache_level and re.search(r"\d+\s*\(0x[0-9a-fA-F]+\)\s*KB", stripped):
            cur[f"cache_{cache_level}"] = stripped.split("KB", 1)[0].split(":")[-1].strip()
            cache_level = ""
        if ":" in stripped and not stripped.endswith(":"):
            key, val = [part.strip() for part in stripped.split(":", 1)]
            cur.setdefault(key, val)
    if cur is not None:
        agents.append(cur)
    return [a for a in agents if a.get("Device Type", "").upper() == "GPU"]


def load_hip() -> List[Dict[str, Any]]:
    src = r'''
#include <hip/hip_runtime.h>
#include <cstdio>
int main() {
    int n = 0;
    if (hipGetDeviceCount(&n) != hipSuccess) return 1;
    for (int i = 0; i < n; ++i) {
        hipDeviceProp_t p{};
        if (hipGetDeviceProperties(&p, i) != hipSuccess) return 2;
        std::printf("%d|%s|%s|%d|%d|%zu|%zu|%zu|%d|%d|%d|%d|%d|%d\n",
                    i, p.name, p.gcnArchName, p.multiProcessorCount, p.warpSize,
                    p.totalGlobalMem, p.sharedMemPerBlock, p.sharedMemPerMultiprocessor,
                    p.l2CacheSize, p.memoryBusWidth, p.pciDomainID, p.pciBusID,
                    p.pciDeviceID, p.regsPerMultiprocessor);
    }
    return 0;
}
'''
    hipcc = find_tool("hipcc")
    if not hipcc:
        return []
    here = os.path.dirname(os.path.abspath(__file__))
    build = os.path.join(here, ".build")
    os.makedirs(build, exist_ok=True)
    cpp = os.path.join(build, "hip_props.cpp")
    exe = os.path.join(build, "hip_props")
    open(cpp, "w", encoding="utf-8").write(src)
    proc = subprocess.run([hipcc, "-O2", cpp, "-o", exe], capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        return []
    env = os.environ.copy()
    # Enumerate every GPU. A parent HIP_VISIBLE_DEVICES would hide the other one.
    env.pop("HIP_VISIBLE_DEVICES", None)
    env.pop("ROCR_VISIBLE_DEVICES", None)
    env.pop("CUDA_VISIBLE_DEVICES", None)
    out = subprocess.run([exe], capture_output=True, text=True, env=env)
    if out.returncode != 0:
        sys.stderr.write(out.stderr)
        return []
    rows = []
    for line in out.stdout.splitlines():
        f = line.split("|")
        if len(f) != 14:
            continue
        rows.append(
            {
                "index": int(f[0]),
                "name": f[1],
                "arch": f[2].split(":")[0],
                "mp": int(f[3]),
                "warp": int(f[4]),
                "vram": int(f[5]),
                "lds_block": int(f[6]),
                "lds_mp": int(f[7]),
                "l2": int(f[8]),
                "bus": int(f[9]),
                "dom": int(f[10]),
                "bus_id": int(f[11]),
                "dev": int(f[12]),
                "vgpr_regs": int(f[13]),
            }
        )
    return rows


def cache_groups(caches: List[Dict[str, int]]) -> List[Dict[str, int]]:
    grouped: Dict[tuple, int] = {}
    for c in caches:
        key = (c["level"], c["size_kb"], c["line"], c["type"], c["siblings"])
        grouped[key] = grouped.get(key, 0) + 1
    rows = []
    for (level, size_kb, line, typ, siblings), count in grouped.items():
        rows.append(
            {
                "level": level,
                "size_kb": size_kb,
                "line": line,
                "type": typ,
                "siblings": siblings,
                "count": count,
            }
        )
    return sorted(rows, key=lambda r: (r["level"], -r["siblings"], r["line"], r["size_kb"]))


def type_name(typ: int) -> str:
    flags = []
    if typ & 1:
        flags.append("DATA")
    if typ & 2:
        flags.append("INST")
    if typ & 4:
        flags.append("CPU")
    if typ & 8:
        flags.append("SIMD")
    return "|".join(flags) if flags else str(typ)


def place_cache(row: Dict[str, int], cu: int, wgp: bool) -> str:
    """Attach a KFD cache instance to the hierarchy level it is shared across."""
    level, sib, line, typ = row["level"], row["siblings"], row["line"], row["type"]
    inst = "INST" in type_name(typ)
    if level >= 3 or sib >= cu:
        return "chip"
    if level == 2:
        return "chip"
    if sib <= 1:
        return "cu"
    if wgp and sib == 2 and inst:
        return "wgp-i"
    if wgp and sib == 2 and line == 64:
        return "wgp-scalar"
    if sib >= 4:
        return "sa"
    if sib == 2:
        return "wgp"
    return "other"


def derive(gpu: Dict[str, Any]) -> Dict[str, int]:
    p = gpu["props"]
    simd_count = int(p["simd_count"])
    array_count = int(p["array_count"])
    sa_per_se = int(p.get("simd_arrays_per_engine", "1") or 1)
    simd_per_cu = int(p.get("simd_per_cu", "1") or 1)
    cu = simd_count // simd_per_cu
    se = array_count // sa_per_se if sa_per_se else array_count
    xcc = int(p.get("num_xcc", "1") or 1)
    waves = int(p.get("max_waves_per_simd", "0"))
    wave = int(p.get("wave_front_size", "32"))
    major = int(p.get("gfx_target_version", "0")) // 10000
    wgp = major >= 10
    return {
        "xcc": xcc,
        "se": se,
        "sa_per_se": sa_per_se,
        "sa": array_count,
        "cu_per_sa": int(p.get("cu_per_simd_array", "0")),
        "cu": cu,
        "simd_per_cu": simd_per_cu,
        "simd": simd_count,
        "waves_per_simd": waves,
        "wave": wave,
        "wgp": cu // 2 if wgp else 0,
        "is_wgp": int(wgp),
        "lds_kb": int(p.get("lds_size_in_kb", "0")),
        "gds_kb": int(p.get("gds_size_in_kb", "0")),
        "major": major,
        "lanes": 32 if major >= 10 else 16,
    }


def first_int(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    match = re.search(r"\d+", text)
    return int(match.group(0)) if match else None


def match_rocm(gpu: Dict[str, Any], agents: List[Dict[str, str]]) -> Optional[Dict[str, str]]:
    for agent in agents:
        if first_int(agent.get("Node")) == gpu["node"]:
            return agent
    for agent in agents:
        if gfx_name(0) and gpu["gfx"] and gpu["gfx"] in agent.get("Name", ""):
            return agent
    return None


def match_hip(gpu: Dict[str, Any], hips: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    for hip in hips:
        bdf = f"{hip['dom']:04x}:{hip['bus_id']:02x}:{hip['dev']:02x}.0"
        if bdf == gpu["bdf"]:
            return hip
    for hip in hips:
        if hip["arch"] == gpu["gfx"]:
            return hip
    return None


def section(title: str) -> None:
    print()
    print(title)
    print("-" * len(title))


def print_gpu(gpu: Dict[str, Any], agent: Optional[Dict[str, str]], hip: Optional[Dict[str, Any]]) -> None:
    d = derive(gpu)
    p = gpu["props"]
    groups = cache_groups(gpu["caches"])
    vram = next((b for b in gpu["banks"] if b["heap_type"] == 1), gpu["banks"][0] if gpu["banks"] else None)
    name = (hip or {}).get("name") or (agent or {}).get("Marketing Name") or gpu["gfx"]
    print("=" * 78)
    print(f"{name}   {gpu['gfx']}   BDF {gpu['bdf']}   KFD node {gpu['node']}")
    print(f"source: {gpu['path']}/properties")
    if agent:
        isa = agent.get("Name", "")
        print(f"rocminfo ISA: {isa}    marketing: {agent.get('Marketing Name', '')}")
    if hip:
        print(f"HIP device {hip['index']}: gcnArchName={hip['arch']}  name={hip['name']}")

    section("Hierarchy")
    print("count source: KFD properties (simd_count, array_count, simd_arrays_per_engine,")
    print("              cu_per_simd_array, simd_per_cu, num_xcc, max_waves_per_simd,")
    print("              wave_front_size). WGP = CU/2 because gfx major >= 10 (RDNA).")
    print("              ALU lanes/SIMD = 32 on RDNA, 16 on GCN/CDNA (ISA convention).")
    if agent:
        print("cross-check: rocminfo Compute Unit / SIMDs per CU / Shader Engines /")
        print("             Shader Arrs. per Eng. / Wavefront Size / Max Waves Per CU.")
    if hip:
        print("cross-check: HIP multiProcessorCount is the WGP count on this RDNA GPU,")
        print("             not the CU count. warpSize is the native wavefront.")

    def row(label: str, total: int, per: str, extra: str = "") -> None:
        print(f"  {label:<22} {total:>6}    {per}{extra}")

    row("XCC / XCD", d["xcc"], f"{d['se'] // d['xcc'] if d['xcc'] else d['se']} SE each")
    row("Shader Engine", d["se"], f"{d['sa_per_se']} SA each")
    row("Shader Array / SH", d["sa"], f"{d['cu_per_sa']} CU each" + (f", {d['wgp'] // d['sa'] if d['sa'] else 0} WGP each" if d["is_wgp"] else ""))
    if d["is_wgp"]:
        row("WGP", d["wgp"], "2 CU each")
    row("CU", d["cu"], f"{d['simd_per_cu']} SIMD each")
    row("SIMD", d["simd"], f"SIMD{d['lanes']}, {d['simd'] * d['lanes']} stream processors")
    row("wave slot", d["simd"] * d["waves_per_simd"], f"{d['waves_per_simd']}/SIMD, wave{d['wave']}")

    if agent or hip:
        print()
        print("  field                         KFD    rocminfo    HIP")
        cu_r = first_int((agent or {}).get("Compute Unit"))
        simd_r = first_int((agent or {}).get("SIMDs per CU"))
        se_r = first_int((agent or {}).get("Shader Engines"))
        sa_r = first_int((agent or {}).get("Shader Arrs. per Eng."))
        wave_r = first_int((agent or {}).get("Wavefront Size"))
        waves_cu_r = first_int((agent or {}).get("Max Waves Per CU"))
        def cell(v: Optional[int]) -> str:
            return f"{v:>7}" if v is not None else "      -"

        print(f"  CU                      {d['cu']:>7}  {cell(cu_r)}        -")
        print("    HIP does not report CU count; multiProcessorCount is below")
        print(f"  SIMD per CU             {d['simd_per_cu']:>7}  {cell(simd_r)}")
        print(f"  SE                      {d['se']:>7}  {cell(se_r)}")
        print(f"  SA per SE               {d['sa_per_se']:>7}  {cell(sa_r)}")
        print(f"  wavefront               {d['wave']:>7}  {cell(wave_r)}  {cell((hip or {}).get('warp'))}")
        print(f"  max waves / CU          {d['waves_per_simd'] * d['simd_per_cu']:>7}  {cell(waves_cu_r)}")
        if hip:
            print(f"  HIP multiProcessorCount {hip['mp']:>7}   (RDNA: this is WGP count, expect {d['wgp']})")

    section("Memory attached to each level")
    print("sizes source: KFD caches/*/properties (size is KiB per instance) and")
    print("              KFD mem_banks/*/properties. Level is inferred from")
    print("              cache level + how many CUs share one instance (sibling_map).")
    print("              type bits: DATA=1 INST=2 CPU=4 SIMD=8.")
    if agent:
        print("rocminfo Cache Info is only the chip-wide L1/L2/L3 headline, not per level.")

    by_level: Dict[str, List[Dict[str, int]]] = {}
    for g in groups:
        by_level.setdefault(place_cache(g, d["cu"], bool(d["is_wgp"])), []).append(g)

    def dump(title: str, key: str) -> None:
        rows = by_level.get(key) or []
        if not rows and key not in ("lds",):
            return
        print(f"  [{title}]")
        for g in rows:
            agg = g["size_kb"] * g["count"]
            print(
                f"    L{g['level']} {type_name(g['type']):<10} {g['size_kb']:>6} KiB x {g['count']:<4}"
                f" = {agg:>7} KiB   line {g['line']:>3} B   shared by {g['siblings']} CU"
            )

    print("  [chip / device]")
    if vram:
        print(
            f"    VRAM heap_type={vram['heap_type']}  {fmt_bytes(vram['size'])}"
            f"  bus {vram['width']}-bit  mem_clk_max {vram['clk_mhz']} MHz"
        )
        print("    source: KFD mem_banks (heap_type 1 = GPU frame-buffer heap)")
    if hip:
        print(f"    HIP totalGlobalMem {fmt_bytes(hip['vram'])}  memoryBusWidth {hip['bus']}-bit")
    dump("chip cache", "chip")
    if agent:
        for key in ("L1", "L2", "L3"):
            raw = agent.get(f"cache_{key}")
            if raw:
                print(f"    rocminfo {key} headline: {raw} KB")
    if d["gds_kb"]:
        print(f"    GDS {d['gds_kb']} KiB   source: KFD gds_size_in_kb")
    else:
        print("    GDS 0 KiB   source: KFD gds_size_in_kb")

    dump("SA / shader array", "sa")
    if d["is_wgp"]:
        dump("WGP instruction cache", "wgp-i")
        dump("WGP scalar L1", "wgp-scalar")
        dump("WGP other", "wgp")
        lds_per = d["lds_kb"]
        print("  [WGP / CU local data share]")
        print(f"    LDS {lds_per} KiB/CU x {d['cu']} CU = {lds_per * d['cu']} KiB")
        print(f"    LDS {lds_per * 2} KiB/WGP   (2 CU, not a second copy of the same bytes)")
        print("    source: KFD lds_size_in_kb. rocminfo GROUP pool is the same per-CU size.")
        if agent and agent.get("Max Waves Per CU"):
            pass
        group = first_int(None)
        if hip:
            print(f"    HIP sharedMemPerBlock {hip['lds_block'] // 1024} KiB, sharedMemPerMultiprocessor {hip['lds_mp'] // 1024} KiB")
            print("    HIP is the allocatable size of one workgroup, not 128 KiB")
    dump("CU vector L1 / per CU", "cu")
    other = by_level.get("other") or []
    if other:
        dump("unplaced", "other")

    section("Sources for this GPU")
    print(f"  KFD node properties : {gpu['path']}/properties")
    print(f"  KFD caches          : {gpu['path']}/caches/*/properties  ({len(gpu['caches'])} entries)")
    print(f"  KFD mem_banks       : {gpu['path']}/mem_banks/*/properties")
    print(f"  rocminfo            : {'matched agent Node ' + str(gpu['node']) if agent else 'not matched'}")
    print(f"  HIP                 : {'device ' + str(hip['index']) if hip else 'not matched'}")
    print("  not collected       : amd-smi, hwmon, power, clocks-under-load, HW_ID sampling")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gfx", help="only print GPUs whose gfx name contains this string, e.g. gfx1100")
    args = parser.parse_args()

    gpus = load_kfd_gpus()
    if not gpus:
        print("no GPU node under /sys/class/kfd/kfd/topology/nodes", file=sys.stderr)
        return 1
    agents = load_rocminfo()
    hips = load_hip()
    shown = 0
    for gpu in gpus:
        if args.gfx and args.gfx not in gpu["gfx"]:
            continue
        print_gpu(gpu, match_rocm(gpu, agents), match_hip(gpu, hips))
        shown += 1
    if shown == 0:
        print(f"no KFD GPU matched --gfx {args.gfx}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
