"""GFX1100 sliding working sets. No model or operator imports."""

import argparse
from collections import Counter
import fcntl
import json
import os
from pathlib import Path
from statistics import median
import subprocess
from .common import CORE, require, sha

ROOT = Path(__file__).parent
# Nominal tier, per-block window in KiB, blocks. These are scenarios, not hit tags.
TIERS = {"GL0": (8, 1), "GL1": (128, 1), "GL2": (1024, 1), "MALL": (16384, 1), "DRAM": (4096, 48)}


def cases(panel):
    if panel == "write_stream":
        # Train on independent, aligned bursts. Reserve new wave populations,
        # intermediate burst lengths and a different lane split for validation.
        for width in (4, 8, 16):
            for waves, split, lengths in ((1,"train",(1,4,16)), (4,"train",(1,4,16)),
                                          (8,"train",(1,4,16)), (16,"train",(1,4,16)),
                                          (2,"holdout",(3,7)), (6,"holdout",(3,7))):
                for n in lengths:
                    for lanes, shift in ((32,0), (32,width), (8 if split=="train" else 16,0)):
                        for mix in ("none","overlap","drain"):
                            c = case("GL2", width, n, "store", waves, blocks=8,
                                     window=1024, split=split)
                            span = n*32*width*(32//lanes) + shift
                            step = 1 << (waves*span-1).bit_length()
                            yield dict(c, lanes=lanes, shift=shift, mix=mix, span=span,
                                       stride=step, warm=48, lo=8)
    elif panel == "levels":
        for level in TIERS:
            for width in (4, 16):
                for n in (1, 2, 4, 8, 3, 6):
                    yield case(
                        level, width, n, "read", split="train" if n in (1, 2, 4, 8) else "holdout"
                    )
    elif panel == "depth":
        for level, (kb, grid) in dict(
            GL0=(16, 12), GL1=(128, 12), GL2=(512, 8), MALL=(1024, 48), DRAM=(8192, 48)
        ).items():
            for width in (4, 16):
                for n in (1, 4, 8, 16, 32, 5, 12, 24) + ((40, 48, 36) if width == 4 else ()):
                    yield case(
                        level,
                        width,
                        n,
                        "read",
                        window=kb,
                        blocks=grid,
                        split="holdout" if n in (5, 12, 24, 36) else "train",
                    )
    elif panel == "share":
        for level, kb in (("GL0", 32), ("GL2", 128), ("MALL", 512), ("DRAM", 4096)):
            for groups in (1, 2):
                for waves in (1, 2, 4, 8, 12, 16):
                    for n in (2, 4, 3):
                        if groups == 2 and level == "GL2":
                            continue
                        c = case(
                            level,
                            16,
                            n,
                            "read",
                            waves,
                            groups,
                            window=kb,
                            blocks=groups * 48,
                            split="train" if waves in (1, 4, 8, 16) and n != 3 else "holdout",
                        )
                        yield dict(c, lo=8 if level == "DRAM" and groups * waves >= 16 else 16)
    elif panel == "roof":
        for grid in (24, 32, 48):
            for waves in (8, 12, 16):
                for n in (8, 12, 16):
                    c = case(
                        "GL2",
                        16,
                        n,
                        "read",
                        waves,
                        window=128,
                        blocks=grid,
                        split="train"
                        if waves in (8, 16) and n in (8, 16) and grid != 32
                        else "holdout",
                    )
                    yield dict(c, lo=24)
    elif panel == "stores":
        for level, kb, grid in (
            ("GL0", 16, 12),
            ("GL1", 128, 12),
            ("GL2", 512, 8),
            ("MALL", 512, 48),
            ("DRAM", 4096, 48),
        ):
            for width in (4, 16):
                for n in (1, 4, 8, 16, 3, 6):
                    if n * width * 32 > kb * 1024:
                        continue
                    yield case(
                        level,
                        width,
                        n,
                        "store",
                        blocks=grid,
                        window=kb,
                        split="train" if n in (1, 4, 8, 16) else "holdout",
                    )
    elif panel == "duplex":
        for level, kb, grid in (
            ("GL0", 32, 48),
            ("GL2", 256, 8),
            ("MALL", 512, 48),
            ("DRAM", 4096, 48),
        ):
            for waves in (1, 4, 8):
                for n in (2, 4, 3):
                    for mode in ("store", "duplex", "copy"):
                        c = case(
                            level,
                            16,
                            n,
                            mode,
                            waves,
                            blocks=grid,
                            window=kb,
                            split="train"
                            if mode != "copy" and n != 3 and waves != 4
                            else "holdout",
                        )
                        yield dict(c, lo=16)
    elif panel in ("joint", "transfer_mix"):
        for level, kb, grid in (
            ("GL0", 32, 48),
            ("GL2", 512, 8),
            ("MALL", 512, 48),
            ("DRAM", 4096, 48),
        ):
            for waves in (1, 4, 8) if panel == "joint" else (2, 6):
                for n in (2, 4) if panel == "joint" else (3, 5):
                    for mode in (
                        ("early", "late", "interleave", "split")
                        if panel == "joint"
                        else ("prefetch", "stage", "scatter")
                    ):
                        c = case(
                            level,
                            16,
                            n,
                            mode,
                            waves,
                            blocks=grid,
                            window=kb,
                            split="train"
                            if panel == "joint" and waves != 8 and mode in ("early", "late")
                            else "holdout",
                        )
                        yield dict(c, lo=16)
    elif panel == "confirm":
        # Independent post-change verification. New burst lengths and wave populations.
        for level, kb, grid in (
            ("GL0", 32, 48),
            ("GL2", 512, 8),
            ("MALL", 512, 48),
            ("DRAM", 4096, 48),
        ):
            for waves in (2, 6):
                for n in (5, 7):
                    for mode in ("read", "store", "duplex", "copy"):
                        yield dict(case(level, 16, n, mode, waves, blocks=grid, window=kb), lo=12)
    else:
        raise ValueError(panel)


def case(level, width, n, kind, waves=1, groups=1, split="holdout", window=None, blocks=None):
    kb, grid = TIERS[level]
    size = (window or kb) * 1024
    grid = blocks or grid
    stride = 1 << (32 * width * n * waves - 1).bit_length()
    require(
        stride <= size and grid * size <= 512 << 20 and grid <= 96 and groups == max(1, grid // 48),
        "bad grid",
    )
    return dict(
        level=level,
        width=width,
        n=n,
        kind=kind,
        waves=waves,
        groups=groups,
        split=split,
        size=size,
        blocks=grid,
        stride=stride,
        warm=max(48, size // stride),
        lo=48,
    )


JOINT = ("early", "late", "interleave", "split", "prefetch", "stage", "scatter")


def joint(kind, loads):
    # Separate read/write regions and operands. One data-dependent consumer per path.
    base = 80 if len(loads) > 4 else 64
    ds = [
        f"ds_load_b128 v[{base + 4 * j}:{base + 3 + 4 * j}], v4 offset:{4096 * j}" for j in range(4)
    ]
    dtype = "bf16" if kind in ("prefetch", "stage", "scatter") else "f16"

    def matrix(a, b):
        return f"v_wmma_f32_16x16x16_{dtype} v[32:39], {a}, {b}, v[32:39]"

    m = [matrix("v[16:23]", "v[24:31]") for _ in range(3 if dtype == "bf16" else 5)]
    if kind in ("early", "prefetch"):
        seq = loads + ds + m
    elif kind == "late":
        seq = ds + m + loads
    elif kind == "interleave":
        seq = [op for pair in zip(ds, m) for op in pair] + loads + m[len(ds) :]
    elif kind == "split":
        seq = loads[:1] + ds[:2] + m[:2] + loads[1:] + ds[2:] + m[2:]
    elif kind == "stage":
        seq = m[:1] + ds + loads + m[1:]
    else:
        seq = ds[:2] + loads[:2] + m[:1] + loads[2:] + m[1:] + ds[2:]
    seq += [
        "s_waitcnt vmcnt(0) lgkmcnt(0)",
        matrix("v[48:55]", f"v[{base}:{base + 7}]"),
        "ds_store_b128 v4, v[32:35] offset:32768",
        "s_waitcnt lgkmcnt(0)",
        "s_barrier",
    ]
    return seq


def body(c):
    width, n, kind = c["width"], c["n"], c["kind"]
    seq = ["s_add_u32 s36, s46, s42", "s_addc_u32 s37, s47, 0"]
    writing = kind in ("store", "duplex", "copy")
    if writing:
        seq += ["s_add_u32 s38, s34, s42", "s_addc_u32 s39, s35, 0"]
    loads = []
    stores = []
    for j in range(n):
        b = 48 + j * (width // 4)
        reg = f"v{b}" if width == 4 else f"v[{b}:{b + width // 4 - 1}]"
        off = 32 * width * j
        loads.append(
            f"global_load_b{width * 8} {reg}, v{5 + off // 4096}, s[36:37] offset:{off % 4096}"
        )
        if writing:
            src = reg if kind == "copy" else {4:"v12", 8:"v[12:13]", 16:"v[12:15]"}[width]
            stores.append(
                f"global_store_b{width * 8} v{5 + off // 4096}, {src}, s[38:39] offset:{off % 4096}"
            )
    if kind in JOINT:
        seq += joint(kind, loads)
    elif kind == "store":
        if c.get("mix", "none") == "none":
            seq += stores
        else:
            for store in stores:
                seq += ["ds_store_b32 v4, v12", "ds_load_b32 v16, v4"]
                if c["mix"] == "drain":
                    seq += ["s_waitcnt lgkmcnt(0)"]
                seq.append(store)
            seq += ["s_waitcnt lgkmcnt(0)"]
    elif kind == "copy":
        seq += loads + ["s_waitcnt vmcnt(0)"] + stores
    elif kind == "duplex":
        seq += [op for pair in zip(loads, stores, strict=True) for op in pair]
    else:
        seq += loads
    seq += [
        "s_add_u32 s42, s42, s43",
        "s_and_b32 s42, s42, s44",
        *(["s_waitcnt vmcnt(0)"] if kind not in ("store", "copy", *JOINT) else []),
        *(["s_waitcnt_vscnt null, 0"] if writing else []),
        "s_sub_u32 s40, s40, 1",
        "s_cmp_gt_u32 s40, 0",
        "s_cbranch_scc1 .Ltraffic",
    ]
    return seq


def source(c):
    return ".Ltraffic:\n" + "\n".join(body(c))


def kernel(i, c):
    width, n = c["width"], c["n"]
    # Registers for 4 address segments and independent load destinations.
    setup = [
        "s_mov_b64 s[46:47], %[in]",
        "s_mov_b64 s[34:35], %[out]",
        "s_mov_b32 s42, 0",
        "s_mov_b32 s43, %[step]",
        "s_mov_b32 s44, %[mask]",
        "v_mov_b32 v5, %[addr]",
    ]
    setup += [f"v_add_nc_u32 v{k}, 4096, v{k - 1}" for k in range(6, 9)]
    if c["kind"] in ("store", "duplex"):
        setup += [f"v_xor_b32 v{k}, {k}, v5" for k in range(12, 16)]
    if c.get("mix", "none") != "none":
        setup.append("v_lshlrev_b32 v4, 2, %[tid]")
    if c["kind"] in JOINT:
        setup += ["v_lshlrev_b32 v4, 4, %[tid]"]
        setup += [f"v_mov_b32 v{k}, 0" for k in range(16, 40)]
        setup += [f"ds_store_b128 v4, v[16:19] offset:{4096 * j}" for j in range(4)]
        setup += ["s_waitcnt lgkmcnt(0)", "s_barrier"]
    setup += ["s_mov_b32 s40, %[warm]", ".Lwarm%=:"]
    lines = setup + [s.replace(".Ltraffic", ".Lwarm%=") for s in body(c)]
    lines += [
        "s_mov_b32 s40, %[loops]",
        "s_barrier",
        "s_getreg_b32 %[a], hwreg(HW_REG_SHADER_CYCLES)",
        ".Ltraffic%=:",
    ]
    lines += [s.replace(".Ltraffic", ".Ltraffic%=") for s in body(c)]
    lines += ["s_getreg_b32 %[b], hwreg(HW_REG_SHADER_CYCLES)"]
    asm = "".join(f'"{s}\\n"\n' for s in lines)
    clobber = ",".join(
        f'"v{k}"' for k in range(4, max(96 if c["kind"] in JOINT else 49, 48 + n * (width // 4)))
    )
    addr = f"(threadIdx.x/32*{n}*32+threadIdx.x%32)*{width}"
    if "lanes" in c:
        k = c["lanes"]
        addr = (f"threadIdx.x/32*{c['span']} + threadIdx.x%32/{k}*{32*n*width}"
                f" + threadIdx.x%{k}*{width} + {c['shift']}")
    return f"""
extern "C" __global__ void bench{i}(unsigned char *input,unsigned char *output,Sample *data,unsigned bytes,unsigned step,unsigned warm,unsigned loops) {{
    unsigned a,b;
    unsigned addr={addr};
    asm volatile({asm}
    : [a]"=&s"(a),[b]"=&s"(b)
    : [in]"s"(input+bytes*blockIdx.x),[out]"s"(output+bytes*blockIdx.x),
      [step]"s"(step),[mask]"s"(bytes-1),[addr]"v"(addr),[tid]"v"(threadIdx.x),[warm]"s"(warm),[loops]"s"(loops)
    : "memory","scc","s46","s47","s34","s35","s36","s37","s38","s39","s40","s42","s43","s44",{clobber});
    unsigned id=__builtin_amdgcn_s_getreg(23 | (31 << 11));
    if (threadIdx.x%32==0) data[(blockIdx.x*blockDim.x+threadIdx.x)/32]={{(b-a)&0xfffff,(id>>10)&0x7cf}};
}}
"""


def summary(points, lo):
    a, b, c = points
    require(
        len(a) == len(b) == len(c) == 5 and min(a + b + c) > 0 and max(a + b + c) < 524288,
        "clock range",
    )
    slopes = [(z - y) / (2 * lo) for y, z in zip(a, c)]
    value = median(slopes)
    require(value > 0, "invalid slope")
    slopes += [(median(b) - median(a)) / lo, (median(c) - median(b)) / lo]
    return value, max(abs(x / value - 1) for x in slopes) <= 0.05


def collect(panel, out):
    out.mkdir()
    specs = list(cases(panel))
    keys = {}
    kernels = []
    stdin = []
    for c in specs:
        key = c["width"], c["n"], c["kind"], c.get("lanes"), c.get("shift"), c.get("mix")
        if key not in keys:
            keys[key] = len(keys)
            kernels.append(kernel(keys[key], c))
        stdin.append(
            " ".join(
                map(
                    str,
                    [
                        keys[key],
                        *(c[k] for k in ("blocks", "waves", "size", "stride", "warm", "lo")),
                    ],
                )
            )
        )
    inc = out / "kernels.inc"
    inc.write_text(
        "".join(kernels)
        + "\nconst void* funcs[]={"
        + ",".join(f"(const void*)bench{i}" for i in range(len(keys)))
        + "};\n"
    )
    exe = out / "probe"
    subprocess.run(
        [
            CORE / "bin/hipcc",
            "-O2",
            "-Werror=inline-asm",
            "--offload-arch=gfx1100",
            "-I",
            out,
            ROOT / "traffic.hip",
            "-o",
            exe,
        ],
        check=True,
    )
    ticks = out / "ticks"
    with ticks.open("x") as f:
        subprocess.run([exe], input="\n".join(stdin) + "\n", text=True, stdout=f, check=True)
    it = iter(ticks.read_text().splitlines())
    rows = []
    for c in specs:
        points = [[] for _ in range(3)]
        hist = Counter()
        lo = c["lo"]
        for j in range(6):
            seen = set()
            for _ in range(3):
                sample, n, *data = map(int, next(it).split())
                ids, times = data[::2], data[1::2]
                require(
                    sample == j
                    and n in (lo, 2 * lo, 3 * lo)
                    and n not in seen
                    and len(ids) == len(times) == c["blocks"] * c["waves"]
                    and min(times) > 0
                    and max(times) < 524288,
                    "ambiguous capture",
                )
                seen.add(n)
                if j:
                    points[n // lo - 1].append(median(times))
                    hist[max(Counter(ids).values())] += 1
        value, stable = summary(points, lo)
        rows.append(
            dict(
                spec=c, source=source(c), points=points, sclk=value, stable=stable, peak_waves=hist
            )
        )
    require(next(it, None) is None, "extra clocks")
    files = [ROOT / "traffic.hip", Path(__file__), inc, exe, ticks]
    (out / "traffic.json").write_text(
        json.dumps(dict(panel=panel, rows=rows, hashes={f.name: sha(f) for f in files}), indent=2)
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("panel")
    p.add_argument("--gpu", action="store_true", required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        collect(a.panel, a.out.resolve())
