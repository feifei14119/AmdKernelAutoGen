"""Lower a frozen product into device helpers and a readable phase schedule."""

from S2_hip.reference import compute, entry, method, template


def _addresses(r, side):
    x = side.lower()
    axis, extent = ("row", "M") if side == "A" else ("col", "N")
    if side in r.pre_shuffle:
        offset = f"physical_k(t) * {extent} + (block_{axis} + row) * TileK"
    else:
        offset = f"(block_{axis} + row) * ld{x} + physical_k(t)"
    yield method(f"const _Float16* addr_global_{x}(unsigned t, unsigned row, unsigned pack) const", [
        *(["row = (row & ~15u) + ((row & 15u) >> 1) + 8 * (row & 1u);"]
          if side == "B" and r.permute_copy else []),
        f"return {side} + {offset} + pack * kPackK;",
    ])
    if side in r.rings:
        storage = "lds.inputs" if r.wide else "lds"
        for access in ("store", "load"):
            pointer = "Half8*" if access == "store" else "const Half8*"
            yield method(f"{pointer} addr_lds_{x}_{access}(unsigned t, unsigned row, unsigned pack) const", [
                f"const unsigned slot = t % kLdsSlots{side};",
                f"const unsigned panel = kBase{side} + slot * kPacks * Tile{extent};",
                f"return &{storage}[panel + pack * Tile{extent} + lds_swizzle_row(row, pack)];",
            ])


def _copies(side):
    x = side.lower()
    extent = "M" if side == "A" else "N"
    slot = f"copy{side}[t % kCopySlots{side}][i]"
    for stage, action in [
        ("prefetch", f"{slot} = load_pack16(addr_global_{x}(t, row, pack));"),
        ("publish", f"*addr_lds_{x}_store(t, row, pack) = {slot};"),
    ]:
        yield method(f"void {stage}_{x}(unsigned t)", [
            "#pragma unroll",
            f"for (unsigned i = 0; i < kCopyIters{side}; ++i) {{",
            "    const unsigned index = tid + i * kThreads;",
            "    const unsigned row = index / kPacks;",
            "    const unsigned pack = index % kPacks;",
            f"    if (row < Tile{extent}) {action}",
            "}",
        ])


def _fragment(r, side, j):
    if side in r.pools:
        pool = r.pools[side]
        return f"pool{side}[(step * {len(pool.order)} + {pool.order.index(j)}) % {pool.size}]"
    return f"frag{side}{j}[step % {r.depths[side][j]}]"


def _reads(r, side):
    x = side.lower()
    axis, extent = ("row", "M") if side == "A" else ("col", "N")
    index = "(index ^ (wave_id & 1u))" if side == r.pair_axis else "index"

    def part(pack):
        if side in r.rings:
            return f"*addr_lds_{x}_load(t, row, {pack})"
        return f"load_pack16(addr_global_{x}(t, row, {pack}))"

    lane = "lane_row16"
    if side == "B" and not r.permute_copy and r.p.get("writeback", {}).get("n_permutation"):
        lane = "((lane_row16 >> 1) + 8 * (lane_row16 & 1u))"
    yield method(f"Half16 read_k16_{x}(unsigned t, unsigned sub, unsigned index) const", [
        f"const unsigned row = wave_{axis} + {index} * kWmma{extent} + {lane};",
        "const unsigned pack = sub * kPacksPerSubK;",
        f"Half8 pair[] = {{{part('pack')},",
        f"                {part('pack + 1')}}};",
        "return __builtin_bit_cast(Half16, pair);",
    ])
    for j in range(len(r.depths[side])):
        yield method(f"void fill_{x}{j}(unsigned t, unsigned sub)", [
            "const unsigned step = t * kSteps + sub;",
            f"{_fragment(r, side, j)} = read_k16_{x}(t, sub, {j});",
        ])


