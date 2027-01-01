"""Measure marginal Mode 2 VA_VDST drains. No partial waits or relaxed hazards."""

import re
import subprocess
from itertools import product
from pathlib import Path
from statistics import median

from .common import CORE, LLVM, require, sha

ROOT = Path(__file__).parent
LENGTHS = (48, 96, 144)
GROUPS = (1, 2, 3, 4, 6, 8, 12, 16, 24, 0)  # 0 = one final drain only
WAVES = (1, 4)
WARM, SAMPLES = 4, 35
KINDS = {
    "vector": "v_add_f32",
    "trans": "v_exp_f32",
    "matrix": "v_wmma_f32_16x16x16_f16",
}


def panel():
    for kind in KINDS:
        for chains, shift in [(1, 0), (4, 0), (4, 1)]:
            yield from product([kind], [chains], [shift], LENGTHS, GROUPS)


DRAIN = "s_waitcnt_depctr depctr_va_vdst(0)"


def timed(row):
    kind, chains, shift, length, group = row
    isa = KINDS[kind]
    matrix = kind == "matrix"
    a, b, c = 16, 24 + shift, 32 + 2 * shift
    width = 8 if matrix else 1
    seq = []
    for i in range(length):
        d = c + width * (i % chains)
        if matrix:
            seq.append(
                f"{isa} v[{d}:{d + 7}], v[{a}:{a + 7}], v[{b}:{b + 7}], v[{d}:{d + 7}]"
            )
        elif kind == "vector":
            seq.append(f"{isa} v{d}, v{a}, v{b}")
        else:
            seq.append(f"{isa} v{d}, v{a}")
        if (i + 1) % (group or length) == 0:
            seq.append(DRAIN)
    return seq


def kernel(index, row):
    kind, chains, shift, length, group = row
    require(length % chains == length % (group or length) == 0, "ragged panel")
    matrix = kind == "matrix"
    a, b, c = 16, 24 + shift, 32 + 2 * shift
    width = 8 if matrix else 1
    dest = range(c, c + chains * width)
    value = {"vector": "0x3f800000", "trans": "0", "matrix": "0x3c003c00"}[kind]
    expected = 16 * length // chains if matrix else (1 if kind == "trans" else 2)
    seq = [
        "s_waitcnt_depctr 0",
        "s_setreg_imm32_b32 hwreg(26,0,2), 2",
        "s_nop 3",
        "s_getreg_b32 %[mode], hwreg(26,0,2)",
    ]
    for src in [a, b]:
        seq.extend(f"v_mov_b32 v{i}, {value}" for i in range(src, src + width))
    seq.extend(["s_mov_b32 s40, 3", ".Lwarm_%=:"])
    seq.extend(f"v_mov_b32 v{i}, 0" for i in dest)
    seq.extend([DRAIN, "s_barrier", "s_getreg_b32 %[start], hwreg(29,0,20)"])
    seq.extend(timed(row))
    seq.extend(
        [
            "s_getreg_b32 %[end], hwreg(29,0,20)",
            "s_sub_u32 s40, s40, 1",
            "s_cmp_lg_u32 s40, 0",
            "s_cbranch_scc1 .Lwarm_%=",
            "s_setreg_imm32_b32 hwreg(26,0,2), 0",
            "s_nop 3",
            "v_mov_b32 %[bad], 0",
        ]
    )
    for i in dest:
        seq.extend([f"v_xor_b32 v{i}, %[ref], v{i}", f"v_or_b32 %[bad], v{i}, %[bad]"])
    body = "".join(f'"{s}\\n"\n' for s in seq)
    clobber = ",".join(f'"v{i}"' for i in range(a, dest.stop))
    return f"""extern "C" __global__ void probe{index}(uint4 *out, unsigned nonce) {{
        unsigned start,end,mode,bad;
        asm volatile({body}
        : [start]"=&s"(start),[end]"=&s"(end),[mode]"=&s"(mode),[bad]"=&v"(bad)
        : [ref]"s"(__float_as_uint(float({expected})))
        : "memory","s40","scc",{clobber});
        out[threadIdx.x]=make_uint4((end-start)&0xfffff,mode,bad,nonce);
    }}"""


def generate(rows):
    kernels = [kernel(i, row) for i, row in enumerate(rows)]
    symbols = ",".join(f"(const void*)probe{i}" for i in range(len(rows)))
    return "\n".join(
        [
            *kernels,
            f"const void* probes[]={{{symbols}}};",
            f"constexpr unsigned samples={SAMPLES};",
        ]
    )


