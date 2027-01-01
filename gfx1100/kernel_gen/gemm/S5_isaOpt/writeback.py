"""Version the address DAG of an exclusive, terminal global store stream.

The caller certifies that the original flat program is verified and owns
disjoint output bytes. Preserve request order, data, addressing expressions,
ABI and all instructions before the first store. No knowledge of the tiling,
the register assignment or the computation producing the values is required.
"""
from dataclasses import dataclass, replace
import re

from asm_opt.analysis import cfg, register_edges, requests
from asm_opt.core import digest, require
from asm_opt.depctr import validate
from asm_opt.frontend import Program, parse
from asm_opt.isa import registers, resource
from gpu_sim.depctr import DRAIN, wait_limit


_VGPR = re.compile(r"\bv[0-9]+\b")
_STORE = re.compile(
    r"global_store_b(?:32|64|96|128)\s+(v\d+),\s*"
    r"(v(?:\d+|\[\d+:\d+\])),\s*s\[\d+:\d+\](?:\s+offset:-?\d+)?"
)
_VS = re.compile(r"s_waitcnt_vscnt\s+null,\s*(?:0|0x0+)")


def _address(x):
    """Only a single whole VGPR offset is renameable. Preserve wide payloads."""
    m = _STORE.fullmatch(x.text)
    require(m and x.memory == "global:W" and m[1] not in registers(m[2]),
            "unsupported store operands")
    return m[1]


def _scalar_vector_op(x):
    return (resource(x) == "vector" and len(x.writes) == 1
            and _VGPR.fullmatch(x.writes[0])
            and "[" not in x.text and "." not in x.text)


@dataclass
class Region:
    program: Program
    start: int
    stores: list
    scratch: list
    reserved: list
    edges: list
    drains: int


def _region(source, reserved):
    reserved = tuple(reserved)
    p = parse(source)
    validate(p, mandatory=True)
    code = p.code
    require(all(not x.stack and "exec" not in x.writes and "exec" not in x.text
                for x in code), "non-flat or masked execution")
    require(not re.search(r"(?m)^\s*\.(?:macro|rept|irp|set|if)\b", source),
            "source-level expansion not supported")
    require(code[-1].op == "s_endpgm" and _VS.fullmatch(code[-2].text), "missing final VS drain")
    stores = [x.id for x in code if x.memory == "global:W"]
    require(len(stores) > 1, "too few stores")
    start = stores[0]
    # No edge or directive may enter the region or bypass the release of
    # previous memory destinations. Never borrow an in-flight load register.
    succ, blocks = cfg(p)
    require(blocks[-2] < start, "store stream must end a single basic block")
    require(not any(x.op.startswith(("flat_", "buffer_", "tbuffer_", "scratch_", "image_",
                                     "exp", "global_atomic", "global_store", "s_store", "s_sendmsg"))
                    for x in code[:start]), "opaque memory effect")
    # Ask the common CFG analysis for the outstanding set on entry to
    # this request. Changing the reporting kind leaves its ISA effects intact.
    observed = list(code)
    observed[start] = replace(code[start], kind="wait")
    incoming = requests(observed, succ)[start]
    require(not incoming["possible"] and not incoming.get("opaque"), "unproved input release")
    valu_ready = False
    for x in code[blocks[-2]:start]:
        if x.op.startswith("v_"):
            valu_ready = False
        if x.op == "s_waitcnt_depctr":
            valu_ready = wait_limit(x.text) == 0
    require(valu_ready, "unproved VALU release")

    # Rebase onto the terminal basic block. Backward-slice the address
    # producers using the common RAW graph. Payload operands must be live-ins.
    body = [replace(x, id=i) for i, x in enumerate(code[start:-1])]
    succ = {i: [i + 1] if i + 1 < len(body) else [] for i in range(len(body))}
    edges = sorted(register_edges(body, succ), key=lambda e: (e.dst, e.src, e.kind, e.reason))
    raw = {(e.dst, e.reason): e.src for e in edges if e.kind == "RAW"}
    needed, arithmetic, used, pending = set(), set(), set(), set()
    drains = 0
    for x in body:
        used.update(x.reads + x.writes)
        if x.memory == "global:W":
            addr = _address(x)
            for reg in x.reads:
                if (x.id, reg) in raw:
                    require(reg == addr, "computed payload")
                    needed.add(raw[x.id, reg])
            pending.update(x.reads)
        elif _VS.fullmatch(x.text):
            pending.clear()
            drains += 1
        elif x.op == "s_waitcnt_depctr":
            require(wait_limit(x.text) == 0, "partial dependency wait")
        else:
            require(_scalar_vector_op(x) and not pending.intersection(x.writes),
                    "opaque operation or premature source reuse")
            arithmetic.add(x.id)
    for i in sorted(arithmetic, reverse=True):
        if i in needed:
            needed.update(raw[i, reg] for reg in body[i].reads if (i, reg) in raw)
    require(needed == arithmetic and drains > 1, "not a serialized address graph")
    require(all(_VGPR.fullmatch(v) for v in reserved), "invalid reservations")
    require(not set(reserved).intersection(reg for x in body for reg in x.writes),
            "reserved address destination")
    # Only borrow physically referenced VGPRs absent from *all* store
    # operands and address operations, never allocation slack or live-outs.
    prior = {v for x in code[:start] for v in x.reads + x.writes if _VGPR.fullmatch(v)}
    free = sorted(prior - used - set(reserved), key=lambda v: int(v[1:]))
    return Region(p, start, stores, free, sorted(set(reserved)), edges, drains)


