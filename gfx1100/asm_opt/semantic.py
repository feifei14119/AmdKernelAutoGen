"""Operator-neutral, relocatable ISA identities and checked cyclic regions."""

from .core import digest, require
from .depctr import validate

SCHEMA = "gfx1100.semantic.v1"


def target(p, x):
    if x.op.startswith(("s_branch", "s_cbranch")):
        return p.labels[x.text.split()[-1]]
    return None


def identity(p, x):
    dst = target(p, x)
    return [x.op, dst] if dst is not None else x.text


def cyclic_region(p, work):
    """Locate a single natural loop containing work. Other CFGs need explicit regions."""
    candidates = [
        (dst, x.id + 1)
        for x in p.code
        if (dst := target(p, x)) is not None
        and dst <= x.id
        and any(work(y) for y in p.code[dst : x.id + 1])
    ]
    require(len(candidates) == 1, "ambiguous cyclic region")
    return candidates[0]


def contract(p, *, entry, design, steps, loops, operations, attributes):
    """Steps are half-open static intervals, loops are dynamic instruction paths.
    Logical operation labels need not be contiguous. Physical versions are
    local to a basic block. The ISA dependency engine owns CFG live-ins.
    """
    validate(p, list(range(len(p.code))))
    require(p.code[0].dep_mode == 2 and steps and loops, "missing Mode 2 or region")
    first, stop = steps[0][0], steps[-1][1]
    require(0 <= first < stop <= len(p.code), "invalid region")
    phases = {}
    cursor = first
    for phase, (lo, hi) in enumerate(steps):
        require(cursor == lo < hi, "discontinuous phase")
        phases.update(dict.fromkeys(range(lo, hi), phase))
        cursor = hi
    covered = set()
    for path in loops:
        ids = path["positions"]
        require(
            ids
            and ids[0] == first
            and len(ids) == len(set(ids))
            and set(ids) <= phases.keys(),
            "invalid cyclic path",
        )
        for a, b in zip(ids, ids[1:] + ids[:1]):
            x = p.code[a]
            require(
                b == target(p, x)
                or (x.op not in ("s_branch", "s_endpgm") and b == a + 1),
                "broken CFG edge",
            )
        covered.update(ids)
    require(set(operations) <= set(range(len(p.code))), "unknown operation ID")
    leaders = {target(p, x) for x in p.code}
    defs = {}
    rows = []
    for i, x in enumerate(p.code):
        if i in leaders or i and target(p, p.code[i - 1]) is not None:
            defs.clear()
        uses = {reg: defs.get(reg) for reg in x.reads}
        row = dict(
            id=i,
            isa=identity(p, x),
            reads=uses,
            writes=list(x.writes),
            memory=x.memory,
            phase=phases.get(i),
            operation=operations.get(i),
        )
        rows.append(row)
        defs.update(dict.fromkeys(x.writes, i))
    return dict(
        schema=SCHEMA,
        entry=entry,
        architecture="gfx1100",
        mode=2,
        design=design,
        regions=dict(
            prologue=[0, first], coreloop=[first, stop], epilogue=[stop, len(rows)]
        ),
        steps=steps,
        loops=loops,
        instructions=rows,
        attributes=attributes,
        isa_sha256=digest([r["isa"] for r in rows]),
    )


def verify(p, doc, *, entry, design):
    rows = doc["instructions"]
    expected = contract(
        p,
        entry=entry,
        design=design,
        steps=doc["steps"],
        loops=doc["loops"],
        operations={
            r["id"]: r["operation"] for r in rows if r["operation"] is not None
        },
        attributes=doc["attributes"],
    )
    require(digest(expected) == digest(doc), "semantic ISA or binding drift")


def lineage(order, size, inserted=()):
    """Map child positions to stable parent IDs. Synthetic instructions have no parent."""
    require(sorted(order) == list(range(size)), "lost or duplicated parent ID")
    ids = list(order)
    for pos in sorted(inserted):
        require(0 <= pos <= len(ids), "invalid insertion")
        ids.insert(pos, None)
    return ids
