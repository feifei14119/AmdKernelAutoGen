"""Subset decoder for expanded gfx1100 wave32 code. Conditional paths must be explicit."""

import re
from dataclasses import dataclass
from math import prod

from .profile import check

REG = re.compile(r"(?<!\w)([vs])(?:\[(\d+):(\d+)\]|(\d+))(?!\w)")


def registers(s):
    out = []
    for m in REG.finditer(s):
        kind, lo, hi, one = m.groups()
        a, b = int(one or lo), int(one or hi)
        check(a <= b < (256 if kind == "v" else 128), "invalid register interval")
        out.extend(f"{kind}{i}" for i in range(a, b + 1))
    return tuple(out)


@dataclass(frozen=True)
class Inst:
    text: str
    pc: int
    op: str
    unit: str
    read: tuple
    write: tuple
    width: int = 0
    wait: tuple = ()
    taken: bool = False
    size: int = 4
    dep_mode: int | None = None


def encoded_size(text):
    """Estimate bytes for expanded gfx11 assembly, including common literal extensions."""
    op, _, args = text.strip().partition(" ")
    if op.startswith(("global_", "ds_", "s_load", "s_setreg_imm32_b32")):
        return 8
    size = (
        8
        if "_e64" in op or op.startswith(("v_wmma", "v_fma", "v_mul_lo", "v_bfe_", "v_lshl_add_"))
        else 4
    )
    if op.startswith(("s_min_", "s_mul_", "s_add_", "s_sub_", "s_mov_", "v_mul_lo_", "v_add_nc_", "v_mov_")):
        # LLVM expands simple nonnegative integer layout expressions in our templates.
        for operand in args.split(",")[1:]:
            term = operand.strip()
            if re.fullmatch(r"0[xX][0-9a-fA-F]+", term):
                value = int(term, 16)
            elif re.fullmatch(r"-?[0-9]+(?:[+*][0-9]+)*", term):
                value = sum(prod(map(int, part.split("*"))) for part in term.split("+"))
            else:
                continue
            if not -16 <= value <= 64:
                return size + 4
    return size


