"""Replay only the writeback attached to an older, frozen Product candidate.

Validate the archived choices against the frozen IR before reconstructing the
old source. Fresh baselines never rank or allocate alternative row addresses.
"""

from asm_opt.core import digest, require


def replay_rows(candidate, ir):
    policy = candidate.get("writeback_policy", "serial")
    require(policy in ("serial", "independent_rows"), "unknown product writeback policy")
    choices = candidate.get("epilogue_choices")
    if choices is None:
        require(policy == "serial", "writeback policy requires a frozen historical choice")
        return False
    require("knowledge_review" not in candidate and
            digest(choices) == digest(expected_choices(ir)) and
            any(c["policy"] == policy and c["eligible"] for c in choices),
            "writeback policy requires a frozen historical choice")
    return policy == "independent_rows"


def expected_choices(ir):
    """Recompute only the historical resource receipt, including allocator holes."""
    slots = ir.get("resources", {}).get("vgpr_slot_allocation")
    m, n = ir["wave_repeat_mn"]
    if (not slots or ir["problem"]["layout"][2] != "r"
            or ir["launch_contract"]["shape"] != "full_tiles"
            or list(ir["wave_mn"]) != [16 * m, 16 * n]):
        return [dict(policy="serial", eligible=True)]
    rows, stores = 8 * m, 8 * m * n
    axis = ir.get("lds_pair_axis")
    groups, width = rows // (2 if axis == "A" else 1), 2 if axis else 1
    batch = batch_groups(rows, axis, slots - stores)
    drains = (groups + batch - 1) // batch if batch else None
    return [
        dict(policy="serial", eligible=True, stores_per_wave=stores,
             address_vgprs=width, drains_per_wave=rows),
        dict(policy="independent_rows", stores_per_wave=stores,
             eligible=bool(drains and drains < rows), address_vgprs=batch * width,
             groups_per_batch=batch, drains_per_wave=drains),
    ]


def batch_groups(total_rows, pair_axis, acc):
    """Count independent address groups below the first live accumulator.

    The address setup retains v0:5 and puts the initial address(es) at v6:7.
    A swaps adjacent row fragments, B swaps adjacent column fragments. Both
    use two addresses per group, but only the former covers two output rows.
    """
    if pair_axis not in (None, "A", "B") or type(acc) is not int:
        raise ValueError("invalid epilogue address pool")
    if type(total_rows) is not int or total_rows <= 0 or (pair_axis == "A" and total_rows % 2):
        raise ValueError("invalid epilogue row count")
    groups = total_rows // (2 if pair_axis == "A" else 1)
    return min(groups, max(0, acc - 6) // (2 if pair_axis else 1))


def independent(r, acc):
    """Precompute a batch of immutable addresses in dead operand VGPRs.

    A pairing advances two M fragments in parallel. B pairing needs two
    column bases for a single row. The final batch drains in the epilogue.
    """
    rows = 2 if r.pair_axis == "A" else 1
    width = 2 if r.pair_axis else 1
    groups = 8 * r.m // rows
    count = batch_groups(8 * r.m, r.pair_axis, acc)
    require(1 <= count <= groups and 6 + width * count <= acc,
            "unsafe C address batch")
    store = [
        f"// Independent rows: v6:{6+width*count-1} hold at most {count} address groups.",
        "// Keep v_tid live for the timing log. Never clobber an accumulator or an in-flight address.",
    ]
    for first in range(0, groups, count):
        end = min(first + count, groups)
        if first:
            store.append("s_waitcnt_vscnt null, 0")
        for group in range(max(first, 1), end):
            # On pool wrap, the last address in each chain is now dead as a
            # memory operand but remains the input to the next row advance.
            slot = group % count
            prior = (group - 1) % count
            stride = "s_c_skip" if rows == 2 and group % 8 == 0 else "s_c_step"
            for chain in range(width):
                dst = slot * width + chain
                src = prior * width + chain
                store.append(f"addr_next_c v_c_addr+{dst}, v_c_addr+{src}, {stride}")
        store.append("s_waitcnt_depctr depctr_va_vdst(0)")
        for group in range(first, end):
            for row in range(rows):
                frag = (group // 8) * rows + row
                src = frag * r.n * 8 + group % 8
                base = (group - first) * width + row
                store.append(f"store_c_row v_c_addr+{base}, v_acc+{src}")
    return store