def verify_isa(text, rows):
    sections = re.split(r"(?m)^[0-9a-fA-F]+ <probe(\d+)>:\s*$", text)
    require(len(sections) == 2 * len(rows) + 1, "missing probe kernel")
    seen = set()
    for key, body in zip(sections[1::2], sections[2::2]):
        idx = int(key)
        require(0 <= idx < len(rows) and idx not in seen, "kernel ID")
        seen.add(idx)
        lines = [s.split("//", 1)[0].strip() for s in body.splitlines()]
        modes = [
            (i, s.rsplit(",", 1)[-1].strip())
            for i, s in enumerate(lines)
            if s.startswith("s_setreg")
        ]
        clock = [i for i, s in enumerate(lines) if "HW_REG_SHADER_CYCLES" in s]
        require(
            len(clock) == 2
            and [v for i, v in modes] == ["2", "0"]
            and modes[0][0] < clock[0] < clock[1] < modes[1][0],
            "mode or timer",
        )
        chunk = lines[clock[0] + 1 : clock[1]]
        asm = timed(rows[idx])
        require([x.replace("_e32 ", " ") for x in chunk] == asm, "timed ISA mismatch")


def compile_probe(directory):
    rows = list(panel())
    source = directory / "drain.inc"
    source.write_text(generate(rows))
    exe = directory / "bench"
    subprocess.run(
        [
            CORE / "bin/hipcc",
            "--offload-arch=gfx1100",
            "-O2",
            "-I",
            directory,
            ROOT / "drain.hip",
            "-o",
            exe,
        ],
        check=True,
    )
    objdump = LLVM / "llvm-objdump"
    subprocess.run(
        [objdump, "--offloading", exe.name],
        cwd=directory,
        check=True,
        stdout=subprocess.PIPE,
    )
    (co,) = directory.glob("bench.*gfx1100")
    isa = directory / "bench.isa"
    with isa.open("x") as stream:
        subprocess.run(
            [objdump, "-d", "--no-show-raw-insn", co], stdout=stream, check=True
        )
    verify_isa(isa.read_text(), rows)
    return {p.name: sha(p) for p in (source, exe, co, isa)}


def read_samples(lines, rows):
    result = {}
    for line in lines:
        rep, k, waves, *packets = map(int, line.split())
        require(
            0 <= rep < SAMPLES and 0 <= k < len(rows) and waves in WAVES,
            "sample identity",
        )
        key = (rep, k, waves)
        require(
            key not in result and len(packets) == 4 * waves, "duplicate or short sample"
        )
        nonce = 1 + k + WAVES.index(waves) * len(rows) + rep * len(WAVES) * len(rows)
        for i in range(0, len(packets), 4):
            ticks, mode, bad, tag = packets[i : i + 4]
            require((mode, bad, tag) == (2, 0, nonce), "mode, output or nonce")
            require(0 < ticks < 1 << 19, "timer range")
        result[key] = packets[::4]
    require(len(result) == len(rows) * len(WAVES) * SAMPLES, "incomplete panel")
    return result


def summary(values):
    ordered = sorted(values)
    return {
        "median": median(ordered),
        "p10": ordered[len(ordered) // 10],
        "p90": ordered[-1 - len(ordered) // 10],
    }


def analyze(lines):
    rows = list(panel())
    data = read_samples(lines, rows)
    index = {r: i for i, r in enumerate(rows)}
    results = []
    lo, mid, hi = LENGTHS
    for waves in WAVES:
        for kind, chains, shift in sorted({r[:3] for r in rows}):

            def vector(n, g, kind=kind, chains=chains, shift=shift, waves=waves):
                k = index[kind, chains, shift, n, g]
                return [max(data[rep, k, waves]) for rep in range(WARM, SAMPLES)]

            steady = [(b - a) / (hi - lo) for a, b in zip(vector(lo, 0), vector(hi, 0))]
            residual = [
                b - (a + c) / 2
                for a, b, c in zip(vector(lo, 0), vector(mid, 0), vector(hi, 0))
            ]
            require(median(steady) > 0, "nonpositive tail-only slope")
            buckets = []
            for n, g in product(LENGTHS, GROUPS):
                times = vector(n, g)
                drains = n // g if g else 1
                item = {
                    "length": n,
                    "group": g,
                    "drains": drains,
                    "ticks": summary(times),
                }
                if g:
                    extra = [
                        (a - b) / (drains - 1) for a, b in zip(times, vector(n, 0))
                    ]
                    item["extra_per_drain"] = summary(extra)
                    item["effective_interval"] = summary(
                        [x + y for x, y in zip(steady, extra)]
                    )
                buckets.append(item)
            results.append(
                {
                    "waves": waves,
                    "pipe": kind,
                    "chains": chains,
                    "shift": shift,
                    "tail_only_slope": summary(steady),
                    "middle_residual": summary(residual),
                    "rows": buckets,
                }
            )
    return results


def collect(directory):
    sources = compile_probe(directory)
    raw = directory / "ticks"
    subprocess.run([directory / "bench", raw], check=True)
    sources[raw.name] = sha(raw)
    return {
        "schema": "gfx1100-drain/1",
        "mode": 2,
        "arch": "gfx1100",
        "tg": 1,
        "waves": WAVES,
        "samples": SAMPLES,
        "warmup": WARM,
        "unit": "GFX SCLK",
        "reduction": "max wave per TG",
        "artifacts": sources,
        "results": analyze(raw.read_text().splitlines()),
    }
