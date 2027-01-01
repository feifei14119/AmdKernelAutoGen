"""Recompute ordinary completion on the actual code of measured controls."""

from asm_opt import harness
from asm_opt.bursts import remap_loops
from asm_opt.core import digest, require
from asm_opt.micro import duplex, ladder, layered
from .bundles import mapping


def _context(space, order, source):
    require(
        space.cfg["wait_level"] >= 2 and "@" in source and "requeue+" not in source,
        "unsupported queue ancestor",
    )
    p, proof = space.prove(dict(family=source, order=order))
    require(source in space.controls, "unregistered queue ancestor")
    loops = space.controls[source][2]
    return p, proof, loops, mapping(space, p, order, proof, loops)


def _check(space, p, q, loops, kw, edit):
    if "duplex" in edit:
        return space.transforms.duplex.replay(
            p, q, edit, kw["extra"], kw["allowed"], kw["scopes"], loops=loops
        )
    entry = edit["ladder"]
    touched = {int(i) for i in [*entry["fixes"], *entry["inserts"]]}
    require(
        touched <= kw["allowed"] and touched <= set().union(*map(set, kw["scopes"])),
        "queue change outside owner",
    )
    require(ladder.replay(p, loops, edit) == q, "wait change drift")
    return digest([edit, q.source])


def variants(space, order, source):
    from asm_opt.micro.lineages import interleave

    p, base, loops, kw = _context(space, order, source)
    queues = [
        duplex.variants(
            p, loops, **dict(kw, extra=tuple(space.transforms.duplex.constraints(p, kw["extra"])))
        ),
        ladder.variants(p, loops, limit=2, counter="vm"),
        ladder.variants(p, loops, limit=2, counter="lgkm", indexed_writes=True),
        ladder.variants(p, loops, limit=2, counter="lgkm"),
    ]
    seen = set()
    for name, q, edit in interleave(queues):
        if q.source in seen:
            continue
        try:
            stamp = _check(space, p, q, loops, kw, edit)
        except ValueError:
            continue
        seen.add(q.source)
        key = "requeue+" + name + "+" + source + "@" + digest(order)[:16]
        record = dict(
            order=order,
            prefix=source,
            prefix_proof=base,
            requeue=edit,
            queue_replay=stamp,
        )
        space.controls[key] = q, record, remap_loops(loops, edit)
        yield key


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("requeue", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = _context(space, row["order"], source)
    edit = proof["requeue"]
    require(
        base == proof["prefix_proof"]
        and original is not None
        and _check(space, p, child, loops, kw, edit) == proof["queue_replay"],
        "queue parent drift",
    )
    sub = d / "parent"
    sub.mkdir()
    control = space._assemble(
        sub, dict(family=source, order=row["order"]), p, base, original
    )
    if "duplex" in edit:
        order = edit["duplex"]["order"]
        first = dict(
            control, pcs=[dict(pc, id=i) for i, pc in enumerate(control["pcs"])]
        )
        built = harness.build(d / "build", child.source, space.name, order)
        duplex.check_binary(first, built, edit)
    else:
        built = harness.build(
            d / "build", child.source, space.name, layered.mapping(p, edit)
        )
        layered.check_binary(control, built, edit)
    return built
