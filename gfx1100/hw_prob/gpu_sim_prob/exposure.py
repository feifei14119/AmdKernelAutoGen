"""Paired load-to-use exposure after a fully drained producer on gfx1100."""

import re
import subprocess
from itertools import product
from pathlib import Path

from .common import CORE, LLVM, require, sha
from .drain import DRAIN, KINDS, summary

ROOT = Path(__file__).parent
WAVES = (1, 2, 4, 8)
WARM, SAMPLES = 3, 27
PREFIX = ("none", "distinct", "reuse")
WIDTH = (1, 2, 4)
START = "s_getreg_b32 %[start], hwreg(29,0,20)"
END = START.replace("start", "end")


def gaps(pipe):
    scale = {"matrix": 1, "vector": 8, "trans": 2}[pipe]
    return tuple(n * scale for n in (0, 2, 4, 8, 16, 32, 64))


def panel():
    for pipe, prefix in product(KINDS, PREFIX):
        for gap in gaps(pipe):
            yield pipe, prefix, gap, "control", 0
            for space, width in product(("global", "ds"), WIDTH):
                yield pipe, prefix, gap, space, width


def reg(i, n):
    return f"v{i}" if n == 1 else f"v[{i}:{i+n-1}]"


def work(pipe, dst, src):
    op = KINDS[pipe]
    if pipe == "matrix":
        return f"{op} {reg(dst,8)}, {reg(src,8)}, v[24:31], {reg(dst,8)}"
    if pipe == "trans":
        return f"{op} v{dst}, v{src}"
    return f"{op} v{dst}, v{src}, v24"


def timed(row):
    pipe, prefix, gap, space, width = row
    ops = []
    if prefix != "none":
        ops.extend([work(pipe, 32, 16 if prefix == "reuse" else 8), DRAIN])
    if width:
        addr = "v60, s[40:41]" if space == "global" else "v60"
        ops.append(f"{space}_load_b{32*width} {reg(16,width)}, {addr}")
    ops.extend(work(pipe, 64 + 8 * (i % 4), 24) for i in range(gap))
    ops.extend(["s_waitcnt 0", work(pipe, 48, 16), DRAIN])
    return ops


def kernel(index, row):
    pipe, prefix, gap, space, width = row
    matrix = pipe == "matrix"
    depth = 8 if matrix else 1
    one = "0x3c003c00" if matrix else "0x3f800000"
    seq = [
        "s_waitcnt 0",
        "s_waitcnt_depctr 0",
        "s_setreg_imm32_b32 hwreg(26,0,2), 2",
        "s_nop 3",
        "s_getreg_b32 %[mode], hwreg(26,0,2)",
        "v_mov_b32 v60, %[off]",
        "s_mov_b32 s42, 3",
    ]
    if space == "ds":
        seq += [f"v_mov_b32 v{i}, %[data]" for i in range(56, 56 + width)]
        seq += [DRAIN, f"ds_store_b{32*width} v60, {reg(56,width)}", "s_waitcnt lgkmcnt(0)"]
    seq += [".Lrepeat_%=:", "s_cmp_eq_u32 s42, 1", "s_cselect_b64 s[40:41], %[ptr], %[prime]"]
    seq += [f"v_mov_b32 v{i}, {one}" for i in range(8, 32)]
    seq += [f"v_mov_b32 v{i}, 0" for d in (32, 48, 64, 72, 80, 88) for i in range(d, d+depth)]
    seq += [DRAIN, "s_barrier", START, *timed(row), END,
            "s_sub_u32 s42, s42, 1", "s_cmp_lg_u32 s42, 0", "s_cbranch_scc1 .Lrepeat_%=",
            "s_setreg_imm32_b32 hwreg(26,0,2), 0", "s_nop 3", "v_mov_b32 %[bad], 0"]
    checks = [(i, "%[data]") for i in range(16, 16 + width)]
    for j in range(depth):
        checks += [(48 + j, "%[result]"), (32 + j, "%[prior]")]
        for t in range(4):
            n = (gap + 3 - t) // 4
            checks.append((64 + 8*t + j, f"0x{bits((16*n if matrix else 2) if n else 0):08x}"))
    for dst, expected in checks:
        seq += [f"v_xor_b32 v{dst}, {expected}, v{dst}", f"v_or_b32 %[bad], v{dst}, %[bad]"]
    asm = "".join(f'"{s}\\n"\n' for s in seq)
    clobber = ",".join(f'"v{i}"' for i in range(8, 96))
    prior = bits(0 if prefix == "none" else 16 if matrix else 2)
    # Each FP16 pair (0, 2.25) replaces (1, 1). All lanes agree.
    if not width:
        expected = "prior_one"
    elif matrix:
        expected = f"(16.0f - {width} * (alternate ? -0.25f : 2.0f))"
    elif pipe == "vector":
        expected = "(alternate ? 5.0f : 1.0f)"
    else:
        expected = "(alternate ? 16.0f : 1.0f)"
    return f"""extern "C" __global__ void probe{index}(uint4 *out, unsigned nonce,
                    const unsigned *ptr, const unsigned *prime, unsigned alternate) {{
        unsigned start,end,mode,bad;
        const float prior_one = {16 if matrix else 2};
        unsigned data = alternate ? 0x40800000u : 0;
        asm volatile({asm}
            : [start]"=&s"(start),[end]"=&s"(end),[mode]"=&s"(mode),[bad]"=&v"(bad)
            : [off]"v"(threadIdx.x * {4 * max(width,1)}u), [ptr]"s"(ptr), [prime]"s"(prime),
              [prior]"s"({prior}u), [result]"s"(__float_as_uint({expected})), [data]"s"(data)
            : "memory","s40","s41","s42","scc",{clobber});
        out[threadIdx.x]=make_uint4((end-start)&0xfffff,mode,bad,nonce);
    }}"""


