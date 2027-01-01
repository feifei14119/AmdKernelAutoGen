"""Mode 2 matrix accumulation throughput versus physical operand placement."""

from itertools import product
from pathlib import Path
from statistics import median
import subprocess

from .common import CORE, require, sha

ROOT = Path(__file__).parent
ISA = "v_wmma_f32_16x16x16_f16"


def panel():
    # Full placement factorial, then independent chain counts, register
    # translations and body sizes. Do not pool different dependence regimes.
    for a, b, c in product(range(4), repeat=3):
        yield (4, 16, 4 + a, 16 + b, 32 + c, 1, 1)
    for chains, length in [(1, 8), (2, 8), (8, 24)]:
        for b, c in product(range(4), repeat=2):
            yield (chains, length, 12, 24 + b, 48 + c, 1, 1)
    # Separate validation family with independently rotating sources.
    for a, b, c in product(range(4), repeat=3):
        yield (6, 18, 8 + a, 40 + b, 84 + c, 3, 4)


def generate(rows, waves):
    out = [
        "#define SAVE_PHASE",
        f"constexpr int waves={waves},cases={len(rows)};",
        'extern "C" __global__ void mixed_loop(unsigned*ticks,const unsigned*,unsigned n){',
        "unsigned start,end,bad;",
    ]
    for i, (chains, length, a, b, c, left, right) in enumerate(rows):
        require(length % chains == 0, "incomplete chain")
        acc = range(c, c + 8 * chains)
        seq = ["s_setreg_imm32_b32 hwreg(26,0,2), 2", "s_mov_b32 s40, %[n]"]
        seq.extend(
            f"v_mov_b32 v{k}, 0x3c003c00"
            for r, count in ((a, left), (b, right))
            for k in range(r, r + 8 * count)
        )
        seq.extend(f"v_mov_b32 v{k}, 0" for k in acc)
        seq.extend(
            [
                "s_waitcnt_depctr depctr_va_vdst(0)",
                "s_barrier",
                "s_getreg_b32 %[start], hwreg(HW_REG_SHADER_CYCLES)",
                f".Lbody{i}_%=:",
            ]
        )
        for j in range(length):
            d = c + 8 * (j % chains)
            x, y = a + 8 * (j % left), b + 8 * ((j // left) % right)
            seq.append(
                f"{ISA} v[{d}:{d + 7}], v[{x}:{x + 7}], v[{y}:{y + 7}], v[{d}:{d + 7}]"
            )
        seq.extend(
            [
                "s_sub_u32 s40,s40,1",
                "s_cmp_lg_u32 s40,0",
                f"s_cbranch_scc1 .Lbody{i}_%=",
                "s_waitcnt_depctr depctr_va_vdst(0)",
                "s_getreg_b32 %[end], hwreg(HW_REG_SHADER_CYCLES)",
                "s_setreg_imm32_b32 hwreg(26,0,2), 0",
                "v_mov_b32 %[bad], 0",
            ]
        )
        for k in acc:
            seq.extend(
                [f"v_xor_b32 v{k}, %[expected], v{k}", f"v_or_b32 %[bad], v{k}, %[bad]"]
            )
        out.append(
            "asm volatile("
            + "".join('"' + s + '\\n"\n' for s in seq)
            + ': [start]"=&s"(start), [end]"=&s"(end), [bad]"=&v"(bad)'
            + f' : [n]"s"(n), [expected]"s"(__float_as_uint(float(n*{16 * length // chains})))'
            + ' : "memory","scc","s40",'
            + ",".join(f'"v{k}"' for k in range(4, 135))
            + ");"
        )
        out.append(f"""{{
        unsigned mismatch = __ballot(bad != 0);
        unsigned idx = {i}*48*waves+blockIdx.x*waves+threadIdx.x/32;
        if(threadIdx.x%32==0) {{
            ticks[idx]=(end-start)&0xfffff;
            ticks[cases*48*waves+idx]=mismatch;
        }}
        }}""")
    return "\n".join(out + ["}"])


def analyze(lines, rows, waves):
    data = {}
    width = 48 * waves
    size = len(rows) * width
    for line in lines:
        n, rep, *values = map(int, line.split())
        require(
            len(values) == 2 * size and not any(values[size:]),
            "bad accumulator or missing samples",
        )
        require((n, rep) not in data, "duplicate sample")
        data[n, rep] = values[:size]
    require(set(data) == set(product((64, 192, 320), range(6))), "incomplete panel")
    for i, (chains, length, a, b, c, left, right) in enumerate(rows):

        def ticks(n, rep):
            v = data[n, rep][i * width : (i + 1) * width]
            require(0 < min(v) and max(v) < (1 << 19), "timer range")
            return median(max(v[j : j + waves]) for j in range(0, width, waves))

        slopes, residuals = [], []
        for rep in range(1, 6):
            lo, mid, hi = (ticks(n, rep) for n in (64, 192, 320))
            require(hi > mid > lo, "nonmonotonic sample")
            slopes.append((hi - lo) / (256 * length))
            residuals.append(mid - (lo + hi) / 2)
        yield dict(
            chains=chains,
            length=length,
            bases=[a, b, c],
            sources=[left, right],
            cycles=median(slopes),
            spread=max(slopes) - min(slopes),
            holdout=median(residuals),
        )


def collect(directory, waves):
    rows = list(panel())
    inc, exe, raw = (directory / name for name in ("loops.inc", "bench", "ticks"))
    inc.write_text(generate(rows, waves))
    subprocess.run(
        [
            CORE / "bin/hipcc",
            "-O3",
            "--offload-arch=gfx1100",
            "-I",
            directory,
            ROOT / "mixed.hip",
            "-o",
            exe,
        ],
        check=True,
    )
    subprocess.run([exe, raw, "long"], check=True)
    return dict(
        isa=ISA,
        mode=2,
        waves=waves,
        tg=48,
        unit="GFX SCLK/instruction",
        input_sha256=sha(inc),
        ticks_sha256=sha(raw),
        binary_sha256=sha(exe),
        rows=list(analyze(raw.read_text().splitlines(), rows, waves)),
    )
