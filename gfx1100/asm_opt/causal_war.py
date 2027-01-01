"""A limited Mode 2 WAR proof. No latency or completion-order assumptions.

GFX11 Guide §§1.4.1, 4.3.6, 4.6.9, 5.3.1.1, 5.4.1.1, 5.4.4.
If an old source were still needed by U, neither U nor a complete,
true consumer V of U's result could have finished. The separate same-type
case uses execution order through operand gathering. Both issued and
counted before VA_VDST <= 1. This says nothing about U's writeback.
"""

from collections import deque
from functools import lru_cache
import re

from .analysis import wait_limits
from .core import require
from .isa import MATRIX, SALU, VALU, registers, instruction_prefetch

_WORD = {"v_add_nc_u32", "v_sub_nc_u32", "v_xor_b32"}
_VECTOR = VALU | MATRIX | {"v_nop", "v_mbcnt_lo_u32_b32", "v_readfirstlane_b32"}
_SCALAR = SALU | {
    "s_cmp_ge_u32", "s_cmp_lt_u32", "s_cmp_le_u32", "s_waitcnt", "s_waitcnt_depctr",
    "s_waitcnt_vscnt", "s_barrier", "s_nop", "s_clause", "s_branch", "s_cbranch_scc0",
    "s_cbranch_scc1", "s_getreg_b32", "s_endpgm", "s_load_b32", "s_load_b64",
    "s_load_b128", "s_load_b256", "s_load_b512",
}
_MEM = re.compile(r"(ds|global)_(load|store)_b(32|64|96|128)")
_ALL = (1 << 256) - 1


def _abi(p, linked):
    if linked is None:
        # Only the actual expanded directive and the single metadata block.
        descriptor = [s for s in p.lines if isinstance(s, str)
                      and s.startswith(".amdhsa_wavefront_size32")]
        notes = [s for s in p.lines if isinstance(s, str) and s.startswith(".amdgpu_metadata")]
        require(len(descriptor) == len(notes) == 1 and
                descriptor[0].split() == [".amdhsa_wavefront_size32", "1"], "WAR wave descriptor")
        meta = notes[0]
    else:
        meta, symbol = linked
        require(meta and re.findall(r"(?m)^\s*\.symbol:\s*(\S+)", meta) == [symbol + ".kd"],
                "WAR requires linked kernel metadata")
    require(re.findall(r"(?m)^\s*\.wavefront_size:\s*(\S+)", meta) == ["32"]
            and re.findall(r"(?m)^\s*amdhsa.target:\s*(\S+)", meta)
            == ["amdgcn-amd-amdhsa--gfx1100"], "WAR requires gfx1100 wave32")
    shape = re.findall(
        r"(?m)^\s*\.reqd_workgroup_size:\s*(\[\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\]|"
        r"(?:-\s+\d+\s*){3})\s*$", meta)
    require(len(shape) == meta.count(".reqd_workgroup_size:") == 1, "WAR workgroup shape")
    x, y, z = map(int, re.findall(r"\d+", shape[0]))
    require(0 < x*y*z <= 1024 and x*y*z % 32 == 0, "WAR requires full waves")


def _decode(x):
    """Only exact, full-width true inputs. A same-register name is insufficient."""
    from .depctr import mask

    args = [a.strip() for a in x.text.split(None, 1)[1].split(",")]
    if x.op in MATRIX:
        require(len(args) == 4 and all(re.fullmatch(r"v\[\d+:\d+\]", a)
                and mask(a).bit_count() == 8 for a in args), "WAR matrix shape")
        d, a, b, c = map(mask, args)
        require(not d & (a | b), "WAR matrix destination aliases A/B")
        if d == c and not a & b:
            return x.op, d, a | b
    if x.op in _WORD and len(args) == 3 and all(re.fullmatch(r"v\d+", a) for a in args):
        d, a, b = map(mask, args)
        if a != b:
            return "word", d, a | b
    return None


