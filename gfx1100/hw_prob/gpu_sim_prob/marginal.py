"""Mode 2 mixed-issue slopes. Empirical finite differences, never hardware floors."""

import subprocess
from itertools import product

from . import exposure as e
from .common import require, sha
from .drain import DRAIN, KINDS, summary

LENGTHS = (4, 8, 12)
# Instructions per read. Two matrix placements test absorption by bank slack.
RATES = {"vector": (8, 32), "trans": (2, 8), "matrix": (1, 2)}
SHAPES = tuple(
    (pipe, rate, burst, shift)
    for pipe, rates in RATES.items()
    for rate in rates
    for burst in (1, 2)
    for shift in ((0, 1) if pipe == "matrix" else (0,))
)


def panel():
    for shape, n in product(SHAPES, LENGTHS):
        for space, width in [("control", 0), ("nop", 0), *product(("ds", "global"), e.WIDTH)]:
            yield (*shape[:1], shape[1:], n, space, width)


def timed(row):
    pipe, (rate, burst, shift), n, space, width = row
    require(n in LENGTHS and (pipe, rate, burst, shift) in SHAPES, "invalid shape")
    require((space in ("control", "nop") and width == 0)
            or (space in ("ds", "global") and width in e.WIDTH), "invalid memory operation")
    return sequence(row)


def sequence(row, before=(), after=()):
    pipe, (rate, burst, shift), n, space, width = row
    require(n > 0 and n <= 12 and n % burst == 0 and n*rate % 4 == 0, "ragged stream")
    seq = []
    for k in range(0, n, burst):
        seq.extend(before)
        for i in range(k, k + burst):
            if width:
                dst = e.reg(100 + 4*i, width)
                addr = "v60, s[40:41]" if space == "global" else "v60"
                seq.append(f"{space}_load_b{width*32} {dst}, {addr}")
            elif space == "nop":
                seq.append("s_nop 0")
        seq.extend(after)
        for j in range(k*rate, (k+burst)*rate):
            c = 64 + 8*(j % 4) + 2*shift
            op = KINDS[pipe]
            if pipe == "matrix":
                r = e.reg(c, 8)
                seq.append(f"{op} {r}, v[16:23], {e.reg(24+shift,8)}, {r}")
            elif pipe == "trans":
                seq.append(f"{op} v{c}, v16")
            else:
                seq.append(f"{op} v{c}, v16, v24")
    return [*seq, "s_waitcnt 0", DRAIN]