def decode(line, pc=0, taken=False, *, dep_mode=None):
    from .depctr import mode, wait_limit
    check(dep_mode in (None, 0, 2), "unsupported scheduling mode")
    op, _, args = line.strip().partition(" ")
    first, _, tail = args.partition(",")
    # Wave32 full/empty mask control. Track readiness, without assuming
    # which lanes pass a data-dependent predicate.
    mask = first.strip() == "exec_lo" and op in ("s_mov_b32", "s_cselect_b32")
    if mask:
        fields = [v.strip() for v in tail.split(",")]
        check(len(fields) == (1 if op == "s_mov_b32" else 2)
              and all(v in {"0", "-1", "0xffffffff"} for v in fields),
              "unsupported EXEC mask")
    else:
        check(not re.search(r"\bexec_(lo|hi)\b", args), "unsupported EXEC operand")
    uses = registers(tail)
    dst = ("exec_lo",) if mask else registers(first)
    wait = ()
    width = 0
    size = encoded_size(line)
    mem = re.fullmatch(r"(ds|global|s)_(load|read|store|write)_b(32|64|96|128)", op)
    if op.startswith("s_setreg"):
        dep_mode = mode(line)
        unit = "sched"
    elif op == "s_waitcnt_depctr":
        unit = "wait"
        limit = wait_limit(line)
        if limit != 15:
            wait = (("va_vdst", limit),)
    elif mem:
        kind, direction, bits = mem.groups()
        store = direction in ("store", "write")
        width = int(bits) // 8
        unit = {"ds": "lds", "global": "global", "s": "smem"}[kind] + (
            "_write" if store else "_read"
        )
        check(
            not (kind == "s" and store) and (store or len(dst) == width // 4),
            "invalid load or store",
        )
        check(
            dst and uses and (not store or len(registers(tail.split(",")[0])) == width // 4),
            "bad memory operands",
        )
        if store:
            uses, dst = registers(args), ()
    elif op.startswith("v_wmma_"):
        unit = "matrix"
        n = 2 if op.endswith("iu4") else 4 if op.endswith("iu8") else 8
        zero = bool(re.search(r",\s*0$", args))
        check(
            len(dst) == 8
            and [len(registers(part)) for part in tail.split(",")] == [n, n, 0 if zero else 8]
            and all(r.startswith("v") for r in dst + uses),
            "matrix operands",
        )
        if zero:
            op += "__c0"
    elif op in ("s_waitcnt", "s_waitcnt_vscnt"):
        unit = "wait"
        args = args.strip()
        if op.endswith("_vscnt"):
            wait = (("vscnt", int(tail, 0)),)
        elif re.fullmatch(r"(0x[0-9a-f]+|[0-9]+)", args):
            imm = int(args, 0)
            check(imm <= 0xffff, "wait immediate out of range")
            # GFX11 SOPP SIMM16. EXP is idle in this ISA subset. VS is separate.
            wait = (("vmcnt", imm >> 10), ("lgkmcnt", (imm >> 4) & 63))
        else:
            expr = r"(vmcnt|lgkmcnt|expcnt|vscnt)\((0x[0-9a-f]+|\d+)\)"
            wait = tuple((name, int(v, 0)) for name, v in re.findall(expr, args))
            check(re.fullmatch(expr + r"(?:\s*(?:&\s*)?" + expr + r")*", args),
                  "unsupported wait counter")
            check(len(dict(wait)) == len(wait), "duplicate wait counter")
            check(all(v <= (7 if name == "expcnt" else 63) for name, v in wait),
                  "wait count out of range")
        check(all(v >= 0 for _, v in wait), "negative counter")
    elif op == "s_clause":
        check(re.fullmatch(r"(?:0[xX][0-9A-Fa-f]+|[1-9][0-9]*)", args.strip()), "bad s_clause")
        width = int(args, 0) + 1
        check(2 <= width <= 63, "unsupported s_clause length or break field")
        unit = "clause"
    elif op == "s_barrier":
        unit = "barrier"
    elif op in ("s_branch", "s_cbranch_scc0", "s_cbranch_scc1"):
        unit = "branch"
        if "scc" in op:
            uses = ("scc",)
    elif op == "s_nop":
        unit = "nop"
        width = int(args, 0) + 1
        check(width >= 1, "negative nop")
    elif op == "s_min_u32" or re.fullmatch(
        r"s_(cmp_(eq|lg|gt|ge|lt|le)|addc?|subb?|lsh[lr]|mov|cselect|and|mul|bfe|or|xor)_[biu](32|64)",
        op,
    ):
        unit = "scalar"
        if op.startswith("s_cmp"):
            uses, dst = registers(args), ("scc",)
        if op.startswith(("s_addc", "s_subb", "s_cselect")):
            uses += ("scc",)
        if op.startswith(("s_min_", "s_add", "s_sub", "s_lsh", "s_and", "s_or", "s_xor")):
            dst += ("scc",)
    elif re.fullmatch(r"v_(exp|rcp|sqrt|rsq|log)_f(16|32)(_e(32|64))?", op):
        unit = "trans"
    elif re.fullmatch(
        r"v_(add(_nc)?|sub(_nc)?|mul(_lo)?|fma|max|mov|readfirstlane|lsh[lr](rev)?|and|xor|cvt_[fiu](16|32)|perm)_[fbiu](16|32)(_e(32|64))?",
        op,
    ):
        unit = "vector"
    else:
        raise ValueError(f"unsupported opcode: {op}")
    check(
        "::" not in line and not re.search(r"\b(exec|vcc|m0)\b", args), "unsupported implicit state"
    )
    if unit in ("vector", "trans", "scalar"):
        check(dst and tail.strip(), "missing operands")
    return Inst(line, pc, op, unit, uses, dst, width, wait, taken, size, dep_mode)


# RDNA3 ISA §5.2. Deliberately narrower than the hardware. Support only
# independent global loads, no breaks, internal instructions or cache modifiers.
_LOAD = re.compile(
    r"global_load_b(?:32|64|96|128)\s+v(?:\d+|\[\d+:\d+\]),\s*"
    r"(?:v\d+,\s*s\[\d+:\d+\]|v\[\d+:\d+\],\s*off)(?:\s+offset:-?\d+)?"
)


def check_load(x, reads, writes):
    check(x.unit == "global_read" and _LOAD.fullmatch(x.text.strip()), "unsupported s_clause member")
    check(
        (len(x.read) == 3 and x.read[1].startswith("s"))
        or (len(x.read) == 2 and x.read[1].startswith("v")),
        "invalid s_clause address",
    )
    check(not writes.intersection(x.read + x.write) and not reads.intersection(x.write),
          "dependent s_clause members")
    reads.update(x.read)
    writes.update(x.write)


def check_clauses(code, boundaries=()):
    found = False
    for i, x in enumerate(code):
        if x.unit != "clause":
            continue
        found = True
        check(2 <= x.width <= 63 and i + x.width < len(code), "truncated s_clause")
        reads, writes = set(), set()
        for j in range(i + 1, i + x.width + 1):
            check(j not in boundaries, "s_clause crosses label or directive")
            check_load(code[j], reads, writes)
    return found


def parse(src, entry=None, branches=None):
    """Follow exactly one path to its backedge. Conditional choices are supplied by the caller."""
    labels = {}
    boundaries = set()
    lines = []
    pc = 0
    for line in src.expandtabs().splitlines():
        text = re.split(r"//|;", line)[0].strip()
        if not text:
            continue
        if text.startswith(".") or text.endswith(":"):
            boundaries.add(len(lines))
        if text.endswith(":"):
            check(text[:-1] not in labels, "duplicate label")
            labels[text[:-1]] = len(lines)
        elif not text.startswith("."):
            lines.append((pc, text))
            pc += encoded_size(text)
        elif text.startswith(
            (".macro", ".rept", ".include", ".irp", ".if", ".inst", ".long", ".byte")
        ):
            raise ValueError("expand assembly macros first")
    for i, (pc, text) in enumerate(lines):
        if text.split()[0] == "s_clause":
            count = decode(text, pc).width
            check_clauses([decode(t, offset) for offset, t in lines[i:i+1+count]],
                          {b-i for b in boundaries})
    check(not entry or entry in labels, "unknown entry")
    start = labels[entry] if entry else 0
    setters = [i for i, (_, t) in enumerate(lines) if t.startswith("s_setreg")]
    check(not setters or setters == [0], "unsupported non-entry scheduling mode")
    entry_mode = decode(lines[0][1]).dep_mode if setters else None
    i = start
    stream = []
    seen = set()
    while i < len(lines):
        check(i not in seen, "unexpected nested cycle")
        seen.add(i)
        pos, text = lines[i]
        taken = False
        if text.startswith(("s_branch", "s_cbranch")):
            label = text.split()[-1]
            if text.startswith("s_branch"):
                taken = True
            elif label in (branches or {}):
                taken = branches[label]
            else:
                raise ValueError("branch choice required: " + label)
            check(label in labels and type(taken) is bool, "invalid branch")
        if text == "s_endpgm":
            break
        stream.append(decode(text, pos, taken, dep_mode=entry_mode))
        i = labels[label] if taken else i + 1
        if i == start:
            break
    check(stream, "empty execution path")
    return tuple(stream)


def metadata(src):
    result = {}
    for key, field in (
        ("lds", "amdhsa_group_segment_fixed_size"),
        ("vgpr", "vgpr_count"),
        ("sgpr", "sgpr_count"),
    ):
        m = re.search(r"\." + field + r":?\s+(\d+)", src)
        if m:
            result[key] = int(m[1])
    return result
