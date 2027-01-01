"""Prove indexed LDS separation for one already certified concrete parent.

The only known live-in is workitem_id.x from the wave32 ABI. Evaluate integer
address expressions over every thread. Logical rings never grant permission.
"""

import re
from collections import deque
from functools import lru_cache

from asm_opt.analysis import cfg
from asm_opt.core import require
from asm_opt.isa import GFX1100, MEMORY, SIMPLE, instruction_prefetch

_MASK = (1 << 32) - 1
_MATH = {
    "v_mov_b32": (1, lambda a: a),
    "v_add_nc_u32": (2, lambda a, b: a + b),
    "v_sub_nc_u32": (2, lambda a, b: a - b),
    "v_mul_lo_u32": (2, lambda a, b: a * b),
    "v_lshlrev_b32": (2, lambda a, b: b << (a & 31)),
    "v_lshrrev_b32": (2, lambda a, b: b >> (a & 31)),
    "v_lshl_add_u32": (3, lambda a, b, c: (a << (b & 31)) + c),
    "v_xor_b32": (2, lambda a, b: a ^ b),
    "v_or_b32": (2, lambda a, b: a | b),
    "v_and_b32": (2, lambda a, b: a & b),
}
# Unknown destination semantics, hidden register writes and indirect branches
# invalidate the proof rather than inheriting a value across an opaque op.
_KNOWN = (
    SIMPLE
    | MEMORY
    | {
        "v_readfirstlane_b32",
        "s_setreg_imm32_b32",
        "s_waitcnt",
        "s_waitcnt_depctr",
        "s_waitcnt_vscnt",
        "s_clause",
        "s_barrier",
        "s_nop",
        "s_branch",
        "s_cbranch_scc1",
        "s_cbranch_scc0",
        "s_endpgm",
        *(f"s_load_b{w}" for w in (32, 64, 96, 128)),
    }
)


@lru_cache(maxsize=8192)
def _known(x):
    return (
        "exec" not in x.writes
        and (x.op in _KNOWN or instruction_prefetch(x) or x.op.startswith("s_cmp_"))
        and not re.search(
            r"\b(?:tfe|dpp\w*|sdwa|gds|lds|row_\w*|quad_perm)\b|\.[hl]\b", x.text
        )
    )


def _eval(x, env, threads):
    if x.op not in _MATH or len(x.writes) != 1:
        return None
    arity, fn = _MATH[x.op]
    args = [s.strip() for s in x.text.split(None, 1)[1].split(",")]
    if len(args) != arity + 1 or args[0] != x.writes[0]:
        return None
    data = []
    for arg in args[1:]:
        if re.fullmatch(r"v\d+", arg) and arg in env:
            data.append(env[arg])
        elif re.fullmatch(r"-?(?:0x[0-9a-fA-F]+|[0-9]+)", arg):
            data.append((int(arg, 0) & _MASK,) * threads)
        else:
            return None
    return tuple(fn(*lane) & _MASK for lane in zip(*data, strict=True))


@lru_cache(maxsize=64)
def _entry(prefix, threads):
    """All-path meet of reaching values at the loop entrance.

    None is unreachable. Missing registers are unknown. A join can only
    discard facts. Any EXEC change invalidates this model.
    """
    end = len(prefix)
    state = [None] * (end + 1)
    state[0] = {"v0": tuple(range(threads))}
    todo = deque([0])
    while todo:
        i = todo.popleft()
        if i == end:
            continue
        text, targets = prefix[i]
        x = GFX1100._template(text)
        require(_known(x), "opaque setup")
        env = state[i].copy()
        value = _eval(x, env, threads)
        for reg in x.writes:
            env.pop(reg, None)
        if value is not None:
            env[x.writes[0]] = value
        for j in targets:
            if j > end:  # a bypass can only reach the suffix
                continue
            before = state[j]
            after = (
                env
                if before is None
                else {k: v for k, v in before.items() if env.get(k) == v}
            )
            if before != after:
                state[j] = after
                todo.append(j)
    require(state[end] is not None, "unreachable loop")
    return tuple(state[end].items())


def _abi(source, entry, threads, limit):
    require(source.count(".amdhsa_kernel ") == 1, "ambiguous descriptor")
    tail = source.split(".amdhsa_kernel ")[1]
    require(tail.splitlines()[0].strip() == entry, "wrong entry")
    for name, value in [
        ("amdhsa_system_vgpr_workitem_id", 0),
        ("amdhsa_wavefront_size32", 1),
        ("amdhsa_group_segment_fixed_size", limit),
    ]:
        require(
            re.findall(rf"(?m)^\s*\.{name}\s+([^\n]+)$", tail) == [str(value)],
            "launch descriptor",
        )
    sizes = re.findall(r"(?m)^\s*\.reqd_workgroup_size:\s*\[([^\]]+)\]", tail)
    require(
        len(sizes) == 1 and [int(x) for x in sizes[0].split(",")] == [threads, 1, 1],
        "workgroup geometry",
    )


def access_spec(x):
    # No GDS, swizzle, split-offset or dual-address forms.
    data = r"v(?:\d+|\[\d+:\d+\])"
    pattern = (
        rf"ds_load_b(32|64|96|128) {data}, (v\d+)"
        if x.memory == "ds:R"
        else rf"ds_store_b(32|64|96|128) (v\d+), {data}"
    )
    match = re.fullmatch(pattern + r"(?: offset:(\d+))?", x.text)
    require(match is not None, "unknown indexed access")
    return (x.memory, int(match[1]) // 8, match[2], int(match[3] or 0))


@lru_cache(maxsize=4096)
def byte_mask(base, width, offset, limit):
    require(0 <= offset <= 65535, "offset overflow")
    require(0 < limit <= 65536 and width in (4, 8, 12, 16) and base, "invalid LDS footprint")
    mask = 0
    for value in base:
        addr = value + offset
        require(
            0 <= addr <= limit - width and addr % (4 if width == 12 else width) == 0,
            "unaligned or out of bounds",
        )
        mask |= ((1 << width) - 1) << addr
    return mask


def invariant_addresses(p, entry, start, stop, threads, limit):
    """Return verified entry VGPR vectors and block boundaries for this region."""
    require(
        type(threads) is int and 0 < threads <= 1024 and not threads % 32
        and type(limit) is int and 0 < limit <= 65536
        and 0 < start < stop <= len(p.code) and p.labels.get(entry) == 0
        and p.code[0].dep_mode == 2,
        "unsupported LDS context",
    )
    _abi(p.source, entry, threads, limit)
    succ, blocks = cfg(p)
    require(
        all(not any(start < t < stop for t in succ[i]) for i in range(start))
        and all(not any(t < start for t in succ[i]) for i in range(start, stop))
        and all(not any(t < stop for t in succ[i]) for i in range(stop, len(p.code))),
        "open loop region",
    )
    require(
        all(x.op == GFX1100._template(x.text).op for x in p.code[:start]),
        "control drift",
    )
    values = dict(
        _entry(
            tuple((x.text, tuple(succ[i])) for i, x in enumerate(p.code[:start])),
            threads,
        )
    )
    # Only loop-invariant addresses. A rewrite (including a later register
    # loan) invalidates the address even if the original stream was safe.
    for x in p.code[start:stop]:
        decoded = GFX1100._template(x.text)
        require(
            _known(decoded) and x.op == decoded.op and x.memory == decoded.memory,
            "opaque loop op",
        )
        for reg in decoded.writes:
            values.pop(reg, None)
    cuts = set(blocks)
    return values, cuts
