"""Lower the physical K16 rings to grouped LLVM assembly.

Each macro call is a whole operation group. The optimizer may split instructions
only after the generated program is assembled, verified and flattened.
"""

from S3_asm.fragment import TEMPLATES
from S3_asm.sections import Sections, define


def assembly(r):
    lines = []
    section = Sections()
    lines.extend(
        [
            "// gfx1100 wave32 FP16 RCR, FP32 output. 2 x 2 wave grid, K32, N-fast.",
            f"// Static K16 rings {r.depths}. Step rotation {r.period}.",
            "// s3 preserves first lane's thread id. s20 is current K byte offset.",
            "// s22..37 are scalar pointer pairs for each (depth, operand).",
            "// v_tmp..v_tmp+7 overlap accumulators only before their initialization.",
            (TEMPLATES / "registers32.s.inc").read_text().split(".set SGPR_COUNT")[0],
        ]
    )
    regs = dict(
        SGPR_COUNT=48,
        VGPR_COUNT=r.vgpr,
        LDS_BYTES=r.lds,
        ARG_A=0,
        ARG_C=16,
        ARG_N=28,
        ARG_K=32,
        s_first=3,
        s_last=11,
        v_tid=0,
        v_lane_col=1,
        v_half=2,
        v_wave_row=4,
        v_wave_col=5,
        v_c_addr=6,
        v_tmp=r.vgpr - 8,
        v_acc=r.acc,
        v_copy=r.copy,
        v_read=r.cols,
        v_store=r.cols + 4,
    )
    def pointer(d, side):
        return f"s_ptr_{side.lower()}_{d}"

    for d in range(1, max(r.prefetch) + 1):
        for i, side in enumerate("AB"):
            regs[pointer(d, side)] = 22 + 4 * (d - 1) + 2 * i
    for f in r.fragments.values():
        regs[f"v_addr_{f.side}{f.index}"] = f.address
        regs[f"v_ring_{f.side}{f.index}"] = f.start
    lines.extend(f".set {key}, {value}" for key, value in regs.items())
    lines.append((TEMPLATES / "division.s.inc").read_text().split(".macro get_indices")[0])
    # Divide N by (32*n) exactly for full tiles. Shift out the power of two
    # then multiply the quotient by the odd factor's inverse modulo 2**32.
    twos = r.n & -r.n
    shift = 5 + twos.bit_length() - 1
    inv = pow(r.n // twos, -1, 1 << 32)
    define(lines, "get_indices",
        f"s_lshr_b32 s[s_cols], s[s_n], {shift}",
        f"s_mul_i32 s[s_cols], s[s_cols], 0x{inv:x}",
        "divmod_u32 s_block_row, s_block_col, s_tg, s_cols",
        f"s_mul_i32 s[s_block_row], s[s_block_row], {32*r.m}",
        f"s_mul_i32 s[s_block_col], s[s_block_col], {32*r.n}",
        "s_lshr_b32 s[s_left], s[s_k], 5",
        "s_lshl_b32 s[s_last], s[s_k], 1",
        "s_sub_u32 s[s_last], s[s_last], 32",
        "s_sub_u32 s[s_tiles], s[s_last], 32",
        "s_mov_b32 s[s_pos], 0",
        "v_readfirstlane_b32 s[s_first], v[v_tid]",
        "v_and_b32 v[v_tmp], 15, v[v_tid]",
        "v_lshrrev_b32 v[v_tmp+1], 6, v[v_tid]",
        "v_bfe_u32 v[v_tmp+2], v[v_tid], 5, 1",
        "v_lshrrev_b32 v[v_tmp+3], 2, v[v_tid]",
        "v_and_b32 v[v_tmp+4], 3, v[v_tid]",
        f"v_mul_lo_u32 v[v_tmp+1], {16*r.m}, v[v_tmp+1]",
        f"v_mul_lo_u32 v[v_tmp+2], {16*r.n}, v[v_tmp+2]",
        "v_add_nc_u32 v[v_tmp+1], v[v_tmp+1], v[v_tmp]",
        "v_add_nc_u32 v[v_tmp+2], v[v_tmp+2], v[v_tmp]",
    )

    for b, side in enumerate("AB"):
        staged = r.staged == side
        axis = "col" if b else "row"
        stride = "s_ldb" if b else "s_lda"
        ops = [f"v_add_nc_u32 v[v_tmp+5], s[s_block_{axis}], v[v_tmp+{3 if staged else 1+b}]"]
        if staged:
            ops.append("v_lshlrev_b32 v[v_tmp+6], 4, v[v_tmp+4]")
        for j in range(r.length[side]):
            a = f"v[v_addr_{side}{j}]"
            ops.extend(
                [
                    f"v_add_nc_u32 {a}, {j*(32 if staged else 16)}, v[v_tmp+5]",
                    f"v_mul_lo_u32 {a}, s[{stride}], {a}",
                    (
                        f"v_lshl_add_u32 {a}, {a}, 1, v[v_tmp+6]"
                        if staged
                        else f"v_lshlrev_b32 {a}, 1, {a}"
                    ),
                ]
            )
        define(section.address, "addr_global_" + side.lower(), *ops,
               note=f"{side} origin and LD → persistent byte offsets. Uses v_tmp+5:6.")
        if staged:
            # Four K8 planes, each holds 32*repeat XOR-swizzled rows.
            define(section.address,
                "addr_lds_store_" + side.lower(),
                "v_lshlrev_b32 v[v_tmp+5], 1, v[v_tmp+4]",
                "v_xor_b32 v[v_store], v[v_tmp+3], v[v_tmp+5]",
                f"v_mul_lo_u32 v[v_tmp+5], {512*r.panel}, v[v_tmp+4]",
                "v_lshl_add_u32 v[v_store], v[v_store], 4, v[v_tmp+5]",
            )
            ops = []
            for k in range(4):
                a = f"v[v_read+{k}]"
                ops.extend(
                    [
                        f"v_xor_b32 {a}, {2*k}, v[v_tmp+{b+1}]",
                        f"v_lshlrev_b32 {a}, 4, {a}",
                        f"v_add_nc_u32 {a}, {512*r.panel*k}, {a}",
                    ]
                )
            define(section.address, "addr_lds_load_" + side.lower(), *ops)

    define(section.address,
        "addr_global_c",
        "v_mbcnt_lo_u32_b32 v[v_tid], -1, 0",
        "v_add_nc_u32 v[v_tid], s[s_first], v[v_tid]",
        "v_and_b32 v[v_lane_col], 15, v[v_tid]",
        "v_bfe_u32 v[v_half], v[v_tid], 4, 1",
        "v_lshrrev_b32 v[v_wave_row], 6, v[v_tid]",
        "v_bfe_u32 v[v_wave_col], v[v_tid], 5, 1",
        f"v_mul_lo_u32 v[v_wave_row], {16*r.m}, v[v_wave_row]",
        f"v_mul_lo_u32 v[v_wave_col], {16*r.n}, v[v_wave_col]",
        "v_add_nc_u32 v[v_wave_row], s[s_block_row], v[v_wave_row]",
        "v_add_nc_u32 v[v_wave_row], v[v_wave_row], v[v_half]",
        "v_mul_lo_u32 v[v_wave_row], s[s_ldc], v[v_wave_row]",
        "v_add_nc_u32 v[v_wave_col], s[s_block_col], v[v_wave_col]",
        "v_add_nc_u32 v[v_wave_col], v[v_wave_col], v[v_lane_col]",
        "v_add_nc_u32 v[v_c_addr], v[v_wave_row], v[v_wave_col]",
        "v_lshlrev_b32 v[v_c_addr], 2, v[v_c_addr]",
        "s_lshl_b32 s[s_c_step], s[s_ldc], 3",
    )

    def addr(name, d, delta, sides, whole=False):
        # Clamp only the unused lookahead. A whole K32 needs both half-tiles.
        limit = "s_tiles" if whole else "s_last"
        ops = [
            f"s_add_u32 s[s_byte_k], s[s_pos], {delta}",
            f"s_cmp_gt_u32 s[s_byte_k], s[{limit}]",
            f"s_cselect_b32 s[s_byte_k], s[{limit}], s[s_byte_k]",
        ]
        for side in sides:
            dst = pointer(d, side)
            base = side.lower()
            ops.extend(
                [
                    f"s_add_u32 s[{dst}], s[s_{base}], s[s_byte_k]",
                    f"s_addc_u32 s[{dst}+1], s[s_{base}+1], 0",
                ]
            )
        return define(section.address, name, *ops)

    for t in range(max(r.prefetch)):
        addr(
            f"addr_lookahead_{t}",
            t + 1,
            t * 32,
            sorted({f.side for f in r.direct if f.depth >= t + 1}),
        )
    if r.staged:
        for i in range(3):
            addr(f"addr_copy_{i}", 1, 64 * i, r.staged, True)


    def ring(f, t):
        return f"v_ring_{f.side}{f.index}+{8*(t%f.depth)}"

    def direct(name, fs, t, ptr):
        calls = []
        for side in "AB":
            ops = []
            dst = pointer(ptr, side)
            for f in fs:
                if f.side != side:
                    continue
                for h in range(2):
                    a = ring(f, t) + f"+{4*h}"
                    ops.append(
                        f"global_load_b128 v[{a}:{a}+3], v[v_addr_{side}{f.index}], s[{dst}:{dst}+1] offset:{16*h}"
                    )
            if ops:
                calls.append(define(section.data, f"load_direct_{side.lower()}_{name}", *ops))
        return calls

    if r.staged:
        lower = r.staged.lower()
        dst = pointer(1, r.staged)
        for slot in range(2):
            gl, wr = [], []
            for i in range(r.panel):
                a = f"v_copy+{4*(r.panel*slot+i)}"
                gl.append(
                    f"global_load_b128 v[{a}:{a}+3], v[v_addr_{r.staged}{i}], s[{dst}:{dst}+1]"
                )
                wr.append(f"ds_store_b128 v[v_store], v[{a}:{a}+3] offset:{slot*r.lds//2+512*i}")
            define(section.data, f"load_global_{lower}_{slot}", *gl)
            define(section.data, f"store_lds_{lower}_{slot}", *wr)
            for h in range(2):
                rd = []
                for i in range(r.panel):
                    f = r.fragments[r.staged, i]
                    for k in range(2):
                        a = ring(f, h) + f"+{4*k}"
                        rd.append(
                            f"ds_load_b128 v[{a}:{a}+3], v[v_read+{2*h+k}] offset:{slot*r.lds//2+256*i}"
                        )
                define(section.data, f"load_lds_{lower}_{slot}_{h}", *rd)

    define(section.address, "advance_addr_global_c", "v_add_nc_u32 v[v_c_addr], s[s_c_step], v[v_c_addr]")
    stores = []
    for i in range(r.m):
        for e in range(8):
            stores.append("s_waitcnt_depctr depctr_va_vdst(0)")
            for j in range(r.n):
                stores.append(
                    f"global_store_b32 v[v_c_addr], v[v_acc+{8*(i*r.n+j)+e}], s[s_c:s_c+1] offset:{64*j}"
                )
            if i * 8 + e + 1 < r.m * 8:
                stores.extend(["s_waitcnt_vscnt null, 0", "advance_addr_global_c"])
    define(section.data, "store_global_c", *stores)

    def compute(name, t, cells):
        ops = []
        for a, b in cells:
            acc = f"v_acc+{8*(a.index*r.n+b.index)}"
            x, y = ring(a, t), ring(b, t)
            ops.append(
                f"v_wmma_f32_16x16x16_f16 v[{acc}:{acc}+7], v[{x}:{x}+7], v[{y}:{y}+7], v[{acc}:{acc}+7]"
            )
        return [define(section.compute, f"compute_k16_{name}", *ops)] if ops else []

    pro = ["addr_global_a", "addr_global_b"]
    if r.staged:
        pro.extend([f"addr_lds_store_{lower}", f"addr_lds_load_{lower}"])
    pro.extend(f"v_mov_b32 v[v_acc+{i}], 0" for i in range(r.vgpr - r.acc))
    pro.append("s_waitcnt_depctr depctr_va_vdst(0)")
    if r.staged:
        pro.extend(
            [
                "addr_copy_0",
                f"load_global_{lower}_0",
                "s_waitcnt vmcnt(0)",
                f"store_lds_{lower}_0",
                "addr_copy_1",
                f"load_global_{lower}_1",
            ]
        )
    for t in range(max(r.prefetch) - 1):
        pro.append(f"addr_lookahead_{t}")
        pro += direct(f"prime_{t}", [f for f in r.direct if f.depth > t + 1], t, t + 1)
    if r.staged:
        pro.extend(["s_waitcnt lgkmcnt(0)", "s_barrier", f"load_lds_{lower}_0_0"])
    pro.append("s_waitcnt vmcnt(0)")
    # One step per K32, one loop decision. Ring phase is encoded by the call.
    steps = []
    tails = []
    for q in range(r.period):
        op = []
        tail = [f".Ltail{q}:"]
        for h in range(2):
            t = q * 2 + h
            if r.staged:
                op.extend([f"s_waitcnt vmcnt({r.panel if h else 0}) lgkmcnt(0)"])
                if not h:
                    op.extend(
                        [f"store_lds_{lower}_{1-q}", f"load_lds_{lower}_{q}_1", "addr_copy_2"]
                    )
                else:
                    op.extend(["s_barrier", f"load_lds_{lower}_{1-q}_0"])
            elif r.early:
                op.append(f"s_waitcnt vmcnt({r.wait()})")
            op.extend(f"addr_lookahead_{d-1}" for d in r.prefetch)
            for d in r.prefetch:
                op += direct(f"step_{t}_d{d}", [f for f in r.direct if f.depth == d], t + d - 1, d)
            if r.staged and not h:
                op.append(f"load_global_{lower}_{q}")
            op += compute(f"{t}_prefix", t, r.fast)
            if r.late:
                op.append(f"s_waitcnt vmcnt({2*len(r.early)})")
                op += compute(f"{t}_deferred", t, r.slow)
            op.append("s_add_u32 s[s_pos], s[s_pos], 32")

            # Only the last logical tile is special. No speculative access in the tail.
            tail.append("s_waitcnt vmcnt(0) lgkmcnt(0)")
            if r.staged and not h:
                tail.append(f"load_lds_{lower}_{q}_1")
            if r.late:
                tail.append("addr_lookahead_0")
                tail += direct(f"end_{t}", r.late, t, 1)
            if not h and 2 in r.prefetch:
                tail.append("addr_lookahead_1")
                tail += direct(f"end_{t}_hi", [f for f in r.direct if f.depth == 2], t + 1, 2)
            tail.append("s_waitcnt vmcnt(0) lgkmcnt(0)")
            tail += compute(f"end_{t}", t, r.cells)
            if not h:
                tail.append("s_add_u32 s[s_pos], s[s_pos], 32")
        op.append("s_sub_u32 s[s_left], s[s_left], 1")
        steps.append(op)
        tails.append(tail + ["s_branch .Lconsume"])
    define(section.control, "prologue", *pro, note="Fill the lookahead rings before consuming K16 #0.")
    core = ["s_cmp_eq_u32 s[s_left], 1", "s_cbranch_scc1 .Ltail0", ".Lperiod:"]
    for q, ops in enumerate(steps):
        core.append(define(section.control, f"step_{q}", *ops))
        if q + 1 < r.period:
            core.extend(["s_cmp_eq_u32 s[s_left], 1", f"s_cbranch_scc1 .Ltail{q+1}"])
        else:
            core.extend(["s_cmp_gt_u32 s[s_left], 1", "s_cbranch_scc1 .Lperiod"])
    define(section.control, "coreloop", *core, note="Each exit selects the matching fragment and LDS slots.")
    define(section.control,
        "epilogue",
        *(x for part in tails for x in part),
        ".Lconsume:",
        "addr_global_c",
        "store_global_c",
        "s_waitcnt_vscnt null, 0",
    )
    lines.extend(section.render())
    name = r.name
    lines.append(f"""
.text
.globl {name}
.type {name},@function
.p2align 8
{name}:
    s_setreg_imm32_b32 hwreg(26, 0, 2), 2
    load_kernargs
    s_waitcnt lgkmcnt(0)
    get_indices
    prologue
    coreloop
    epilogue
    s_endpgm
.Lend:
.size {name}, .Lend-{name}

.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel {name}
{(TEMPLATES/"descriptor.s.inc").read_text().rstrip()}
    .name: {name}
    .symbol: {name}.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 48
    .group_segment_fixed_size: {r.lds}
    .private_segment_fixed_size: 0
    .sgpr_count: 48
    .vgpr_count: {r.vgpr}
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [128, 1, 1]
    .max_flat_workgroup_size: 128
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata""")
    return "\n".join(lines) + "\n"