def _rewrite(r, width):
    """Schedule pure address operations before a bounded batch of requests.

    Give a new version a dead VGPR if its old value is a queued store
    argument. Reclaim queued sources only after an actual VS drain.
    """
    versions, pending = {}, set()
    ops, stores, lines, batches = [], [], [], []
    renamed = []

    def flush():
        if ops:
            lines.extend(ops)
            lines.append(DRAIN)
        lines.extend(stores)
        batches.append(len(stores))
        lines.append(r.program.code[-2].text)
        pending.clear()
        ops.clear()
        stores.clear()

    for x in r.program.code[r.start:-2]:
        if x.kind == "wait":
            continue
        if len(stores) == width:
            flush()
        if x.memory:
            addr = _address(x)
            physical = versions.get(addr, addr)
            stores.append(x.text.replace(addr + ",", physical + ",", 1))
            pending.update((set(x.reads) - {addr}) | {physical})
        else:
            logical, = x.writes
            physical = versions.get(logical, logical)
            if physical in pending:
                busy = pending.union(versions.values())
                fresh = next((v for v in r.scratch if v not in busy), None)
                if fresh is None:
                    flush()
                else:
                    physical = fresh
            op, operands = x.text.split(None, 1)
            inputs = operands.partition(",")[2]
            inputs = _VGPR.sub(lambda m: versions.get(m[0], m[0]), inputs)
            ops.append(f"{op} {physical},{inputs}")
            versions[logical] = physical
            if physical != logical:
                renamed.append([x.id, logical, physical])
    flush()
    return lines, batches, renamed


def _signature(code):
    """Compare ordered store values via reaching definitions, not register names.

    Number each pure operation in its unchanged relative order. All input
    versions must agree in both programs, including WAR-sensitive addresses.
    """
    versions, ops, stores, pending = {}, [], [], set()
    for x in code:
        if _VS.fullmatch(x.text):
            pending.clear()
        elif x.op == "s_waitcnt_depctr":
            require(wait_limit(x.text) == 0, "invalid dependency drain")
        elif x.memory:
            addr = _address(x)
            stores.append((x.op, versions.get(addr, addr), x.text.partition(",")[2]))
            pending.update(x.reads)
        else:
            require(_scalar_vector_op(x) and not pending.intersection(x.writes),
                    "store source overwritten before completion")
            inputs = x.text.partition(",")[2]
            ops.append((x.text.split()[0], _VGPR.sub(lambda m: versions.get(m[0], m[0]), inputs)))
            versions[x.writes[0]] = f"#{len(ops)}"
    require(not pending, "unterminated stores")
    return ops, stores


def _candidate(r, width):
    require(type(width) is int and 1 < width <= len(r.stores), "invalid write batch")
    p, start = r.program, r.start
    lines, batches, renamed = _rewrite(r, width)
    require(len(batches) < r.drains, "no reduction in VS drains")
    source = p.source.splitlines(keepends=True)
    source[p.code[start].line - 1:p.code[-2].line] = ["    " + s + "\n" for s in lines]
    text = "".join(source)
    candidate = parse(text)
    validate(candidate, mandatory=True)
    require(candidate.code[:start] == p.code[:start]
            and candidate.code[-1].text == p.code[-1].text
            and _signature(p.code[start:-1]) == _signature(candidate.code[start:-1]),
            "writeback dataflow changed")
    first = next(i for i, (x, y) in enumerate(zip(p.code, candidate.code)) if x.text != y.text)
    proof = dict(schema="exclusive-store-dag/1", source_sha256=digest(p.source.encode()),
                 candidate_sha256=digest(text.encode()), start=start, first_changed=first,
                 reserved=r.reserved, width=width, batches=batches, renamed=renamed,
                 graph_sha256=digest(r.edges), stores=len(r.stores),
                 original_drains=r.drains, drains=len(batches))
    return text, proof


def candidates(source, *, reserved=(), limit=4, exclusive_output=False):
    """Return only legal variants. Absence of an ownership contract means no edit."""
    if exclusive_output is not True or limit <= 0:
        return []
    try:
        region = _region(source, reserved)
    except ValueError:
        return []
    variants, seen = [], set()
    width = len(region.stores)
    while width > 1 and len(variants) < limit:
        try:
            text, proof = _candidate(region, width)
        except ValueError:
            pass
        else:
            if proof["candidate_sha256"] not in seen:
                seen.add(proof["candidate_sha256"])
                variants.append((text, proof))
        width = (width + 1) // 2
    return variants


def replay(source, proof, *, exclusive_output=False):
    """Rebuild and reprove the schedule. Never trust cached liveness or moves."""
    require(exclusive_output is True and isinstance(proof, dict), "missing store contract")
    if proof.get("schema") == "terminal-stream/1":
        from asm_opt.terminal_store import replay as replay_stream
        return replay_stream(source, proof, exclusive_output=exclusive_output)
    reserved = proof.get("reserved")
    require(isinstance(reserved, list) and all(isinstance(v, str) for v in reserved),
            "bad reservations")
    text, expected = _candidate(_region(source, reserved), proof.get("width"))
    require(digest(proof) == digest(expected), "writeback proof mismatch")
    return text


def search(source, *, reserved=(), limit=4, exclusive_output=False, waves=1):
    """Schedule the terminal graph after freezing the verified core winner."""
    from S4_preSchedule.store import prepare
    from asm_opt.terminal_store import explore

    try:
        require(limit > 0, "empty hardware budget")
        stream, initial = prepare(source, reserved=reserved, exclusive_output=exclusive_output)
    except ValueError as exc:
        return [], dict(preschedule_sha256=digest(source.encode()), generated=0, selected=0,
                        pruned=0, serial_cycles=None, trials=[], reason=str(exc), waves=waves)
    return explore(stream, initial, waves=waves, limit=limit)
