"""Synchronized memory ordering and conservative inversion proofs."""

from asm_opt.core import Edge, require
from asm_opt.isa import resource
from asm_opt.micro.streams import independent, stream_order
from asm_opt.micro.sync import prove_crossing
from asm_opt.micro.refill import transparent
from asm_opt.micro.proof import prove_read_pair
from .generations import RELEASE_GUARD, WaitGuard, release_pair, vector
from .address import AddressGuard, guard
from .anchors import DrainGuard, full


class LDSGuard(Edge):
    """Conservative order on a prior DS store and a later DS load."""

    __slots__ = ()


def store_load(x, y):
    from asm_opt.micro.streams import stream

    return x.memory == "ds:W" and y.memory == "ds:R" and stream(x) == stream(y) == "lgkm"


def restrict_lds(p, edges, disjoint):
    """Only a proven disjoint pair can lose its generated memory guard."""
    for e in edges:
        if (
            type(e) is LDSGuard and e.origin == "gemm" and e.kind == "Semantic"
            and not e.distance and e.src < e.dst and (e.src, e.dst) in disjoint
            and store_load(p.code[e.src], p.code[e.dst])
        ):
            continue
        yield e


class CounterGuard(Edge):
    """Generated dependency on an ordinary wait. A plain Edge stays mandatory."""

    __slots__ = ()


def epoch_edges(code, ids):
    """Project the independent replay contract into the proposal DAG.

    Preserve request order and pin each instruction between its adjacent
    synchronization boundaries. Linear edge count, no scheduling preferences.
    """
    latest = None
    request = None
    inside = []
    for i in ids:
        x = code[i]
        if latest is not None:
            yield Edge(latest, i, "Semantic", "after synchronization", origin="gemm")
        if x.kind in ("wait", "barrier") or x.op.startswith(("s_branch", "s_cbranch")):
            for j in inside:
                yield Edge(j, i, "Semantic", "before synchronization", origin="gemm")
            inside.clear()
            latest = i
            request = None
        else:
            inside.append(i)
            if x.memory:
                if request is not None:
                    yield Edge(
                        request,
                        i,
                        "Semantic",
                        "asynchronous request order",
                        origin="gemm",
                    )
                request = i


def crossing(program, graph, earlier, later):
    """Authorize a single reversal, without reference to a schedule score."""
    a, b = program.code[earlier], program.code[later]
    if a.memory and b.memory:
        if not independent(a, b):
            prove_read_pair(program, graph, earlier, later)
    else:
        fence, op = (a, b) if a.kind in ("wait", "barrier") else (b, a)
        prove_crossing(program, graph, fence, op)


def guarded_pairs(program, ids):
    code = program.code
    opaque = {i for i in ids if not resource(code[i])}
    for n, i in enumerate(ids):
        for j in ids[n + 1 :]:
            a, b = code[i], code[j]
            if (
                a.memory and (b.memory or j in opaque)
                or b.memory and i in opaque
                or a.kind in ("wait", "barrier")
                or b.kind in ("wait", "barrier")
            ):
                yield i, j


def guarded_edges(program, graph, ids, *, refill=False):
    for i, j in guarded_pairs(program, ids):
        if refill and transparent(program.code[j], program.code[i]):
            continue
        try:
            crossing(program, graph, i, j)
        except ValueError as exc:
            reason = RELEASE_GUARD if release_pair(program.code[i], program.code[j]) else str(exc)
            # Preserve provenance separately from diagnostic text. Another
            # semantic edge on this exact pair must survive a FIFO re-proof.
            edge = (WaitGuard if program.code[i].op in ("s_waitcnt", "s_barrier")
                    and vector(program.code[j]) else Edge)
            if guard(program.code[i], program.code[j]):
                edge = AddressGuard
            elif full(program.code[i]) or full(program.code[j]):
                edge = DrainGuard
            elif edge is Edge and "s_waitcnt" in (program.code[i].op, program.code[j].op):
                edge = CounterGuard
            elif edge is Edge and store_load(program.code[i], program.code[j]):
                edge = LDSGuard
            yield edge(i, j, "Semantic", reason, origin="gemm")


def replay_epochs(program, graph, ids, seq, *, refill=False):
    require(sorted(seq) == list(ids), "instruction set drift")
    stream_order(program.code, ids, seq)
    pos = {j: i for i, j in enumerate(seq)}
    for start in graph["blocks"]:
        if ids[0] < start <= ids[-1]:
            cut = start - ids[0]
            require(set(ids[:cut]) == set(seq[:cut]), "control boundary")
    for i, j in guarded_pairs(program, ids):
        if pos[i] > pos[j]:
            if refill and transparent(program.code[j], program.code[i]):
                continue
            crossing(program, graph, i, j)