def bits(n):
    import struct
    return int.from_bytes(struct.pack("<f", n), "little")


def generate(rows, *, make_kernel=kernel):
    kernels = [make_kernel(i, row) for i, row in enumerate(rows)]
    symbols = ",".join(f"(const void*)probe{i}" for i in range(len(rows)))
    reads = ",".join(str(int(row[3] == "global")) for row in rows)
    return "\n".join([*kernels, f"const void* probes[]={{{symbols}}};",
                      f"constexpr unsigned is_global[]={{{reads}}};",
                      f"constexpr unsigned samples={SAMPLES}, waves[]={{{','.join(map(str,WAVES))}}};"])


def compile_probe(directory, rows=None, *, make_kernel=kernel, body=timed):
    rows = list(panel()) if rows is None else rows
    source = directory / "exposure.inc"
    source.write_text(generate(rows, make_kernel=make_kernel))
    exe = directory / "bench"
    subprocess.run([CORE / "bin/hipcc", "--offload-arch=gfx1100", "-O2", "-I", directory,
                    ROOT / "exposure.hip", "-o", exe], check=True)
    objdump = LLVM / "llvm-objdump"
    subprocess.run([objdump, "--offloading", exe.name], cwd=directory, check=True, stdout=subprocess.PIPE)
    (co,) = directory.glob("bench.*gfx1100")
    isa = directory / "bench.isa"
    with isa.open("x") as out:
        subprocess.run([objdump, "-d", "--no-show-raw-insn", co], stdout=out, check=True)
    verify_isa(isa.read_text(), rows, body_fn=body)
    return {p.name: sha(p) for p in (source, exe, co, isa)}


def verify_isa(text, rows, *, body_fn=timed):
    sections = re.split(r"(?m)^[0-9a-fA-F]+ <probe(\d+)>:\s*$", text)
    require(len(sections) == 2 * len(rows) + 1, "missing probe kernel")
    seen = set()
    for key, body in zip(sections[1::2], sections[2::2]):
        idx = int(key)
        require(0 <= idx < len(rows) and idx not in seen, "kernel ID")
        seen.add(idx)
        code = [s.split("//", 1)[0].strip().replace("_e32 ", " ") for s in body.splitlines()]
        modes = [i for i, s in enumerate(code) if s.startswith("s_setreg")]
        clocks = [i for i, s in enumerate(code) if "HW_REG_SHADER_CYCLES" in s]
        require([code[i] for i in modes] == [
            "s_setreg_imm32_b32 hwreg(26, 0, 2), 2", "s_setreg_imm32_b32 hwreg(26, 0, 2), 0"
        ] and len(clocks) == 2 and modes[0] < clocks[0] < clocks[1] < modes[1], "mode or timer")
        a, b = clocks
        require(code[a-2:a] == [DRAIN, "s_barrier"], "entry guard")
        require(all(re.fullmatch(r"s_getreg_b32 s\d+, hwreg\(HW_REG_SHADER_CYCLES, 0, 20\)",code[t])
                    for t in clocks), "clock field")
        wait = "s_waitcnt vmcnt(0) expcnt(0) lgkmcnt(0)"
        expected = [wait if s == "s_waitcnt 0" else s for s in body_fn(rows[idx])]
        require(code[a+1:b] == expected, f"timed ISA mismatch at {idx}")
        before = code[modes[0]+1:a]
        require(sum(x.startswith("s_cselect_b64 s[40:41],") for x in before) == 1
                and "s_mov_b32 s42, 3" in before and "s_cmp_eq_u32 s42, 1" in before
                and code[b+1:b+3] == ["s_sub_u32 s42, s42, 1", "s_cmp_lg_u32 s42, 0"]
                and code[b+3].startswith("s_cbranch_scc1 "), "warmup loop")
        if rows[idx][3] == "ds":
            width = rows[idx][4]
            op = f"ds_store_b{width*32} v60, {reg(56,width)}"
            require(op in before, "missing LDS initialization")
            i = before.index(op)
            require(before[i-1:i+2] == [DRAIN, op, "s_waitcnt lgkmcnt(0)"], "LDS guard")


