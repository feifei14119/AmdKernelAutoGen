"""Fail closed for relaxed wave scheduling. Analyse all reachable CFG edges."""

from collections import deque
from functools import lru_cache
import re
from gpu_sim.depctr import mode, vdst, MODE2, DRAIN
from gpu_sim.retirement import guaranteed_domain
from .core import require
from .isa import registers
from .analysis import cfg


def validate(program, order=None, *, mandatory=False, _linked=None):
    code = program.code
    if not code[0].op.startswith("s_setreg"):
        require(
            not mandatory and not any(x.op.startswith("s_setreg") for x in code),
            "missing entry SCHED_MODE=2 or late register write",
        )
        return
    require(mode(code[0].text) == 2, "entry must select SCHED_MODE=2")
    if order is not None:
        order = list(order)
        if order != list(range(len(code))):
            require(sorted(order) == list(range(len(code))), "invalid Mode 2 permutation")
            _analyse(program, order)
            return
    war_proof(program, _linked=_linked)


def war_proof(program, *, _linked=None):
    """Revalidate concrete Mode 2 code. Never called on virtual wait edits."""
    code = program.code
    require(mode(code[0].text) == 2, "WAR requires Mode 2")
    ids = range(len(code))
    succ, _ = cfg(program)
    effects = _effects(code, ids)
    try:
        _walk(code, ids, succ, effects)
    except ValueError as original:
        if not any(limit == 1 for _, _, limit, _ in effects):
            raise
        from .causal_war import prove

        try:
            return prove(program, succ, effects, _linked)
        except ValueError as reason:
            raise original from reason
    return []


def _analyse(program, order, repair=False, *, extra_drains=()):
    code = program.code
    succ, _ = cfg(program)
    if order is None:
        order = range(len(code))
    effects = _effects(code, order)
    return _walk(code, order, succ, effects, repair, extra_drains)


def _effects(code, order):
    effects = []
    uniform = not any("exec" in x.text or "cmpx" in x.op for x in code)
    for i, j in enumerate(order):
        x = code[j]
        op = x.op
        if op.startswith(
            ("s_setreg", "s_set_inst_prefetch_distance", "s_branch", "s_cbranch", "s_endpgm", "s_waitcnt_depctr")
        ):
            require(i == j, "moved control or DEPCTR")
        if op.startswith("s_setreg"):
            require(i == 0, "SCHED_MODE rewrite")
        effects.append(_effect(op, x.text, uniform))
    return effects


@lru_cache(maxsize=16384)
def _effect(op, text, uniform):
    """Cache immutable ISA semantics only. Path and position checks stay local."""
    if op.startswith(
        (
            "s_setpc",
            "s_swappc",
            "s_call",
            "s_rfe",
            "s_trap",
            "lds_",
            "v_interp",
            "v_movrel",
            "v_swap",
            "v_dual",
        )
    ):
        raise ValueError("unsupported Mode 2 effect: " + text)
    add = use = 0
    if op == "v_nop":
        pass
    elif op.startswith("v_"):
        dst = text.split(None, 1)[1].split(",")[0]
        add = mask(dst)
        # Mode 2 also exposes late VALU reads. Keep source lifetimes
        # until retirement, including all WMMA operands and backedges.
        add |= mask(text) << 256
    elif op.startswith(
        (
            "ds_",
            "global_",
            "flat_",
            "scratch_",
            "buffer_",
            "tbuffer_",
            "image_",
            "exp",
        )
    ):
        # Read operands and returning destinations (RAW and WAW).
        use = mask(text)
        if not ("_store" in op or "_write" in op or op.startswith("exp")):
            use |= mask(text.split(",")[0]) << 256
    elif op.startswith("s_sendmsg_rtn"):
        use = (1 << 256) - 1
    elif not op.startswith("s_"):
        raise ValueError("unsupported Mode 2 instruction: " + text)
    limit = vdst(text) if op == "s_waitcnt_depctr" else 15
    ordered = uniform and add and guaranteed_domain(op) == "trans32"
    return add, use, limit, ordered


def _walk(code, order, succ, effects, repair=False, extra_drains=()):
    missing = set()
    # Low 512 bits: unordered effects. TRANS32 ages 0..14 use the next
    # 15 slots, saturating at 14. Union at joins keeps every possible age.
    # If a producer is pending, all its younger FIFO successors must be too.
    slot = (1 << 512) - 1
    saturated = slot << (15 * 512)
    incoming = [-1] * len(code)
    incoming[0] = 0
    todo = deque([0])
    while todo:
        i = todo.popleft()
        add, use, limit, ordered = effects[i]
        pending = 0 if i in extra_drains else incoming[i]
        bad = pending & use
        if use and pending > slot:
            high = pending >> 512
            while high and not bad:
                bad = high & use
                high >>= 512
        if bad and repair:
            missing.add(i)
        elif bad:
            raise ValueError(
                f"Mode 2 needs depctr_va_vdst(0) before #{i} {code[order[i]].text} (v{((bad & -bad).bit_length() - 1) % 256})"
            )
        if not limit or i in missing:
            pending = 0
        elif limit < 15:
            pending &= (1 << ((limit + 1) * 512)) - 1
        elif ordered:
            pending = (pending & (slot | saturated)) | (
                ((pending & ~(slot | saturated)) | add) << 512
            )
        else:
            pending |= add
        for j in succ[i]:
            if incoming[j] < 0 or pending & ~incoming[j]:
                incoming[j] = max(0, incoming[j]) | pending
                todo.append(j)

    return missing