def kernel(index, row, *, instructions=None, extra_clobbers=()):
    pipe, (rate, burst, shift), n, space, width = row
    matrix = pipe == "matrix"
    one = "0x3c003c00" if matrix else "0x3f800000"
    outputs = [64 + 2*shift + i*8 + j for i in range(4) for j in range(8 if matrix else 1)]
    # Do not alias any result with an arithmetic destination, even for a shifted chain.
    loaded = [100 + 4*i + j for i in range(n) for j in range(width)]
    require(set(loaded).isdisjoint(outputs), "register overlap")
    seq = [
        "s_waitcnt 0", "s_waitcnt_depctr 0", "s_setreg_imm32_b32 hwreg(26,0,2), 2",
        "s_nop 3", "s_getreg_b32 %[mode], hwreg(26,0,2)", "v_mov_b32 v60, %[off]",
        "s_mov_b32 s42, 3",
    ]
    if space == "ds":
        seq += [f"v_mov_b32 v{i}, %[data]" for i in range(56, 56 + width)]
        seq += [DRAIN, f"ds_store_b{32*width} v60, {e.reg(56,width)}", "s_waitcnt lgkmcnt(0)"]
    seq += [".Lrepeat_%=:", "s_cmp_eq_u32 s42, 1", "s_cselect_b64 s[40:41], %[ptr], %[prime]"]
    seq += [f"v_mov_b32 v{i}, {one}" for i in range(16, 33)]
    seq += [f"v_mov_b32 v{i}, 0" for i in outputs]
    seq += [f"v_mov_b32 v{i}, -1" for i in range(100, 148)]
    seq += [".p2align 7", DRAIN, "s_barrier", e.START, *(timed(row) if instructions is None else instructions), e.END,
            "s_sub_u32 s42, s42, 1", "s_cmp_lg_u32 s42, 0", "s_cbranch_scc1 .Lrepeat_%=",
            "s_setreg_imm32_b32 hwreg(26,0,2), 0", "s_nop 3", "v_mov_b32 %[bad], 0"]
    for registers, expected in ((loaded, "%[data]"), (outputs, "%[expect]")):
        for dst in registers:
            seq += [f"v_xor_b32 v{dst}, {expected}, v{dst}", f"v_or_b32 %[bad], v{dst}, %[bad]"]
    asm = "".join(f'"{s}\\n"\n' for s in seq)
    clobber = ",".join(f'"v{i}"' for i in range(16, 148))
    if instructions is not None:
        clobber += ',"s43"'
    clobber += "".join(f',"s{r}"' for r in extra_clobbers)
    expected = e.bits(16*n*rate//4 if matrix else 2)
    return f"""extern "C" __global__ void probe{index}(uint4 *out, unsigned nonce,
                    const unsigned *ptr, const unsigned *prime, unsigned alternate) {{
        unsigned start,end,mode,bad;
        unsigned data = alternate ? 0x40800000u : 0;
        asm volatile({asm}
            : [start]"=&s"(start),[end]"=&s"(end),[mode]"=&s"(mode),[bad]"=&v"(bad)
            : [off]"v"(threadIdx.x * {4 * max(width,1)}u), [ptr]"s"(ptr), [prime]"s"(prime),
              [expect]"s"({expected}u), [data]"s"(data)
            : "memory","s40","s41","s42","scc",{clobber});
        out[threadIdx.x]=make_uint4((end-start)&0xfffff,mode,bad,nonce);
    }}"""


def compile_probe(directory):
    rows = list(panel())
    result = e.compile_probe(directory, rows, make_kernel=kernel, body=timed)
    verify_alignment((directory / "bench.isa").read_text(), len(rows))
    return result


def verify_alignment(text, count):
    import re

    clocks = re.findall(r"HW_REG_SHADER_CYCLES[^\n]+// ([0-9a-fA-F]+):", text)
    require(len(clocks) == count*2 and all(int(pc, 16) % 128 == 8 for pc in clocks[::2]),
            "misaligned clock window")


def slopes(series):
    """Per-repetition contrasts avoid treating distinct waves as replicates."""
    a, b, c = LENGTHS
    require(c-b == b-a, "uneven grid")
    samples = list(zip(*(series[n] for n in LENGTHS), strict=True))
    slope = [(z-x)/(c-a) for x, _, z in samples]
    return dict(
        points={str(n): summary(series[n]) for n in LENGTHS},
        slope=summary(slope),
        first=summary([(y-x)/(b-a) for x, y, _ in samples]),
        last=summary([(z-y)/(c-b) for _, y, z in samples]),
        intercept=summary([x-a*s for (x, _, _), s in zip(samples, slope, strict=True)]),
        midpoint_residual=summary([y-(x+z)/2 for x, y, z in samples]),
    )


def analyze(lines):
    rows = list(panel())
    data = e.read_samples(lines, rows)
    index = {r: i for i, r in enumerate(rows)}
    results = []
    policies = [("ds", 0, "local"), ("global", 0, "primed"), ("global", 1, "rotating")]
    for shape, waves, width, mode in product(SHAPES, e.WAVES, e.WIDTH, policies):
        pipe, rate, burst, shift = shape
        space, rotate, policy = mode

        def samples(kind):
            out = {}
            for n in LENGTHS:
                k = index[pipe, shape[1:], n, kind, width if space == kind else 0]
                r = rotate if kind == space else 0
                out[n] = [max(data[i, k, waves, r]) for i in range(e.WARM, e.SAMPLES)]
            return out

        mixed, nop, control = map(samples, (space, "nop", "control"))
        def paired(first, second):
            return slopes({n: e.diff(first[n], second[n]) for n in LENGTHS})

        results.append(dict(
            pipe=pipe, per_read=rate, burst=burst, shift=shift, waves=waves,
            width_bits=width*32, space=space, policy=policy,
            mixed=slopes(mixed), arithmetic=slopes(control),
            extra_vs_arithmetic=paired(mixed, control),
            extra_vs_nop=paired(mixed, nop),
            nop_vs_arithmetic=paired(nop, control),
        ))
    return results


def collect(directory):
    hashes = compile_probe(directory)
    raw = directory / "ticks"
    subprocess.run([directory / "bench", raw], check=True)
    hashes["ticks"] = sha(raw)
    return dict(
        schema="gfx1100-marginal/1", arch="gfx1100", mode=2, tg=1,
        profiles=list(panel()), waves=e.WAVES, samples=e.SAMPLES, warmup=e.WARM,
        unit="SHADER_CYCLES", slope_unit="SHADER_CYCLES per added packet (one read)",
        reduction="max wave within TG, paired by repetition", artifacts=hashes,
        interpretation="Empirical slope, not a physical lower bound. One address per lane, "
                       "global rotating changes the page between launches only. Queue pressure, "
                       "fetch, return service, final wait and cache effects may remain.",
        results=analyze(raw.read_text().splitlines()))
