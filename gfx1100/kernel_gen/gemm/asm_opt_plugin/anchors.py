"""Bind local VA guard motion to certified parent coordinates."""

from asm_opt.core import Edge, digest, require
from asm_opt.depctr import DRAIN
from asm_opt.micro import anchors

from .address import AddressGuard, guard
from .generations import fifo_constraints


class DrainGuard(Edge):
    """Generated conservative VA guard. A plain Edge is always required."""

    __slots__ = ()


def full(x):
    return x.dep_mode == 2 and x.text == DRAIN


def constraints(p, edges, *, fifo=False):
    for e in fifo_constraints(p, edges) if fifo else edges:
        if (
            e.origin == "gemm"
            and e.kind == "Semantic"
            and not e.distance
            and e.src < e.dst
        ):
            x, y = p.code[e.src], p.code[e.dst]
            if (full(x) or full(y)) and (
                type(e) is DrainGuard or type(e) is AddressGuard and guard(x, y)
            ):
                continue
        yield e


def replay(parent, child, proof, extra, allowed, scopes, *, loops):
    edit = proof["depctr"]
    order = edit["merged_order"]
    require(
        edit.get("anchors") is True
        and not {"clauses", "layer", "address"}.intersection(proof),
        "unexpected anchor edit",
    )
    require(
        len(order) == len(parent.code)
        and all(type(i) is int for i in order)
        and set(order) == set(range(len(order))),
        "invalid anchor permutation",
    )
    moved = {j for i, j in enumerate(order) if i != j} | set(proof.get("guards", []))
    for run in proof.get("allocation", {}).get("batch", ()):
        moved.update(run["sites"])
    require(moved <= allowed, "anchor escaped core")
    for scope in scopes:
        require({order[i] for i in scope} == set(scope), "anchor escaped step")
        moved.difference_update(scope)
    require(not moved, "anchor outside step")
    required = tuple(constraints(parent, extra, fifo=edit.get("fifo", False)))
    expected = anchors.replay(
        parent, loops, proof, allowed=allowed, scopes=scopes, extra=required
    )
    require(
        expected.source == child.source and expected.code == child.code,
        "anchor replay drift",
    )
    return digest([edit, proof.get("guards", []), child.source])
