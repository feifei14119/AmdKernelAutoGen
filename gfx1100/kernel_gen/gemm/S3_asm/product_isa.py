"""Static slot rotation of Design products. No instruction-level scheduling."""

from S3_asm.fragment import TEMPLATES
from S3_asm.inst_prefetch import apply as apply_prefetch
from S3_asm.product_queue import MAX_WAIT, inherited_suffixes
from S3_asm.generate import Unsupported
from asm_opt.core import require
from asm_opt.depctr import MODE2
from S3_asm.product_source import address_name, header, operand
from S3_asm.sections import Sections, define
from S3_asm.writeback import emit as emit_writeback


def exact(dst, src, d):
    shift = (d & -d).bit_length() - 1
    return [
        f"s_lshr_b32 s[{dst}], s[{src}], {shift}",
        f"s_mul_i32 s[{dst}], s[{dst}], {pow(d >> shift, -1, 1 << 32):#x}",
    ]


def quotient(dst, src, d, maximum):
    # Bound the rounded reciprocal error for every active lane.
    shift = (maximum * d).bit_length()
    magic = ((1 << shift) + d - 1) // d
    require(
        maximum * magic < 2**32 and maximum * (magic * d - (1 << shift)) < 1 << shift,
        "pack division range",
    )
    return [
        f"v_mul_lo_u32 v[{dst}], {magic}, v[{src}]",
        f"v_lshrrev_b32 v[{dst}], {shift}, v[{dst}]",
    ]


