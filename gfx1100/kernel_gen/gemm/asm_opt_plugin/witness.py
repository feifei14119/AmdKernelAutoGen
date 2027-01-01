"""Bind a proven partial VA edit to the operator's exact timed scopes."""

from asm_opt.bursts import remap_loops
from asm_opt.core import digest, require
from asm_opt.micro import witness
from . import terminal


def window(mapped, parent, allowed, loops, *, layers=()):
    # Parent positions come from the proven wait layers, never from the
    # child's shifted PCs. Reject missing and out-of-scope coordinates.
    shift = len(parent.code) - len(mapped.p.code)
    require(shift == sum(len(g) for g in layers), "missing guard projection")
    paths = mapped.loops
    for guards in layers:
        paths = remap_loops(paths, dict(guards=guards))
    require(loops == paths, "witness loop drift")
    _, end, _ = terminal.domain(mapped, parent)
    body = set().union(*(set(loop["positions"]) for loop in loops))
    require(body and end and mapped.steady.start <= min(body) and max(body) < mapped.steady.stop + shift
            <= min(end), "non-terminal placement")
    return (set(allowed) & body) | end


def certify(mapped, parent, child, allowed, loops, edit, *, layers=()):
    active = window(mapped, parent, allowed, loops, layers=layers)
    q, proof = witness.replay(parent, active, edit["changed"], edit["inserted"])
    require(
        q.source == child.source and q.code == child.code and proof == edit,
        "witness replay drift",
    )
    starts = edit["inserted"]
    steady = [i for i in starts if i < mapped.steady.stop + len(parent.code) - len(mapped.p.code)]
    paths = remap_loops(loops, dict(guards=steady))
    # Keep the evidence for the unrolled final path separate. Only the
    # repeated prefix contributes to cyclic simulation.
    return paths, digest([q.source, edit, paths])
