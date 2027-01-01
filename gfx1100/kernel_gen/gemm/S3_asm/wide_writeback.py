"""Rebuild each wave's FP32 16x16 fragment as aligned row-major vectors."""

from S3_asm.sections import define


def emit(section, r):
    wb = r.p["writeback"]
    width = wb["width_B"]
    group = wb.get("fragments_per_pass", 1)
    pitch = wb.get("row_stride_B", 64)
    stride = wb["wave_stride_B"]
    layout = wb.get("layout", "compact")
    elements = width // 4
    lanes_per_row = 16 // elements
    band_rows = 32 // lanes_per_row
    bands = range(0, 8, elements)

    def shift(power_of_two):
        return power_of_two.bit_length() - 1

    def registers(base):
        return f"v[{base}]" if elements == 1 else f"v[{base}:{base}+{elements-1}]"

    def lane_offset(dst, lane_bytes):
        # Static offsets always add pairs of rows. They cannot change the
        # parity used by the XOR map. v_c_vector is dead during LDS setup.
        if layout == "compact":
            return [f"v_lshl_add_u32 v[{dst}], v[v_c_lane], {shift(lane_bytes)}, v[v_c_slice]"]
        ops = [f"v_lshlrev_b32 v[{dst}], {shift(lane_bytes)}, v[v_c_lane]"]
        if layout == "padded":
            ops.extend([
                "// Add 16 padding bytes for each preceding 64-byte row.",
                f"v_lshrrev_b32 v[v_c_vector], 6, v[{dst}]",
                f"v_lshl_add_u32 v[{dst}], v[v_c_vector], 4, v[{dst}]",
            ])
        else:
            ops.extend([
                "// XOR the column by eight FP32s in odd rows, both on write and read.",
                f"v_lshrrev_b32 v[v_c_vector], 1, v[{dst}]",
                "v_and_b32 v[v_c_vector], 32, v[v_c_vector]",
                f"v_xor_b32 v[{dst}], v[v_c_vector], v[{dst}]",
            ])
        return [*ops, f"v_add_nc_u32 v[{dst}], v[v_c_slice], v[{dst}]"]

    # Use the last operand scratch only after the tail has drained. The wave
    # origin and TG origin stay in elements until multiplied by the runtime LD.
    if r.n16:
        define(section.address, "addr_lds_store_c",
               "v_and_b32 v[v_c_publish], 15, v[v_c_lane]",
               "v_lshl_add_u32 v[v_c_publish], v[v_c_publish], 6, v[v_c_slice]",
               "v_lshrrev_b32 v[v_c_vector], 4, v[v_c_lane]",
               "v_lshl_add_u32 v[v_c_publish], v[v_c_vector], 5, v[v_c_publish]",
               note="Row L%16, columns 8*(L/16)..+7. Two consecutive B128 vectors per lane.")
    else:
        define(section.address, "addr_lds_store_c", *lane_offset("v_c_publish", 4),
               note=f"Producer lane writes one FP32. Component e adds e * {2*pitch} bytes.")
    define(section.address, "addr_lds_load_c", *lane_offset("v_c_reload", width),
           note=f"Each lane reads {elements} FP32s per {32*width}-byte band.")
    wave_base = (f"v_lshlrev_b32 v[v_c_slice], {shift(stride)}, v[v_wave]"
                 if stride & (stride - 1) == 0 else f"v_mul_lo_u32 v[v_c_slice], {stride}, v[v_wave]")
    slice_note = ("Recover wave and lane. Reuse retired A/B LDS as disjoint 1 KiB wave slices."
                  if "layout" not in wb else
                  f"Each wave owns {stride} bytes: {group} {layout} slots, {pitch} bytes per row.")
    define(section.address, "addr_global_c",
           "v_mbcnt_lo_u32_b32 v[v_tid], -1, 0",
           "v_add_nc_u32 v[v_tid], s[s_first], v[v_tid]",
           "wave_indices",
           "v_and_b32 v[v_c_lane], 31, v[v_tid]",
           wave_base,
           "addr_lds_store_c",
           "addr_lds_load_c",
           f"// Lane L starts at row L/{lanes_per_row}, column {elements}*(L%{lanes_per_row}).",
           "v_add_nc_u32 v[v_wave_row], s[s_block_row], v[v_wave_row]",
           f"v_lshrrev_b32 v[v_c_vector], {shift(lanes_per_row)}, v[v_c_lane]",
           "v_add_nc_u32 v[v_wave_row], v[v_c_vector], v[v_wave_row]",
           "v_mul_lo_u32 v[v_wave_row], s[s_ldc], v[v_wave_row]",
           "v_add_nc_u32 v[v_wave_col], s[s_block_col], v[v_wave_col]",
           f"v_and_b32 v[v_c_vector], {lanes_per_row-1}, v[v_c_lane]",
           f"v_lshl_add_u32 v[v_wave_col], v[v_c_vector], {shift(elements)}, v[v_wave_col]",
           "v_add_nc_u32 v[v_c_origin], v[v_wave_row], v[v_wave_col]",
           "v_lshlrev_b32 v[v_c_origin], 2, v[v_c_origin]",
           f"s_lshl_b32 s[s_c_band], s[s_ldc], {shift(band_rows*4)}",
           *(["s_lshr_b32 s[s_c_flip], s[s_first], 5",
              "s_and_b32 s[s_c_flip], s[s_c_flip], 1"] if r.pair_axis else []),
           note=slice_note)

    def coordinate(name, axis, index):
        # A and B pairing exchange logical fragments in odd waves only.
        if r.pair_axis == axis:
            return f"s_xor_b32 s[{name}], s[s_c_flip], {index}"
        return f"s_mov_b32 s[{name}], {index}"

    define(section.address, "addr_c_fragment i, j",
           coordinate("s_c_row", "A", r"\i"),
           coordinate("s_c_col", "B", r"\j"),
           "s_mul_i32 s[s_c_row], s[s_c_row], s[s_ldc]",
           "s_add_u32 s[s_c_row], s[s_c_row], s[s_c_col]",
           "s_lshl_b32 s[s_c_row], s[s_c_row], 6",
           "v_add_nc_u32 v[v_c_vector], s[s_c_row], v[v_c_origin]",
           note="Undo any odd-wave exchange. Each fragment step is 16 FP32s along M or N.")
    define(section.address, "advance_c_band",
           "v_add_nc_u32 v[v_c_vector], s[s_c_band], v[v_c_vector]",
           note=f"Advance {band_rows} rows in C after the previous store retires.")
    # Concrete DS immediates keep the structured source and Flat ISA identical.
    # Each slot is revisited only after the previous pass has released it.
    def transfer(name, slot):
        return name if "layout" not in wb else f"{name}_{slot}"

    for slot in range(group):
        base = slot * 16 * pitch
        if r.n16:
            define(section.data, transfer("store_lds_c", slot) + " src",
                   *[rf"ds_store_b128 v[v_c_publish], v[\src+{e}:\src+{e+3}] offset:{base+4*e}"
                     for e in (0, 4)],
                   note=f"Publish N16 slot {slot} without accumulator moves.")
        else:
            define(section.data, transfer("store_lds_c", slot) + " src",
                   *[rf"ds_store_b32 v[v_c_publish], v[\src+{e}] offset:{base + 2*pitch*e}"
                     for e in range(8)],
                   note="Scatter WMMA values in row-major order. Linear element index = 32*e + lane."
                   if "layout" not in wb else f"Publish fragment to LDS slot {slot}.")
        reads = []
        for offset in bands:
            dst = registers(rf"\dst+{offset}")
            disp = base + 2*pitch*offset
            reads.append(f"ds_load_b{8*width} {dst}, v[v_c_reload] offset:{disp}")
        define(section.data, transfer("load_lds_c", slot) + " dst", *reads,
               note=f"Reload {len(bands)} bands into the retired fragment's eight registers.")
    src = registers(r"\src")
    define(section.data, "store_global_c src",
           f"global_store_b{8*width} v[v_c_vector], {src}, s[s_c:s_c+1]",
           note=f"Each lane writes {width} aligned bytes to C.")
    stores = []
    for offset in bands:
        if offset:
            stores.append("advance_c_band")
        stores.extend([rf"store_global_c \src+{offset}", "s_waitcnt_vscnt null, 0"])
    # An archived single-fragment source included scatter and gather in
    # store_c_fragment itself. Preserve its macro boundaries for exact replay.
    ring = wb.get("pipeline")
    single = group == 1 and not ring
    prefix = []
    if single:
        for name in ("store_lds_c", "load_lds_c"):
            prefix.extend([rf"{transfer(name, 0)} \src", "s_waitcnt lgkmcnt(0)"])
    define(section.data, "store_c_fragment src, i, j",
           *prefix, r"addr_c_fragment \i, \j", *stores,
           note="Drain each transfer before reusing its storage or address. No other wave reads this slice.")
    calls = []
    if ring:
        for event in ring["events"]:
            calls.append(f"// Tick {event['tick']} {event['stage']} stripe {event['stripe']}")
            if event["wait"]:
                calls.append("s_waitcnt lgkmcnt(0)")
            for j in range(event["count"]):
                cell = event["first"] + j
                if event["stage"] == "S":
                    calls.append(f"store_c_fragment v_acc+{8*cell}, {cell//r.n}, {cell%r.n}")
                else:
                    name = "store_lds_c" if event["stage"] == "W" else "load_lds_c"
                    calls.append(f"{transfer(name, event['offset'] + j)} v_acc+{8*cell}")
    for first in range(0, 0 if ring else r.m*r.n, group):
        cells = range(first, min(first + group, r.m*r.n))
        if not single:
            calls.append(f"// Pass {first//group}: scatter {len(cells)} fragments, then gather in place.")
            for name in ("store_lds_c", "load_lds_c"):
                calls.extend(f"{transfer(name, slot)} v_acc+{8*cell}" for slot, cell in enumerate(cells))
                calls.append("s_waitcnt lgkmcnt(0)")
        calls.extend(f"store_c_fragment v_acc+{8*cell}, {cell//r.n}, {cell%r.n}" for cell in cells)
    define(section.data, "store_c_tile", *calls,
           note=f"Pipeline {ring['stripes']} stripes across {ring['slots']} slots." if ring else
           "Recycle the same wave-private LDS slice for each 16x16 fragment." if "layout" not in wb
           else f"Reuse wave-private LDS across {wb['passes']} passes. Only the last pass may be short.")
