"""Re-prove only generated ordinary wait dependencies inside an ASM step."""

from asm_opt.core import digest, require
from asm_opt.micro import duplex

from .anchors import DrainGuard
from .fragments import CounterGuard
from .generations import WaitGuard


def constraints(parent, edges):
    for e in edges:
        if (
            type(e) in (CounterGuard, WaitGuard, DrainGuard)
            and e.kind == "Semantic"
            and e.origin == "gemm"
            and not e.distance
            and e.src < e.dst
            and "s_waitcnt" in (parent.code[e.src].op, parent.code[e.dst].op)
        ):
            continue
        yield e


def replay(parent, child, proof, extra, allowed, scopes, *, loops):
    # Scope membership and inactive instructions cover *edits* too, even
    # if an original token stays put and only its fields change.
    order = proof["duplex"]["order"]
    require(len(order) == len(parent.code), "duplex length drift")
    touched = {i for i, j in enumerate(order) if i != j}
    touched.update(i for i, _, _ in proof["duplex"]["edits"])
    require(touched <= allowed, "duplex escaped core")
    for scope in scopes:
        require({order[i] for i in scope} == set(scope), "duplex escaped step")
        touched.difference_update(scope)
    require(not touched, "duplex outside step")
    expected = duplex.replay(
        parent,
        loops,
        proof,
        allowed=allowed,
        scopes=scopes,
        extra=tuple(constraints(parent, extra)),
    )
    require(expected == child, "duplex replay drift")
    return digest([proof, child.source])
