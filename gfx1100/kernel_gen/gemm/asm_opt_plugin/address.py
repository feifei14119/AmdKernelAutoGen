"""Only a pre-certified identity parent may enter address versioning."""

from asm_opt.core import Edge, digest, require
from asm_opt.depctr import DRAIN
from asm_opt.micro import address
from asm_opt.micro.streams import stream

from .measure_core import STAMP_SGPRS as reserved_sgprs


class AddressGuard(Edge):
    """A conservative read guard, never an operator-supplied hard edge."""

    __slots__ = ()


def guard(x, y):
    return stream(x) == "vm" and (
        stream(y) == "vm" or address.scalar(y) or y.text == DRAIN
    )


def constraints(parent, extra):
    """Re-prove only typed read guards in the independent address verifier."""
    for e in extra:
        if (
            type(e) is AddressGuard
            and e.origin == "gemm"
            and e.kind == "Semantic"
            and not e.distance
            and e.src < e.dst
            and guard(parent.code[e.src], parent.code[e.dst])
        ):
            continue
        yield e


def replay(parent, child, proof, extra, allowed, scopes, *, loops):
    order = proof["address"]["order"]
    touched = {j for i, j in enumerate(order) if i != j}
    touched.update(i for r in proof["address"]["runs"] for i in r["sites"])
    require(touched <= allowed, "inactive address edit")
    for scope in scopes:
        require({order[i] for i in scope} == set(scope), "address escaped step")
        touched.difference_update(scope)
    require(not touched, "address outside step")
    edges = tuple(constraints(parent, extra))
    expected = address.prove(
        parent, loops, proof, allowed=allowed, scopes=scopes, extra=edges,
        reserved_sgprs=reserved_sgprs,
    )
    require(
        expected.source == child.source and expected.code == child.code,
        "address replay drift",
    )
    return digest([proof["address"], child.source])
