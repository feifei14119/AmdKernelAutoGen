"""RDNA3 spellings for the architecture-neutral probe class names.

Only probe generation uses this adapter. User assembly is never translated.
"""
import re

OPCODES = {
    "s_add_co_u32": "s_add_u32", "s_add_co_i32": "s_add_i32",
    "s_add_co_ci_u32": "s_addc_u32", "v_max_num_f32": "v_max_f32",
    "ds_load_b32": "ds_read_b32", "ds_load_b64": "ds_read_b64",
    "ds_load_b128": "ds_read_b128", "ds_load_2addr_b32": "ds_read2_b32",
    "ds_store_b32": "ds_write_b32", "ds_store_b64": "ds_write_b64",
    "ds_store_b128": "ds_write_b128",
}
for prefix in ("s_load", "s_buffer_load", "global_load", "global_store", "buffer_load"):
    for bits, suffix in ((32, "dword"), (64, "dwordx2"), (128, "dwordx4")):
        OPCODES[f"{prefix}_b{bits}"] = f"{prefix}_{suffix}"


def translate(text):
    """One instruction in, one instruction out (except the explicit idle fence)."""
    words = text.strip().split(None, 1)
    if not words:
        return text
    mnemonic, operands = words[0], words[1] if len(words) > 1 else ""
    counters = {"s_wait_dscnt": "lgkmcnt", "s_wait_kmcnt": "lgkmcnt", "s_wait_loadcnt": "vmcnt"}
    if mnemonic in counters:
        return f"s_waitcnt {counters[mnemonic]}({operands})"
    if mnemonic == "s_wait_storecnt":
        return f"s_waitcnt_vscnt null, {operands}"
    if mnemonic == "s_wait_alu":
        return f"s_waitcnt_depctr {operands}"
    if mnemonic == "s_wait_idle":
        return "s_waitcnt vmcnt(0) lgkmcnt(0)\ns_waitcnt_vscnt null, 0"
    return OPCODES.get(mnemonic, mnemonic) + (" " + operands if operands else "")
