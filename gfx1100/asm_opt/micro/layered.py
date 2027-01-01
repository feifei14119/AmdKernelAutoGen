"""Bounded post-schedule wait proposals on a *certified* parent, with fresh IDs."""

from collections import deque
from ..core import digest, require
from ..bursts import remap_loops, expanded_order
from . import ladder, lgkm, vmcnt


def variants(parent, loops, limit=8, *, previous=None):
    """On a wait parent, vary the other queue only. Every edit has its own proof."""
    require(previous in (None, "vm", "lgkm"), "unknown parent counter")
    loops = tuple(loops)
    # Alternate policies and counters. Re-derive every site on the changed
    # program. No proof is reused across transformations.
    streams = deque(
        proposals for counter, proposals in (
            ("vm", ladder.variants(parent, loops, counter="vm")),
            ("lgkm", ladder.variants(parent, loops, counter="lgkm")),
            ("lgkm", lgkm.split_variants(parent, loops)),
            ("vm", vmcnt.split_variants(parent, loops)),
            ("lgkm", lgkm.variants(parent, loops)),
            ("vm", vmcnt.variants(parent, loops)),
        ) if counter != previous
    )
    seen = set()
    while streams and len(seen) < limit:
        stream = streams.popleft()
        proposal = next(stream, None)
        if not proposal:
            continue
        streams.append(stream)
        name, child, proof = proposal
        key = digest(child.source)
        if key in seen:
            continue
        seen.add(key)
        yield name, child, proof, remap_loops(loops, proof)


def mapping(parent, proof):
    return expanded_order(
        list(range(len(parent.code))), [dict(start=i) for i in proof.get("guards", [])]
    )


def check_binary(control, built, proof):
    """The intermediate was verified against its own parent before re-indexing."""
    positions = list(range(len(control["pcs"])))
    normalized = dict(
        control, pcs=[dict(row, id=i) for i, row in enumerate(control["pcs"])]
    )
    policies = [
        p
        for k, p in (("lgkm", lgkm), ("vmcnt", vmcnt), ("ladder", ladder))
        if k in proof
    ]
    require(len(policies) == 1, "ambiguous wait layer")
    policies[0].check_binary(normalized, built, proof, positions)