def cases(rows):
    for k, row in enumerate(rows):
        for wi, waves in enumerate(WAVES):
            for rotate in range(2 if row[3] == "global" else 1):
                yield (k, waves, rotate), (k * len(WAVES) + wi) * 2 + rotate


def read_samples(lines, rows):
    ids = dict(cases(rows))
    count = len(rows) * 2 * len(WAVES)
    data = {}
    used = set()
    for line in lines:
        rep, k, waves, rotate, page, *packets = map(int, line.split())
        case = (k, waves, rotate)
        require(case in ids and 0 <= rep < SAMPLES, "sample identity")
        key = (rep, *case)
        require(key not in data and len(packets) == 4 * waves, "duplicate or short sample")
        if rotate:
            require(2 <= page < 65536 and page not in used and page%2 == rep%2, "rotating address")
            used.add(page)
        else:
            require(page == rep % 2, "prime address")
        nonce = 1 + ids[case] + rep * count
        for i in range(0, len(packets), 4):
            ticks, mode, bad, tag = packets[i:i+4]
            require((mode, bad, tag) == (2, 0, nonce), "mode, output or nonce")
            require(0 < ticks < 1 << 19, "timer range")
        data[key] = packets[::4]
    require(len(data) == len(ids) * SAMPLES, "incomplete samples")
    return data


def diff(a, b):
    return [x-y for x,y in zip(a,b,strict=True)]


def classify(points):
    """Bracket on the sampled grid only. Never interpolate or force monotonicity."""
    visible, unresolved = [], []
    for p in points:
        cost = p["excess"]
        noise = p["control"]["p90"] - p["control"]["p10"]
        if cost["p10"] > noise:
            visible.append(p["gap"])
            p["state"] = "visible"
        elif -noise <= cost["p10"] and cost["p90"] <= noise:
            unresolved.append(p["gap"])
            p["state"] = "within_control_spread"
        else:
            p["state"] = "uncertain"
    last = max(visible, default=None)
    first = min(unresolved, default=None)
    return dict(last_visible=last, first_within_spread=first,
                reversed=last is not None and first is not None and last > first)


def analyze(lines):
    rows = list(panel())
    data = read_samples(lines, rows)
    index = {r: i for i, r in enumerate(rows)}
    results = []
    modes = [("ds", 0, "local"), ("global", 0, "primed"), ("global", 1, "rotating")]
    for pipe, prefix, width, waves, mode in product(KINDS, PREFIX, WIDTH, WAVES, modes):
        space, rotate, policy = mode

        def vector(n, pre=prefix, *, control=False, rotate=rotate, pipe=pipe,
                   width=width, space=space, waves=waves):
            k = index[(pipe, pre, n, "control" if control else space, 0 if control else width)]
            r = 0 if control else rotate
            return [max(data[i, k, waves, r]) for i in range(WARM,SAMPLES)]

        points = []
        c0 = vector(0, control=True)
        excess0 = diff(vector(0), c0)
        for gap in gaps(pipe):
            control = vector(gap, control=True)
            values = vector(gap)
            excess = diff(values, control)
            point = dict(gap=gap, ticks=summary(values), control=summary(control),
                         independent_ticks=summary(diff(control, c0)), excess=summary(excess),
                         hidden=summary(diff(excess0, excess)))
            if prefix == "reuse":
                alt = diff(vector(gap, "distinct"), vector(gap, "distinct", control=True))
                point["reuse_contrast"] = summary(diff(excess, alt))
            if rotate:
                point["rotation_contrast"] = summary(diff(values, vector(gap, rotate=0)))
            points.append(point)
        results.append(dict(pipe=pipe, prefix=prefix, width_bits=32*width, waves=waves,
                            space=space, policy=policy, bracket=classify(points), points=points))
    return results


def collect(directory):
    hashes = compile_probe(directory)
    raw = directory / "ticks"
    subprocess.run([directory / "bench", raw], check=True)
    hashes["ticks"] = sha(raw)
    return dict(schema="gfx1100-exposure/1", arch="gfx1100", mode=2, tg=1,
                profiles=list(panel()), waves=WAVES, samples=SAMPLES, warmup=WARM,
                unit="SHADER_CYCLES", reduction="max wave within TG, paired by repetition",
                page_bytes=4096, pages=65536, timed_pass=3, artifacts=hashes,
                interpretation="Empirical paired contrasts only. Cache level, issue cycle, "
                "retirement, universal latency bounds and unsampled gaps remain unknown.",
                results=analyze(raw.read_text().splitlines()))