def _schedule(steps, base, groups):
    for event in steps:
        tag, offset, sub = event["id"]
        op = event["op"]
        if op in ("clear", "wait_lds", "wait_vmem"):
            continue  # Zero initialization and HIP data dependencies implement these.
        tile = f"{base} + {offset}" if base and offset else base or str(offset)
        if op == "barrier":
            call = "__syncthreads()"
        elif op == "wmma":
            cells = tuple(event["acc_indices"])
            name = groups.setdefault(cells, f"compute_{len(groups)}")
            call = f"{name}(({tile}) * kSteps + {sub})"
        else:
            x = event["operand"].lower()
            if "fragment" in event:
                call = f"fill_{x}{event['fragment']}({tile}, {sub})"
            else:
                stage = {"global_load": "prefetch", "ds_write": "publish"}[op]
                call = f"{stage}_{x}({tile})"
        yield f"if ({tile} < tiles) {call};  // {tag}"


def _output_storage(r, panels):
    wb = r.p["writeback"]
    width = wb["width_B"]
    columns = width // 4
    pack = "float" if columns == 1 else f"float __attribute__((ext_vector_type({columns})))"
    inputs = f"    Half8 inputs[{' + '.join(panels)}];\n" if panels else ""
    if "layout" not in wb:
        # Frozen plans from the original single-fragment ABI replay byte for byte.
        return f"""
// ---- Shared storage: one 16x16 FP32 output scratch tile per wave ---------
using OutputPack = {pack};
static_assert(sizeof(OutputPack) == {width} && alignof(OutputPack) == {width});
constexpr unsigned kVectorC = sizeof(OutputPack) / sizeof(float);
constexpr unsigned kVectorsPerRow = kWmmaN / kVectorC;
constexpr unsigned kWaveSize = kThreads / WaveCnt;
constexpr unsigned kRounds = kWmmaM * kVectorsPerRow / kWaveSize;
static_assert(kVectorsPerRow * kVectorC == kWmmaN);
static_assert(kRounds * kWaveSize == kWmmaM * kVectorsPerRow);

union alignas(16) SharedStorage {{
{inputs}    float output[WaveCnt][kWmmaM][kWmmaN];
}};
__shared__ SharedStorage lds;
static_assert(sizeof(lds) == {r.lds}, "LDS capacity mismatch");
"""
    group = wb["fragments_per_pass"]
    layout = wb["layout"]
    pitch = wb["row_stride_B"]
    physical_col = {
        "compact": "col",
        "padded": "col",
        "xor": "col ^ ((row & 1u) * (kWmmaN / 2))",
    }[layout]
    return f"""
// ---- Shared storage: {layout} FP32 fragments in wave-private slots -------
using OutputPack = {pack};
static_assert(sizeof(OutputPack) == {width} && alignof(OutputPack) == {width});
constexpr unsigned kFragments = kRepeatM * kRepeatN;
constexpr unsigned kFragmentsPerPass = {group};
constexpr unsigned kLdsRowC = {pitch} / sizeof(float);
constexpr unsigned kVectorC = sizeof(OutputPack) / sizeof(float);
constexpr unsigned kVectorsPerRow = kWmmaN / kVectorC;
constexpr unsigned kWaveSize = kThreads / WaveCnt;
constexpr unsigned kRounds = kWmmaM * kVectorsPerRow / kWaveSize;
static_assert(kVectorsPerRow * kVectorC == kWmmaN);
static_assert(kLdsRowC >= kWmmaN && kLdsRowC % kVectorC == 0);
static_assert(kFragmentsPerPass * kWmmaM * kLdsRowC * sizeof(float) == {wb["wave_stride_B"]});
static_assert((kFragments + kFragmentsPerPass - 1) / kFragmentsPerPass == {wb["passes"]});
static_assert(kRounds * kWaveSize == kWmmaM * kVectorsPerRow);

union alignas(16) SharedStorage {{
{inputs}    float output[WaveCnt][kFragmentsPerPass][kWmmaM][kLdsRowC];
}};
__shared__ SharedStorage lds;
static_assert(sizeof(lds.output) == {wb["scratch_B"]}, "LDS output region mismatch");
static_assert(sizeof(lds) == {r.lds}, "LDS capacity mismatch");

// Both sides use this mapping. Padding columns never belong to a global store.
__device__ __forceinline__ unsigned physical_c_column(unsigned row, unsigned col) {{
    return {physical_col};
}}
"""