@lru_cache(maxsize=16384)
def _operand_facts(x):
    """Decode immutable ISA only. ABI, concrete source and CFG are rechecked."""
    from .depctr import mask

    mem = _MEM.fullmatch(x.op)
    # Scalar timestamp replies cannot create a VGPR definition. Keep
    # depctr's conservative full-vector use and reject other messages.
    realtime = re.fullmatch(
        r"s_sendmsg_rtn_b64\s+s\[\d+:\d+\],\s*(?:0x83|sendmsg\(MSG_RTN_GET_REALTIME\))",
        x.text)
    require((mem or realtime or instruction_prefetch(x) or x.op in _VECTOR or x.op in _SCALAR)
            and not re.search(r"\b(?:tfe|gds|lds)\b", x.text, re.I)
            and ("exec" not in x.text.lower() or
                 re.fullmatch(r"s_mov_b32\s+s\d+,\s*exec_lo", x.text))
            and not any(re.fullmatch(r"s\d+", r) and int(r[1:]) >= 106
                        for r in registers(x.text)), "WAR unsupported effect: " + x.text)
    if x.op in VALU or x.op == "v_mbcnt_lo_u32_b32":
        dst = x.text.split(None, 1)[1].split(",")[0].strip()
        require(re.fullmatch(r"v\d+", dst), "WAR vector destination")
    if mem and mem[2] == "load":
        dst = x.text.split(None, 1)[1].split(",")[0].strip()
        require(re.fullmatch(r"v(?:\d+|\[\d+:\d+\])", dst)
                and mask(dst).bit_count() == int(mem[3]) // 32, "WAR load width")
    if x.op in MATRIX or x.op in _WORD:
        return _decode(x)
    return None


def _check(p, linked):
    from .frontend import _expand_program

    require(p == _expand_program(p.source), "WAR requires concrete assembly")
    _abi(p, linked)
    code = p.code
    require(code[-1].op == "s_endpgm", "WAR requires whole kernel")
    decoded = {}
    for i, x in enumerate(code):
        if i == 0:
            continue
        item = _operand_facts(x)
        if item:
            decoded[i] = item
    return decoded


def _bounds(code, succ, effects):
    # Track worst-case VALU count and potentially late memory definitions.
    # No progress assumed. Once unbounded, restart only at a full drain.
    bounds = [-1] * len(code)
    loads = [0] * len(code)
    bounds[0] = 0
    todo = deque([0])
    while todo:
        i = todo.popleft()
        x = code[i]
        _, use, limit, _ = effects[i]
        n = min(32, bounds[i] + int(x.op.startswith("v_")))
        if not limit or (limit < 15 and n < 32):
            n = min(n, limit)
        pending = loads[i]
        if use >> 256:
            pending |= (use >> 256) << (0 if x.op.startswith("ds_") else 256)
        elif x.op == "s_waitcnt":
            limits = wait_limits(x)
            if limits.get("lgkm") == 0:
                pending &= _ALL << 256
            if limits.get("vm") == 0:
                pending &= _ALL
        for j in succ[i]:
            if bounds[j] < n or pending & ~loads[j]:
                bounds[j] = max(bounds[j], n)
                loads[j] |= pending
                todo.append(j)
    return bounds, [m | (m >> 256) for m in loads]


def _ids(bits):
    return [i for i in range(bits.bit_length()) if bits & (1 << i)]


def _examples(wait, succ, effects):
    """After the proof, retain one nearest example per overwritten word.

    All possible writers are checked globally. A source already released at
    the wait stays released regardless of which downstream load writes it.
    """
    todo = deque(succ[wait])
    visited = set()
    found = {}
    covered = 0
    while todo:
        i = todo.popleft()
        if i in visited:
            continue
        visited.add(i)
        _, use, limit, _ = effects[i]
        if not limit:
            continue
        bits = (use >> 256) & ~covered
        if bits:
            found[i] = bits
            covered |= bits
        todo.extend(succ[i])
    return found


def independent(code, u, v, decoded):
    """Only WAR. Do not infer the execution or completion of other pipes."""
    from gpu_sim.retirement import source_before_completion

    a, b = decoded[u], decoded[v]
    return (
        u != v
        and source_before_completion(code[u].op, code[v].op)
        and not (a[1] & (a[2] | b[1] | b[2]))
        and not (b[1] & (b[2] | a[2]))
    )


def _reader(u, decoded, succ, effects, bounds, examples, code):
    kind, dest, sources = decoded[u]
    sources &= ~dest
    # Keep witness state local to each path. -1 = original D, -2 = D
    # redefined without a complete witness. A certified wait cuts this path.
    todo = [(j, -1) for j in succ[u]]
    visited = set()
    certified = set()
    while todo and sources:
        i, v = state = todo.pop()
        if state in visited:
            continue
        visited.add(state)
        add, use, limit, _ = effects[i]
        if limit == 0:
            continue
        # A conflict on *any* still-unprotected path forbids this release.
        sources &= ~(use >> 256)
        if v == -1:
            item = decoded.get(i)
            if item and item[0] == kind and (
                item[1] == dest if kind != "word" else item[2] & dest
            ):
                v = i
            elif item and independent(code, u, i, decoded):
                v = i
            elif (add | (use >> 256)) & dest:
                v = -2
        elif v >= 0 and limit == 1 and bounds[i] < 32:
            certified.add((v, i))
            continue
        todo.extend((j, v) for j in succ[i])
    released = 0
    witnesses = []
    for v, wait in sorted(certified):
        if wait not in examples:
            examples[wait] = _examples(wait, succ, effects)
        for i, bits in examples[wait].items():
            if bits & sources:
                released |= bits & sources
                key = "successor" if independent(code, u, v, decoded) else "consumer"
                witnesses.append({key: v, "wait": wait, "overwrite": i, "sources": _ids(bits & sources)})
    return released, witnesses


def prove(p, succ, effects, linked):
    """Return a reduced WAR mask only after checking all paths for each U."""
    from .depctr import _walk

    decoded = _check(p, linked)
    bounds, late = _bounds(p.code, succ, effects)
    reduced = effects.copy()
    report = []
    examples = {}
    for u, (_, dest, _) in decoded.items():
        if bounds[u] < 0 or dest & late[u]:
            continue
        bits, witnesses = _reader(u, decoded, succ, effects, bounds, examples, p.code)
        if bits:
            add, use, limit, ordered = effects[u]
            reduced[u] = add & ~(bits << 256), use, limit, ordered
            report.append(dict(reader=u, sources=_ids(bits), witnesses=witnesses))
    _walk(p.code, range(len(p.code)), succ, reduced)
    return report