def wait_trials(program):
    """Reuse invariant effects in a local, branch-preserving wait search.

    This is a prefilter only. Every retained candidate is parsed and
    checked again from source. No state from previous trials is carried.
    """
    validate(program, mandatory=True)
    code = program.code
    succ, _ = cfg(program)
    ids = list(range(len(code)))
    base = _effects(code, ids)
    fixed = [i for i, x in enumerate(code) if x.op.startswith(
        ("s_setreg", "s_set_inst_prefetch_distance", "s_branch", "s_cbranch", "s_setpc", "s_endpgm"))]

    def legal(order, fixes):
        if len(order) != len(ids) or any(order[i] != i for i in fixed):
            return False
        if sorted(order) != ids:
            return False
        try:
            effects = base.copy()
            for i, text in fixes.items():
                require(code[i].text == DRAIN, "non-wait edit")
                limit = vdst(text)
                require(text == DRAIN.replace("(0)", f"({limit})"), "unexpected wait text")
                effects[i] = (0, 0, limit, False)
            _walk(code, order, succ, [effects[i] for i in order])
        except ValueError:
            return False
        return True

    # Without any ordered producers every positive threshold leaves the
    # entire low slot live. No threshold search can distinguish 1..14.
    legal.has_ordered = any(effect[-1] for effect in base)
    return legal


@lru_cache(maxsize=8192)
def mask(text):
    return sum(1 << int(r[1:]) for r in registers(text) if re.fullmatch(r"v\d+", r))


def protect(source):
    """Place waits at the head of pure memory macros, then prove the emitted CFG."""
    from .frontend import parse

    require(source.count(MODE2) == 1, "expected one Mode 2 setter")
    # Intermediate, never emitted. Leave line numbers and macro instances intact.
    p = parse(source.replace(MODE2, "s_nop 0"))
    missing = _analyse(p, None, True)
    sites = set()
    for i in missing:
        x = p.code[i]
        line = x.line
        for k, frame in enumerate(x.stack):
            if frame.startswith("."):
                continue
            group = [y for y in p.code if y.stack[: k + 1] == x.stack[: k + 1]]
            if all(
                y.op.startswith(("ds_", "global_", "flat_", "buffer_")) for y in group
            ):
                line = int(frame.split("@")[1].split("#")[0])
                break
        sites.add(line)
    lines = source.splitlines(keepends=True)
    for line in sorted(sites, reverse=True):
        lines.insert(line - 1, "    " + DRAIN + "\n")
    result = "".join(lines)
    validate(parse(result), mandatory=True)
    return result


def binary(dump, symbol, *, metadata=None):
    """Audit linked ISA independently of macro and source line information."""
    from .frontend import parse

    source = linked_source(dump, symbol, entry_mode=2)
    parsed = parse(source, _linked=(metadata, symbol))
    validate(parsed, mandatory=True, _linked=(metadata, symbol))


def linked_source(dump, symbol, *, entry_mode):
    """Recover linked instructions and branch targets for a separate CFG audit."""
    require(entry_mode in (0, 2), "unsupported SCHED_MODE")
    header = re.search(r"(?m)^([\da-fA-F]+) <" + re.escape(symbol) + r">:\s*$", dump)
    require(header, "missing kernel symbol")
    pc = int(header[1], 16)
    rows = []
    targets = set()
    for line in dump[header.end() :].splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(
            r"\s*(.+?)\s*//\s*([0-9A-Fa-f]+):\s*([0-9A-Fa-f ]+)(?:<.*>)?\s*", line
        )
        require(m and int(m[2], 16) == pc, "unmapped instruction " + line)
        words = m[3].split()
        if not rows:
            require(words == ["B980081A", f"{entry_mode:08X}"], f"binary missing SCHED_MODE={entry_mode}")
        text = m[1]
        if text.startswith("s_waitcnt_depctr"):
            level = vdst(text)
            operand = text.split(None, 1)[1].strip()
            imm = (level << 12) | 0xF9F if operand.startswith("depctr_") else int(operand, 0)
            require(len(words) == 1 and len(words[0]) == 8
                    and int(words[0], 16) == (0xBF880000 | imm), "DEPCTR machine code drift")
        if text.startswith(("s_branch", "s_cbranch")):
            offset = int(words[0][-4:], 16)
            dst = pc + 4 + 4 * ((offset ^ 32768) - 32768)
            targets.add(f".Lpc{dst}:")
            text = text.split()[0] + f" .Lpc{dst}"
        rows.extend([f".Lpc{pc}:", text])
        pc += 4 * len(words)
        if text == "s_endpgm":
            break
    require(rows and rows[-1] == "s_endpgm", "missing kernel end")
    return "\n".join(x for x in rows if not x.endswith(":") or x in targets)