def render_hip(r):
    code = [f"""// FP16 RCR -> FP32, frozen product {r.p["symbol"]}
// Logical tiles select ring slots. Only global addresses use staggered K.
#define TileM {r.bm}
#define TileN {r.bn}
#define TileK {r.bk}
#define WaveM {r.wm}
#define WaveN {r.wn}
#define WaveCnt (WaveM * WaveN)
#define BuffCnt {r.p["lds_slots"]}

{template("types")}
constexpr unsigned kThreads = 32 * WaveCnt;
constexpr unsigned kSteps = TileK / kWmmaK;
constexpr unsigned kPacksPerSubK = kWmmaK / kPackK;
constexpr unsigned kStagger = {r.p["stagger"]};
constexpr unsigned kTilesPerRound = {r.batch};
"""]
    if r.lds:
        panels = []
        for side in "AB":
            if side not in r.rings:
                continue
            ring = r.rings[side]
            slots = "BuffCnt" if ring["lds"] == r.p["lds_slots"] else ring["lds"]
            base = " + ".join(panels) or "0"
            extent = "M" if side == "A" else "N"
            code.append(f"""constexpr unsigned kLdsSlots{side} = {slots};
constexpr unsigned kCopySlots{side} = {ring['copy']};
constexpr unsigned kCopyIters{side} = (Tile{extent} * kPacks + kThreads - 1) / kThreads;
constexpr unsigned kBase{side} = {base};  // Half8 units""")
            panels.append(f"kLdsSlots{side} * kPacks * Tile{extent}")
        if r.wide:
            code.append(_output_storage(r, panels))
        else:
            code.append(f"""
// Static LDS: {r.lds} bytes across the independent panel rings.
__shared__ Half8 lds[{" + ".join(panels)}];
static_assert(sizeof(lds) == {r.lds}, "LDS panel size mismatch");""")
        if panels:
            code.append(f"""
__device__ __forceinline__ unsigned lds_swizzle_row(unsigned row, unsigned pack) {{
    return row ^ ((pack * {r.factor}u) & 7u);
}}
""")
    code.append(template("vectors"))
    code.append(template("lane"))
    for side in "AB":
        if side in r.pools:
            code.append(f"    Half16 pool{side}[{r.pools[side].size}];")
        else:
            for j, depth in enumerate(r.depths[side]):
                code.append(f"    Half16 frag{side}{j}[{depth}];")
        if side in r.rings:
            code.append(f"    Half8 copy{side}[kCopySlots{side}][kCopyIters{side}];")

    for side in "AB":
        route = "global -> LDS -> WMMA" if side in r.rings else "global -> WMMA"
        code.append(f"\n    // ---- {side}: {route} --------------------------------------------")
        if side in r.pre_shuffle:
            code.append("    // Packed panels are K-major. Each row within one panel spans TileK elements.")
        if side == r.pair_axis:
            code.append("    // Odd waves exchange adjacent fragments. Write-back undoes the exchange.")
        code.extend(_addresses(r, side))
        if side in r.rings:
            code.extend(_copies(side))
        code.extend(_reads(r, side))

    groups = {}
    prime = list(_schedule(r.prime, "", groups))
    core = list(_schedule(r.core, "q", groups))
    code.append("\n    // ---- WMMA groups in frozen accumulator order ---------------------------")
    for cells, name in groups.items():
        code.append(compute(name, [divmod(cell, r.n) for cell in cells],
                            lambda side, j: _fragment(r, side, j),
                            transpose=bool(r.p.get("writeback", {}).get("n_permutation"))))
    if prime:
        code.append("\n    // ---- Prologue: fill initial slots before entering the repeated schedule --")
        code.append(method("void prologue()", prime))
    code.append("\n    // ---- Main pipeline: guard each future tile to drain without padding ----")
    if r.rings:
        code.append("    // Barriers protect LDS publication and slot reuse across waves.")
    code.append(method("void coreloop(unsigned q)", core))
    code.append(entry(r.name, m_fast=r.p["m_fast"], pair_axis=r.pair_axis,
                      replay_rows=r.replay_rows, writeback=r.p.get("writeback")))
    if prime:
        code.append("    state.prologue();")
    code.append("""    for (unsigned q = 0; q < tiles; q += kTilesPerRound)
        state.coreloop(q);
    state.write_back(C, ldc);
}
""")
    return "\n".join(code)
