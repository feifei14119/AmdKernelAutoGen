"""Release only typed conservative guard edges for fixed non-VA streams."""

from asm_opt.micro.va_window import guard

from .address import AddressGuard
from .anchors import DrainGuard


def constraints(p, edges):
    for e in edges:
        if (
            e.origin == "gemm"
            and e.kind == "Semantic"
            and not e.distance
            and e.src < e.dst
            and type(e) in (DrainGuard, AddressGuard)
            and (guard(p.code[e.src]) or guard(p.code[e.dst]))
        ):
            continue
        yield e
