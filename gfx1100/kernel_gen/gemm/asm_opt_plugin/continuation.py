"""Translate mandatory edges from a proven GEMM parent to its concrete PCs."""

from dataclasses import replace
from functools import lru_cache
from asm_opt.core import require
from .generations import WaitGuard, fifo_constraints
from .anchors import DrainGuard
from .address import AddressGuard
from .fragments import CounterGuard, LDSGuard, store_load


@lru_cache(maxsize=16384, typed=True)
def _relocate(edge, src, dst):
    """Only intern frozen edges. Inversions and FIFO guards are checked afresh."""
    return replace(edge, src=src, dst=dst)


def project(parent, frame, allowed, scopes, loops, base_loops, edges):
    checked = frame.verify(parent, loops, base_loops, scopes)
    require(checked is not None, "terminal frame cannot be reused")
    ids, scopes = checked
    lifted = {i for i, j in enumerate(frame.owner) if j in allowed}
    required = []
    for e in edges:
        a, b = ids[e.src], ids[e.dst]
        if not e.distance and a > b:
            # Only an already re-proven conservative edge can be inverted.
            # Freeze its new orientation. Never assume it can be undone.
            require(
                e.origin == "gemm"
                and e.kind == "Semantic"
                and (
                    type(e) in (WaitGuard, DrainGuard, AddressGuard)
                    or (type(e) is LDSGuard and store_load(parent.code[a], parent.code[b]))
                    or (
                        type(e) is CounterGuard
                        and "s_waitcnt" in (parent.code[a].op, parent.code[b].op)
                    )
                ),
                "inverted mandatory edge",
            )
            a, b = b, a
        required.append(e if a == e.src and b == e.dst else _relocate(e, a, b))
    return lifted, scopes, tuple(fifo_constraints(parent, required))
