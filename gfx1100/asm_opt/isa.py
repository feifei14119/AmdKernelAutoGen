"""RDNA3 wave32. Unknown instructions are opaque scheduling fences."""

import re
from functools import lru_cache
from dataclasses import replace

from .core import Instruction, require

REG = re.compile(
    r"(?<!\w)([vs])(?:\[(\d+)(?::(\d+))?\]|(\d+))(?:\.[lh])?(?!\w)|\b(exec|vcc|scc|m0)(?:_lo|_hi)?\b"
)
FP16_WMMA = "v_wmma_f32_16x16x16_f16"
MATRIX = {FP16_WMMA, "v_wmma_f32_16x16x16_bf16"}
LDS_READ = {f"ds_load_b{n}" for n in (32, 64, 96, 128)}
LDS_WRITE = {f"ds_store_b{n}" for n in (32, 64, 96, 128)}
MEMORY = LDS_READ | LDS_WRITE | {f"global_load_b{n}" for n in (32, 64, 96, 128)}
SIMPLE = {
    "v_add_nc_u32",
    "v_add_f32",
    "v_mul_f32",
    "v_mul_lo_u32",
    "v_lshlrev_b32",
    "v_lshrrev_b32",
    "v_mov_b32",
    "v_xor_b32",
    "v_and_b32",
    "v_or_b32",
    "v_bfe_u32",
    "v_lshl_add_u32",
    "v_sub_nc_u32",
    "v_fma_f32",
    "v_max_f32",
    "v_min_f32",
    "s_mov_b32",
    "s_mov_b64",
    "s_mul_i32",
    "s_min_u32",
    "s_add_u32",
    "s_sub_u32",
    "s_lshl_b32",
    "s_lshr_b32",
    "s_or_b32",
    "s_xor_b32",
    "s_and_b32",
    "s_addc_u32",
    "s_cselect_b32",
    *MATRIX,
}


VALU = {op for op in SIMPLE - MATRIX if op.startswith("v_")}
SALU = {op for op in SIMPLE if op.startswith("s_")} | {
    f"s_cmp_{op}_{kind}32"
    for op in ("eq", "lg", "gt", "ge", "lt", "le")
    for kind in ("i", "u")
}


def instruction_prefetch(x):
    """A fixed SOPP controlling fetch only. Mode zero is reserved on Navi31."""
    return x.fixed and bool(re.fullmatch(
        r"s_set_inst_prefetch_distance\s+(?:0x0*)?[1-3]", x.text
    ))


def resource(x):
    """Conservative reorder capabilities, independent of the timing decoder."""
    if x.op in MATRIX and not x.fixed:
        return "matrix"
    if x.op in VALU and not x.fixed:
        return "vector"
    if x.op in SALU and (
        not x.fixed
        or (x.op.startswith("s_cmp_") and x.writes == ("scc",))
        or (
            "scc" in x.writes
            and len(x.writes) == 2
            and any(re.fullmatch(r"s[0-9]+", r) for r in x.writes)
        )
    ):
        return "scalar"
    if x.op in MEMORY and (
        not x.fixed
        or x.op in LDS_WRITE
        and re.fullmatch(
            r"ds_store_b[0-9]+ v[0-9]+, v(?:[0-9]+|\[[0-9]+:[0-9]+\])(?: offset:[0-9]+)?", x.text
        )
    ):
        return x.memory
    return None


def registers(text):
    # Clients update these sets to add implicit operands.
    return set(_register_names(text))


@lru_cache(maxsize=16384)
def _register_names(text):
    out = set()
    for m in REG.finditer(text):
        if m[5]:
            out.add(m[5])
        else:
            a = int(m[2] or m[4])
            b = int(m[3] or a)
            require(a <= b < 256, "bad register range")
            out.update(m[1] + str(i) for i in range(a, b + 1))
    return frozenset(out)


class GFX1100:
    name = "gfx1100"

    def decode(self, idx, text, line, stack):
        # Cache the immutable operand description only. Positions and
        # expansion provenance belong to each individual occurrence.
        return replace(self._template(text), id=idx, line=line, stack=stack)

    @staticmethod
    @lru_cache(maxsize=16384)
    def _template(text):
        from .frontend import integer

        def lower(m):
            vals = [integer(x) for x in m[2].split(":")]
            return m[1] + (str(vals[0]) if len(vals) == 1 else f"[{vals[0]}:{vals[1]}]")

        text = re.sub(r"\b([vs])\[([^\]]+)\]", lower, text)
        op, *rest = text.split(maxsplit=1)
        op = re.sub(r"_e(?:32|64)$", "", op)
        args = rest[0] if rest else ""
        dst, _, src = args.partition(",")
        kind = op.split("_")[0]
        store = "_store" in op
        mem = re.fullmatch(r"(global|s|ds)_(load|store)_b(32|64|96|128)", op)
        known = op in SIMPLE or mem or op.startswith("s_cmp_")
        no_dst = store or not known or op.startswith("s_cmp_")
        writes = set() if no_dst else registers(dst)
        reads = registers(args if no_dst else src)
        if kind != "s":
            reads.add("exec")
        if op.startswith(("s_cmp_", "s_min_", "s_add", "s_sub", "s_lsh", "s_or_", "s_xor_", "s_and_")):
            writes.add("scc")
        if op.startswith(("s_addc", "s_cselect", "s_cbranch_scc")):
            reads.add("scc")
        if op.startswith("s_cbranch_exec"):
            reads.add("exec")
        if op.startswith("s_cbranch_vcc"):
            reads.add("vcc")
        if op.startswith("ds_bpermute_"):
            reads = registers(src) | {"exec"}
            writes = registers(dst)
        if op.startswith("v_cmp"):
            writes.add("vcc")
        if op.startswith("s_") and "saveexec" in op:
            reads = registers(src) | {"exec"}
            writes = registers(dst) | {"exec", "scc"}
        if op.startswith("v_cmpx"):
            writes.add("exec")
        counter = memory = ""
        if mem:
            memory = mem[1] + (":W" if store else ":R")
            counter = ("vs" if store else "vm") if kind == "global" else "lgkm"
        if op.startswith("ds_bpermute_"):
            counter, memory = "lgkm", "ds:permute"
        if "wmma" in op:
            kind = "wmma"
        if op.startswith("s_wait"):
            kind = "wait"
        if op == "s_barrier":
            kind = "barrier"
        # Keep special destinations, stores, status changes, unsupported operand
        # modes and synchronisation as anchors. Widths are whole registers.
        fixed = (
            not known
            or store
            or not writes
            or bool(writes & {"exec", "vcc", "scc", "m0"})
            or bool(re.search(r"\b(?:dpp|row_|quad_perm|glc|slc|dlc|tfe)|\.[lh]\b", args))
        )
        return Instruction(
            0,
            text,
            0,
            (),
            op,
            tuple(sorted(reads)),
            tuple(sorted(writes)),
            kind,
            memory,
            counter,
            bool(fixed),
        )


TARGETS = {"gfx1100": GFX1100}
