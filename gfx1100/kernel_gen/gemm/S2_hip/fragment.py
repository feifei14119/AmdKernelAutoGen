"""Emit the HIP reference for direct and one-sided K16 fragment mappings."""

from S2_hip.reference import compute, entry, method, template


def _fragment(r, side, index):
    f = r.fragments[side, index]
    return f"frag{side}{index}[step % {f.depth}]"


def _direct(side, axis):
    x = side.lower()
    return method(f"Half16 read_direct_{x}(unsigned index, unsigned t) const", [
        f"const unsigned row = block_{axis} + wave_{axis} + index * kWmmaK + lane_row16;",
        "const unsigned k = t * kWmmaK;",
        f"Half8 pair[] = {{load_pack16(addr_global_{x}({side}, row, k, ld{x})),",
        f"                load_pack16(addr_global_{x}({side}, row, k + kPackK, ld{x}))}};",
        "return __builtin_bit_cast(Half16, pair);",
    ])


def _staged(r, axis, dim):
    side = r.staged
    x = side.lower()
    yield f"""
    // ---- Cooperatively fill one panel, then read two packs per K16 ---------
    Half8 copy[BuffCnt][kRepeat{dim}];

    __device__ __forceinline__ Half8* addr_lds_{x}_store(unsigned slot, unsigned i) const {{
        const unsigned pack = tid % kPacks;
        const unsigned row = tid / kPacks + kRowsPerGroup * i;
        return &lds[slot][pack][lds_swizzle_row(row, pack)];
    }}

    __device__ __forceinline__ const Half8* addr_lds_{x}_load(
        unsigned slot, unsigned i, unsigned pack) const {{
        const unsigned row = wave_{axis} + i * kWmmaK + lane_row16;
        return &lds[slot][pack][lds_swizzle_row(row, pack)];
    }}

    __device__ __forceinline__ void prefetch(unsigned q) {{
        const unsigned k = q * TileK + (tid % kPacks) * kPackK;
#pragma unroll
        for (unsigned i = 0; i < kRepeat{dim}; ++i) {{
            const unsigned row = block_{axis} + tid / kPacks + kRowsPerGroup * i;
            copy[q % BuffCnt][i] = load_pack16(addr_global_{x}({side}, row, k, ld{x}));
        }}
    }}

    __device__ __forceinline__ void publish(unsigned q) {{
#pragma unroll
        for (unsigned i = 0; i < kRepeat{dim}; ++i)
            *addr_lds_{x}_store(q % BuffCnt, i) = copy[q % BuffCnt][i];
    }}

    __device__ __forceinline__ Half16 read_k16(unsigned i, unsigned step) const {{
        const unsigned slot = (step / kSteps) % BuffCnt;
        const unsigned pack = (step % kSteps) * (kWmmaK / kPackK);
        Half8 pair[] = {{*addr_lds_{x}_load(slot, i, pack),
                        *addr_lds_{x}_load(slot, i, pack + 1)}};
        return __builtin_bit_cast(Half16, pair);
    }}"""
    yield method("void fill_lds_fragments(unsigned step)", [
        f"{_fragment(r, side, i)} = read_k16({i}, step);" for i in range(r.panel)
    ])


def _load(f, t):
    return (f"if ({t} < steps) frag{f.side}{f.index}[({t}) % {f.depth}] = "
            f"read_direct_{f.side.lower()}({f.index}, {t});")


def render_hip(r):
    dim = "M" if r.staged == "A" else "N"
    code = [f"""// FP16 RCR -> FP32 with independent K16 rings {r.depths}
#define TileM {32*r.m}
#define TileN {32*r.n}
#define TileK 32
#define WaveM 2
#define WaveN 2
#define WaveCnt (WaveM * WaveN)
#define BuffCnt {2 if r.staged else 0}

{template("types")}
constexpr unsigned kThreads = 32 * WaveCnt;
constexpr unsigned kSteps = TileK / kWmmaK;
constexpr unsigned kStagger = 0;
"""]
    if r.staged:
        code.append(f"""constexpr unsigned kRowsPerGroup = kThreads / kPacks;
// Static LDS: {r.lds} bytes for {r.staged}.
__shared__ Half8 lds[BuffCnt][kPacks][Tile{dim}];

__device__ __forceinline__ unsigned lds_swizzle_row(unsigned row, unsigned pack) {{
    return row ^ ((2 * pack) % 8);
}}
""")
    code.extend([template("vectors"), template("inputs"), template("lane")])
    for f in r.fragments.values():
        code.append(f"    Half16 frag{f.side}{f.index}[{f.depth}];")
    for side, axis in zip("AB", ("row", "col")):
        if side == r.staged:
            code.extend(_staged(r, axis, dim))
        else:
            code.append(_direct(side, axis))

    prime, body = [], []
    if r.staged:
        prime.extend(["prefetch(0);", "publish(0);", "if (tiles > 1) prefetch(1);"])
    for t in range(max(r.prefetch) - 1):
        prime.extend(_load(f, str(t)) for f in r.direct if t + 1 < f.depth)
    if r.staged:
        prime.extend(["__syncthreads();", "fill_lds_fragments(0);"])
        body.extend("""const unsigned q = t / kSteps;
if (t % kSteps == 0) {
    if (q + 1 < tiles) publish(q + 1);
    fill_lds_fragments(t + 1);
} else if (t + 1 < steps) {
    __syncthreads();
    fill_lds_fragments(t + 1);
}""".splitlines())
    for f in sorted(r.direct, key=lambda f: f.depth):
        body.append(_load(f, f"t + {f.depth-1}"))
    if r.staged:
        body.append("if (t % kSteps == 0 && q + BuffCnt < tiles) prefetch(q + BuffCnt);")
    body.append("compute(t);")
    code.append("\n    // ---- Consume prefetched operands before depth-one operands -------------")
    code.append(compute("compute", [(a.index, b.index) for a, b in r.fast + r.slow],
                        lambda side, i: _fragment(r, side, i)))
    if prime:
        code.append("\n    // ---- Prologue: prime the initial live slots of each fragment ------------")
        code.append(method("void prologue(unsigned steps)", prime))
    code.append("\n    // ---- Refill the consumed slots and drain at the logical K boundary -----")
    if r.staged:
        code.append("    // All waves finish publication before consuming a new LDS panel.")
    code.append(method("void coreloop(unsigned t, unsigned steps)", body))
    code.append(entry(r.name))
    code.append("    const unsigned steps = tiles * kSteps;")
    if prime:
        code.append("    state.prologue(steps);")
    code.append("""    for (unsigned t = 0; t < steps; ++t)
        state.coreloop(t, steps);
    state.write_back(C, ldc);
}
""")
    return "\n".join(code)
