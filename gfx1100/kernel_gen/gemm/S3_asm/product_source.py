"""Readable assembly surface for the frozen Product allocation."""

from S3_asm.fragment import TEMPLATES


def fragment_name(side, index):
    return f"v_frag_{side.lower()}_{'pool' if index is None else index}"


def operand(r, side, index, tile, sub):
    key = side, None if side in r.pools else index
    offset = r.slot(side, index, tile, sub) - r.frag[key]
    return f"{fragment_name(*key)}+{offset}"


def address_name(kind, side, index):
    return f"v_{kind}_{side.lower()}_{index}"


def header(r, addr, acc, vgpr):
    lines = [
        f"// Frozen Design {r.p['symbol']} · FP16 A[M,K] × B[N,K] → FP32 C[M,N]",
        f"// {r.wm} × {r.wn} waves per TG, {r.m} × {r.n} output fragments per wave.",
        f"// Physical rotation: {r.period} TileK. Packed sides: {r.pre_shuffle or 'none'}.",
        (TEMPLATES / "registers32.s.inc").read_text().split(".set s_tile_a")[0],
        """.set s_first,     3    // First workitem of this wave; retained through writeback.
.set s_m,        11    // M,N become panel byte strides after indexing if packed.
.set s_panel,    22    // s22:23 shared by successive A and B global reads.
.set s_cols,     26    // Fast-axis tile count.
.set s_divisor,  27    // s27:29 division scratch, dead after indexing.
.set s_bit,      28
.set s_half,     29
.set s_unused_q, 30
.set s_c_step,   31    // C row pair stride in bytes.
.set s_tmp,      32    // Stagger, then TileK wrap.
.set s_stride_a, 33    // Optional panel row translations in bytes.
.set s_stride_b, 34
.set s_pair0,    32    // Epilogue aliases of s32:34.
.set s_pair1,    33
.set s_c_skip,   34
.set SGPR_COUNT, 48
.set ARG_A, 0
.set ARG_C, 16
.set ARG_M, 24
.set ARG_N, 28
.set ARG_K, 32

// v0:7 are scratch before operand fill and after the final consume.
.set v_tid,       0
.set v_wave,      1
.set v_wave_row,  2
.set v_wave_col,  3
.set v_lane_col,  4
.set v_pack_id,   4
.set v_pack_row,  5
.set v_pack_k,    6
.set v_tmp,       7
.set v_half,      5
.set v_c_addr,    6
.set v_c_other,   7

// Each live K16 operand occupies eight VGPRs. Copy packs occupy four.""",
    ]
    if r.wide:
        aliases = """// Vector writeback aliases, live only after final operand consumption.
.set s_c_band,    31    // Byte stride between consecutive vector store bands.
.set s_c_row,     32    // Logical row fragment, then byte displacement.
.set s_c_col,     33    // Logical column fragment.
.set s_c_flip,    34    // Wave parity when fragment exchange is enabled.
.set v_c_slice,    1    // Wave LDS byte base, replaces wave ID.
.set v_c_origin,   2    // Lane vector offset in the first logical fragment.
.set v_c_lane,     4
.set v_c_publish,  5    // LDS write byte offset.
.set v_c_reload,   6    // LDS read byte offset.
.set v_c_vector,   7    // Current global store byte offset."""
        lines[-1] = lines[-1].replace("// Each live K16", aliases + "\n\n// Each live K16")
    for (side, index), start in r.frag.items():
        count = r.pools[side].size if index is None else r.depths[side][index]
        lines.append(f".set {fragment_name(side, index)}, {start}  // v{start}:{start + 8*count - 1}")
    for side, start in r.copy.items():
        count = r.rings[side]["copy"] * r.packs[side]
        lines.append(f".set v_copy_{side.lower()}, {start}  // v{start}:{start + 4*count - 1}")
    lines.append("// Persistent byte offsets, one per physical address owner.")
    lines.extend(f".set {address_name(*key)}, {reg}" for key, reg in addr.items())
    lines.extend([
        f".set v_acc, {acc}  // v{acc}:{acc+r.acc_count-1}, [M repeat][N repeat][8 FP32]",
        f".set VGPR_COUNT, {vgpr}",
        f".set TILE_M, {r.bm}",
        f".set TILE_N, {r.bn}",
        f".set TILE_K, {r.bk}",
        f".set LDS_BYTES, {r.lds}",
        "",
        (TEMPLATES / "division.s.inc").read_text().split(".macro get_indices")[0].replace(
            ".macro load_kernargs\n",
            ".macro load_kernargs\n    s_load_b32 s[s_m], s[s_karg:s_karg+1], ARG_M\n",
        ),
    ])
    return lines