def wave(r):
    return [
        "v_lshrrev_b32 v[v_wave], 5, v[v_tid]",
        *quotient("v_wave_row", "v_wave", r.wn, r.threads // 32),
        f"v_mul_lo_u32 v[v_wave_col], {r.wn}, v[v_wave_row]",
        "v_sub_nc_u32 v[v_wave_col], v[v_wave], v[v_wave_col]",
        f"v_mul_lo_u32 v[v_wave_row], {16*r.m}, v[v_wave_row]",
        f"v_mul_lo_u32 v[v_wave_col], {16*r.n}, v[v_wave_col]",
        "v_and_b32 v[v_lane_col], 15, v[v_tid]",
    ]


def addresses(r):
    """Preserve allocation and issue order, including interleaved pack owners."""
    groups, addr = {}, {}

    def alloc(kind, side, index):
        key = kind, side, index
        i = len(addr)
        if r.layout:
            addr[key] = (r.gaps[i] if i < len(r.gaps)
                         else r.data + r.acc_count + i - len(r.gaps))
        else:
            addr[key] = r.data + i
        return f"v[{address_name(*key)}]"

    for x, axis in (("A", "s_block_row"), ("B", "s_block_col")):
        side = x.lower()
        origin = "v_wave_row" if x == "A" else "v_wave_col"
        ld = f"s[s_ld{side}]"
        if x not in r.rings:
            ops = groups[f"addr_global_{side}_offsets"] = []
            for i in range(len(r.depths[x])):
                a = alloc("global", x, i)
                ops.extend([
                    f"v_add_nc_u32 {a}, s[{axis}], v[{origin}]",
                    f"v_add_nc_u32 {a}, {16*i}, {a}",
                    f"v_mul_lo_u32 {a}, {ld}, {a}",
                    f"v_lshlrev_b32 {a}, 1, {a}",
                ])
            continue
        reads = groups[f"addr_lds_load_{side}"] = []
        if x == r.pair_axis:
            reads.extend([
                "v_and_b32 v[v_pack_id], 1, v[v_wave]",
                "v_lshlrev_b32 v[v_pack_id], 4, v[v_pack_id]",
                f"v_xor_b32 v[{origin}], v[v_pack_id], v[{origin}]",
            ])
        for k in range(r.chunks):
            a = alloc("read", x, k)
            reads.extend([
                f"v_xor_b32 {a}, {k*r.factor % 8}, v[{origin}]",
                f"v_lshlrev_b32 {a}, 4, {a}",
            ])
            if x == r.pair_axis:
                other = alloc("read_odd", x, k)
                reads.append(f"v_xor_b32 {other}, 256, {a}")
        if x in (r.layout or {}).get("global_periods", {}):
            _, step = r.global_address(x, r.layout["global_periods"][x])
            groups[f"addr_global_{side}_stride"] = [
                f"s_mul_i32 s[s_stride_{side}], {ld}, {2*step}"
            ]
        for i in range(r.packs[x]):
            g, _ = r.global_address(x, i)
            owner, _ = r.store_address(x, i)
            if i not in (g, owner):
                continue
            groups[f"addr_pack_{side}_{i}"] = [
                f"v_add_nc_u32 v[v_pack_id], {i*r.threads}, v[v_tid]",
                *quotient("v_pack_row", "v_pack_id", r.chunks, r.packs[x]*r.threads-1),
                f"v_mul_lo_u32 v[v_pack_k], {r.chunks}, v[v_pack_row]",
                "v_sub_nc_u32 v[v_pack_k], v[v_pack_id], v[v_pack_k]",
            ]
            if g == i:
                a = alloc("global", x, i)
                # pack_id is dead after quotient/remainder. Keep pack_row for
                # the original LDS swizzle and change only the global source.
                permute = x == "B" and r.permute_copy
                row = "v_pack_id" if permute else "v_pack_row"
                groups[f"addr_global_{side}_offset_{i}"] = [
                    *(["v_and_b32 v[v_tmp], 1, v[v_pack_row]",
                       "v_and_b32 v[v_pack_id], 15, v[v_pack_row]",
                       "v_lshrrev_b32 v[v_pack_id], 1, v[v_pack_id]",
                       "v_lshl_add_u32 v[v_pack_id], v[v_tmp], 3, v[v_pack_id]",
                       "v_and_b32 v[v_tmp], -16, v[v_pack_row]",
                       "v_add_nc_u32 v[v_pack_id], v[v_pack_id], v[v_tmp]"] if permute else []),
                    f"v_add_nc_u32 {a}, s[{axis}], v[{row}]",
                    f"v_mul_lo_u32 {a}, {ld}, {a}",
                    "v_lshlrev_b32 v[v_tmp], 4, v[v_pack_k]",
                    f"v_lshl_add_u32 {a}, {a}, 1, v[v_tmp]",
                ]
            if owner == i:
                w = alloc("store", x, i)
                groups[f"addr_lds_store_{side}_{i}"] = [
                    f"v_mul_lo_u32 v[v_tmp], {r.factor}, v[v_pack_k]",
                    "v_and_b32 v[v_tmp], 7, v[v_tmp]",
                    "v_xor_b32 v[v_pack_row], v[v_pack_row], v[v_tmp]",
                    f"v_mul_lo_u32 v[v_pack_k], {r.rows[x]}, v[v_pack_k]",
                    f"v_add_nc_u32 {w}, v[v_pack_row], v[v_pack_k]",
                    f"v_lshlrev_b32 {w}, 4, {w}",
                ]
    return groups, addr


def indices(r):
    fast = r.p["m_fast"]
    row, col = ("s_block_col", "s_block_row") if fast else ("s_block_row", "s_block_col")
    ops = [
        f"// Linear TG is {'M' if fast else 'N'}-fast. Wave columns vary fastest.",
        *exact("s_cols", "s_m" if fast else "s_n", r.bm if fast else r.bn),
        f"divmod_u32 {row}, {col}, s_tg, s_cols",
        "s_mul_i32 s[s_block_row], s[s_block_row], TILE_M",
        "s_mul_i32 s[s_block_col], s[s_block_col], TILE_N",
        *exact("s_tiles", "s_k", r.bk),
        "s_mov_b32 s[s_left], s[s_tiles]",
        "s_mov_b32 s[s_pos], 0",
    ]
    if r.p["stagger"]:
        ops.extend([f"s_mul_i32 s[s_tmp], s[s_tg], {r.p['stagger']}",
                    "divmod_u32 s_unused_q, s_pos, s_tmp, s_tiles"])
    for x in r.pre_shuffle:
        extent, ld = ("s_m", "s_lda") if x == "A" else ("s_n", "s_ldb")
        ops.extend([f"s_mul_i32 s[{extent}], s[{extent}], {2*r.bk}",
                    f"s_mov_b32 s[{ld}], TILE_K"])
    return ops + [
        "v_readfirstlane_b32 s[s_first], v[v_tid]",
        "wave_indices",
        "v_add_nc_u32 v[v_wave_row], v[v_wave_row], v[v_lane_col]",
        *(["// B consumer maps n to (n >> 1) + 8*(n & 1) inside each N16.",
           "v_and_b32 v[v_half], 1, v[v_lane_col]",
           "v_lshrrev_b32 v[v_lane_col], 1, v[v_lane_col]",
           "v_lshl_add_u32 v[v_lane_col], v[v_half], 3, v[v_lane_col]"] if r.n16 and not r.permute_copy else []),
        "v_add_nc_u32 v[v_wave_col], v[v_wave_col], v[v_lane_col]",
    ]


def pointer(r, x):
    base = f"s_{x.lower()}"
    stride = ("s[s_m]" if x == "A" else "s[s_n]") if x in r.pre_shuffle else 2*r.bk
    return [
        "// Clamp unused lookahead at the last logical tile, then wrap physical K.",
        r"s_cmp_gt_u32 s[s_left], \delta",
        r"s_cselect_b32 s[s_byte_k], \delta, 0",
        "s_add_u32 s[s_byte_k], s[s_byte_k], s[s_pos]",
        "s_cmp_ge_u32 s[s_byte_k], s[s_tiles]",
        "s_cselect_b32 s[s_tmp], s[s_tiles], 0",
        "s_sub_u32 s[s_byte_k], s[s_byte_k], s[s_tmp]",
        f"s_mul_i32 s[s_byte_k], s[s_byte_k], {stride}",
        f"s_add_u32 s[s_panel], s[{base}], s[s_byte_k]",
        f"s_addc_u32 s[s_panel+1], s[{base}+1], 0",
    ]


class Requests:
    """Translate IR dependencies to waitcnt. Each block knows a guaranteed
    suffix younger than all dependencies inherited from previous steps.
    A completed prefix remains complete after younger requests are issued.
    """

    def __init__(self, inherited=0):
        self.inherited = inherited
        self.issued = 0
        self.complete = -1
        self.ends = {}

    def add(self, event, count):
        self.issued += count
        self.ends[tuple(event)] = self.issued

    def wait(self, step):
        required = max(
            (self.ends.get(tuple(ref), 0) for ref in step["after"]), default=0
        )
        if step.get("max_outstanding") == 0:
            required = self.issued
        if required <= self.complete and not (
            step.get("max_outstanding") == 0 and self.inherited
        ):
            return []
        # Only homogeneous global reads can leave a counted younger suffix.
        # DS writes and reads share LGKM: keep a conservative drain.
        vm = step["op"] == "wait_vmem"
        extra = (
            self.inherited if required == 0 and step.get("max_outstanding") != 0 else 0
        )
        leave = min(MAX_WAIT, self.issued - required + extra) if vm else 0
        # Logical position zero means all referenced inherited producers,
        # not an empty physical queue. Current-step completions are exact.
        self.complete = max(0, self.issued - leave)
        if leave <= self.issued:
            self.inherited = 0
        counter = "vmcnt" if vm else "lgkmcnt"
        return [f"s_waitcnt {counter}({leave})"]


def accumulator_base(r, addr):
    acc = r.data if r.layout else r.data + len(addr)
    return acc + acc % 2


def assembly(r, events=None):
    init, addr = addresses(r)
    acc = accumulator_base(r, addr)
    vgpr = acc + r.acc_count
    if r.layout:
        vgpr = max(vgpr, max(addr.values()) + 1)
        require(
            acc == r.data
            and len(addr) == r.layout["addresses"]
            and vgpr == r.p["resources"]["vgpr_est"],
            "physical operand allocation drift",
        )
    if vgpr > 256:
        raise Unsupported(f"product requires {vgpr} VGPRs")
    lines = header(r, addr, acc, vgpr)
    define(lines, "wave_indices", *wave(r), note="v_tid → wave ID, row/column origins and lane modulo 16.")
    define(lines, "get_indices", *indices(r), note="TG and thread ID → block origins, K rotation and fragment rows.")
    section = Sections()
    for name, ops in init.items():
        define(section.address, name, *ops)
    for x in "AB":
        side = x.lower()
        define(section.address, f"addr_global_{side} delta", *pointer(r, x),
               note=f"{x} base + physical TileK displacement → s_panel. Reuses s_byte_k and s_tmp.")
        if x in (r.layout or {}).get("global_periods", {}):
            define(section.address, f"advance_addr_global_{side}",
                   f"s_add_u32 s[s_panel], s[s_panel], s[s_stride_{side}]",
                   "s_addc_u32 s[s_panel+1], s[s_panel+1], 0")
        load = r"global_load_b128 v[\dst:\dst+3], v[\addr], s[s_panel:s_panel+1]"
        if x not in r.rings:
            define(section.data, f"load_global_{side} dst, addr, disp", load + r" offset:\disp",
                   note=f"Direct {x}: read a K8 half of a live operand from the current panel.")
        else:
            define(section.data, f"load_global_{side} dst, addr", load,
                   note=f"Staged {x}: global panel → copy VGPRs → LDS → K16 fragment halves.")
            define(section.data, f"store_lds_{side} src, addr, disp",
                   r"ds_store_b128 v[\addr], v[\src:\src+3] offset:\disp")
            define(section.data, f"load_lds_{side} dst, addr, disp",
                   r"ds_load_b128 v[\dst:\dst+3], v[\addr] offset:\disp")
    if r.n16:
        define(section.compute, "compute_k16 dst, a, b",
               r"v_wmma_f32_16x16x16_f16 v[\dst:\dst+7], v[\b:\b+7], v[\a:\a+7], v[\dst:\dst+7]",
               note="Compute C^T = B^T A^T. Each lane owns eight consecutive FP32 columns.")
    else:
        define(section.compute, "compute_k16 dst, a, b",
               r"v_wmma_f32_16x16x16_f16 v[\dst:\dst+7], v[\a:\a+7], v[\b:\b+7], v[\dst:\dst+7]")

    # Keep both loads under one pure memory macro. Mode 2 inserts any
    # required dependency-counter drain before the whole fragment.
    for x in "AB":
        side = x.lower()
        if x in r.rings:
            define(section.data, f"read_k16_{side} dst, lo, hi, off_lo, off_hi",
                   rf"load_lds_{side} \dst, \lo, \off_lo",
                   rf"load_lds_{side} \dst+4, \hi, \off_hi",
                   note="Two XOR-packed LDS planes → consecutive halves of dst.")
        else:
            define(section.data, f"read_k16_{side} dst, addr, off_lo, off_hi",
                   rf"load_global_{side} \dst, \addr, \off_lo",
                   rf"load_global_{side} \dst+4, \addr, \off_hi",
                   note="Two adjacent K8 global packs → consecutive halves of dst.")
    define(section.compute, "clear_accumulators",
           ".irp i," + ",".join(map(str, range(r.acc_count))),
           r"    v_mov_b32 v[v_acc+\i], 0", ".endr")

    def group(step, q):
        sub = step["id"][2]
        op = step["op"]
        if op == "clear":
            return ["clear_accumulators"]
        if op == "barrier":
            return ["s_barrier"]
        if op == "wmma":
            out = []
            for cell in step["acc_indices"]:
                i, j = divmod(cell, r.n)
                a, b = operand(r, "A", i, q, sub), operand(r, "B", j, q, sub)
                out.append(f"compute_k16 v_acc+{8*cell}, {a}, {b}")
            return out
        ops = []
        x = step["operand"]
        side = x.lower()
        if "fragment" in step:
            j = step["fragment"]
            dst = operand(r, x, j, q, sub)
            if op == "ds_read":
                index = j & ~1 if x == r.pair_axis else j
                name = "read_odd" if j != index else "read"
                lo, hi = [address_name(name, x, 2*sub+h) for h in range(2)]
                off = 16 * (r.lds_slot(x, q) + 2*sub*r.rows[x] + 16*index)
                return [f"read_k16_{side} {dst}, {lo}, {hi}, {off}, {off+16*r.rows[x]}"]
            return [f"read_k16_{side} {dst}, v_global_{side}_{j}, {32*sub}, {32*sub+16}"]
        else:
            for i in range(r.packs[x]):
                rem = r.rows[x] * r.chunks - i * r.threads
                if rem < r.threads:
                    require(rem % 32 == 0, "partial wave copy")
                    ops.extend([f"s_cmp_lt_u32 s[s_first], {rem}", "s_cselect_b32 exec_lo, -1, 0"])
                dst = f"v_copy_{side}+{r.copy_slot(x, q)-r.copy[x]+4*i}"
                if op == "global_load":
                    owner, _ = r.global_address(x, i)
                    if i and not owner:
                        ops.append(f"advance_addr_global_{side}")
                    ops.append(f"load_global_{side} {dst}, v_global_{side}_{owner}")
                else:
                    owner, delta = r.store_address(x, i)
                    offset = 16 * (r.lds_slot(x, q) + delta)
                    require(0 <= offset < 65536, "LDS store immediate range")
                    ops.append(f"store_lds_{side} {dst}, v_store_{side}_{owner}, {offset}")
                if rem < r.threads:
                    ops.append("s_mov_b32 exec_lo, -1")
        return ops

    suffixes = inherited_suffixes(r)

    def calls(label, steps, base, tail=False, inherited=0):
        result = []
        vm, ds = Requests(inherited), Requests()
        current_pointer = None
        for step in steps:
            tag, offset, sub = step["id"]
            delta = offset - base % r.batch
            if tail and delta:
                continue
            op = step["op"]
            if op in ("wait_vmem", "wait_lds"):
                result.extend((vm if op == "wait_vmem" else ds).wait(step))
                continue
            key = f"{label}_{tag}_{offset}_{sub}"
            x = step.get("operand")
            if op == "global_load" and current_pointer != (x, delta):
                result.append(f"addr_global_{x.lower()} {delta}")
                current_pointer = x, delta
            ops = group(step, base + delta)
            # Retain one group for a masked or multi-pack transfer. Per-call
            # event identities stay at the call site, including shared macros.
            if len(ops) > 1 and op != "wmma":
                ops = [define(section.data, key, *ops,
                              note=f"{op} · TileK {base+delta}, sub-K {sub}")]
            result.extend(f"{call}  // @event {key}" for call in ops)
            if op == "global_load" and x in (r.layout or {}).get("global_periods", {}):
                current_pointer = None
            if events is not None:
                events[key] = dict(
                    event=list(step["id"]),
                    tile=base + delta,
                    purpose=op,
                    operand=x,
                    fragment=step.get("fragment"),
                    cells=step.get("acc_indices", []),
                )
            if op in ("global_load", "ds_read", "ds_write"):
                # Inactive waves in a partial final pack must never count
                # the masked operation towards an outstanding suffix.
                count = 2 if "fragment" in step else r.rows[x] * r.chunks // r.threads
                if (
                    op == "global_load"
                    and "fragment" not in step
                    and r.rows[x] * r.chunks % r.threads
                ):
                    # Keep the full group as a producer but only guaranteed
                    # younger transactions for later partial waits.
                    vm.add(step["id"], count + 1)
                    result += vm.wait({"op": "wait_vmem", "after": [step["id"]]})
                    continue
                (vm if op == "global_load" else ds).add(step["id"], max(1, count))
        return result

    prime = r.prime
    if r.n16:
        # Independent C initialization can cover the initial VMEM latency.
        # Keep whole load groups (including EXEC restoration) before the clear.
        clear, = (step for step in prime if step["op"] == "clear")
        prime = [step for step in prime if step is not clear]
        boundary = next((i for i, step in enumerate(prime)
                         if step["op"] != "global_load"), len(prime))
        prime.insert(boundary, clear)
    define(section.control, "prologue", "// Fill address owners before issuing the first loads.",
           *init, *calls("fill", prime, 0),
           *(["// Retire accumulator clears once before the loop back edge.",
              "s_waitcnt_depctr depctr_va_vdst(0)"]
             if r.p.get("writeback", {}).get("core_entry_vdst") == 0 else []))
    core = ["s_cmp_eq_u32 s[s_left], 1", "s_cbranch_scc1 .Ltail0", ".Lperiod:"]
    tail = []
    for q in range(r.period):
        steps = r.steps[q % r.batch]
        advance = [
            "s_add_u32 s[s_pos], s[s_pos], 1",
            "s_cmp_eq_u32 s[s_pos], s[s_tiles]",
            "s_cselect_b32 s[s_pos], 0, s[s_pos]",
            "s_sub_u32 s[s_left], s[s_left], 1",
        ]
        core.append(
            define(section.control, f"step_{q}",
                   f"// Rotate TileK {q}. VMcnt may retain {suffixes[q]} younger reads at entry.",
                   *calls(f"tile{q}", steps, q, inherited=suffixes[q]), *advance,
            )
        )
        if q + 1 < r.period:
            core.extend(["s_cmp_eq_u32 s[s_left], 1", f"s_cbranch_scc1 .Ltail{q + 1}"])
        else:
            core.extend(["s_cmp_gt_u32 s[s_left], 1", "s_cbranch_scc1 .Lperiod"])
        tail.extend(
            [f".Ltail{q}:", *calls(f"end{q}", steps, q, True), "s_branch .Lconsume"]
        )
    define(section.control, "coreloop", *core,
           note="Advance while s_left > 1. Each exit selects the matching physical final slot.")
    if r.wide:
        from S3_asm import wide_writeback
        wide_writeback.emit(section, r)
        stores = ["// All waves must release the input rings before C reuses LDS.",
                  "s_barrier", "addr_global_c", "store_c_tile"]
    else:
        emit_direct(section, r, acc)
        stores = ["addr_global_c", "store_c_tile", "s_waitcnt_vscnt null, 0"]
    define(section.control, "epilogue", *tail, ".Lconsume:",
           "// Release all fragment registers before reusing v0:7 as C addresses.",
           "s_waitcnt vmcnt(0) lgkmcnt(0)", "s_waitcnt_depctr depctr_va_vdst(0)",
           *stores)
    lines.extend(section.render())
    name = r.name
    lines.append(f"""
.text
.globl {name}
.type {name},@function
.p2align 8
{name}:
    {MODE2}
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
{(TEMPLATES / "descriptor.s.inc").read_text().rstrip()}
    .name: {name}
    .symbol: {name}.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 48
    .group_segment_fixed_size: {r.lds}
    .private_segment_fixed_size: 0
    .sgpr_count: 48
    .vgpr_count: {vgpr}
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [{r.threads}, 1, 1]
    .max_flat_workgroup_size: {r.threads}
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata""")
    return apply_prefetch("\n".join(lines) + "\n", r.p.get("inst_prefetch_distance"))


def emit_direct(section, r, acc):
    writeback = [
        "v_mbcnt_lo_u32_b32 v[v_tid], -1, 0",
        "v_add_nc_u32 v[v_tid], s[s_first], v[v_tid]",
        "wave_indices",
        "v_bfe_u32 v[v_half], v[v_tid], 4, 1",
        "v_add_nc_u32 v[v_wave_row], s[s_block_row], v[v_wave_row]",
        "v_add_nc_u32 v[v_wave_row], v[v_half], v[v_wave_row]",
        "v_mul_lo_u32 v[v_wave_row], s[s_ldc], v[v_wave_row]",
        "v_add_nc_u32 v[v_wave_col], s[s_block_col], v[v_wave_col]",
        "v_add_nc_u32 v[v_wave_col], v[v_lane_col], v[v_wave_col]",
        "v_add_nc_u32 v[v_c_addr], v[v_wave_row], v[v_wave_col]",
        "v_lshlrev_b32 v[v_c_addr], 2, v[v_c_addr]",
        "s_lshl_b32 s[s_c_step], s[s_ldc], 3",
    ]
    if r.pair_axis:
        writeback.extend([
            "// Undo the odd-wave fragment exchange with two nonnegative bases.",
            "s_and_b32 s[s_pair0], s[s_first], 32",
            "s_lshl_b32 s[s_pair0], s[s_pair0], 1",
            "s_sub_u32 s[s_pair1], 64, s[s_pair0]",
        ])
        if r.pair_axis == "A":
            writeback.extend([
                "s_mul_i32 s[s_pair0], s[s_pair0], s[s_ldc]",
                "s_mul_i32 s[s_pair1], s[s_pair1], s[s_ldc]",
                "s_mul_i32 s[s_c_skip], s[s_c_step], 9",
            ])
        writeback.extend(["v_add_nc_u32 v[v_c_other], s[s_pair1], v[v_c_addr]",
                          "v_add_nc_u32 v[v_c_addr], s[s_pair0], v[v_c_addr]"])
    define(section.address, "addr_global_c", *writeback,
           note="Recover lane and wave from s_first. v0:7 → C byte offsets and row-pair stride.")
    emit_writeback(section, r, acc)
