"""Single conservative Product baseline. Retire stores before address reuse."""

from S3_asm import legacy_writeback
from S3_asm.sections import define


def serial(r):
    store = ["// Retire each output row before recycling its address."]
    for i in range(8 * r.m):
        base = "v_c_other" if r.pair_axis == "A" and (i//8) % 2 else "v_c_addr"
        store.append(f"store_c_row {base}, v_acc+{(i//8)*r.n*8+i%8}")
        if i + 1 < 8 * r.m:
            store.append("s_waitcnt_vscnt null, 0")
        if r.pair_axis == "A":
            if i % 8 != 7 or i // 8 + 2 < r.m:
                step = "s_c_skip" if i % 8 == 7 else "s_c_step"
                store.append(f"advance_addr_global_c {base}, {step}")
        elif i + 1 < 8 * r.m:
            store.append("advance_addr_global_c v_c_addr, s_c_step")
            if r.pair_axis == "B":
                store.append("advance_addr_global_c v_c_other, s_c_step")
    return store


def emit(section, r, acc):
    batched = r.replay_rows
    if batched:
        define(section.address, "addr_next_c dst, prev, stride",
               r"v_add_nc_u32 v[\dst], s[\stride], v[\prev]",
               note="Compute the next C byte address, keeping prev untouched until VS completion.")
    else:
        define(section.address, "advance_addr_global_c base, stride",
               r"v_add_nc_u32 v[\base], s[\stride], v[\base]")
    define(section.data, "store_global_c base, src, disp",
           r"global_store_b32 v[\base], v[\src], s[s_c:s_c+1] offset:\disp")
    row = []
    for j in range(r.n):
        other = r"\base+1" if batched else "v_c_other"
        base = other if r.pair_axis == "B" and j % 2 else r"\base"
        col = j & ~1 if r.pair_axis == "B" else j
        row.append(rf"store_global_c {base}, \src+{8*j}, {64*col}")
    define(section.data, "store_c_row base, src", *row,
           note="src marks the first FP32 value. Consecutive output fragments are eight VGPRs apart.")
    store = legacy_writeback.independent(r, acc) if batched else serial(r)
    define(section.data, "store_c_tile", *store)
