"""Compose a bounded, proof-carrying cross-step lead with an actual parent."""

from asm_opt import harness
from asm_opt.micro.tiered import proposal_model
from asm_opt.core import require, digest
from asm_opt.micro import edge_lead as edge
from .bundles import mapping


def _context(space, order, source):
    require(
        space.cfg.get("edge_lead") is True
        and space.cfg["wait_level"] >= 2
        and "edge_lead+" not in source,
        "unsupported cross-step lead parent",
    )
    p, proof = space.prove(dict(family=source, order=order))
    if source in space.controls:
        loops = space.controls[source][2]
    else:
        from asm_opt.bursts import remap_loops

        loops = remap_loops(space.loops, proof)
    kw = mapping(space, p, order, proof, loops)
    kw["extra"] = tuple(space.transforms.anchors.constraints(p, kw["extra"], fifo=True))
    return p, proof, loops, kw


def _check(space, model, p, child, loops, kw, edit):

    require(child == edge.replay(p, loops, model, edit, **kw), "lead replay drift")
    stamp = space.transforms.generations.replay(
        p, child, edit["motion"], kw["extra"], kw["allowed"], kw["scopes"], loops=loops
    )
    return digest([edit, stamp, child.source])


def variants(space, order, source):
    p, base, loops, kw = _context(space, order, source)
    for name, q, edit in edge.variants(
        p, loops, proposal_model(space), **kw
    ):
        stamp = _check(space, proposal_model(space), p, q, loops, kw, edit)
        tag = "edge_lead+" + name + "+" + source + "@" + digest(order)[:16]
        record = dict(
            order=order,
            prefix=source,
            prefix_proof=base,
            edge_lead=edit,
            lead_replay=stamp,
        )
        space.controls[tag] = q, record, loops
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("edge_lead", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = _context(space, row["order"], source)
    edit = proof["edge_lead"]
    require(
        original is not None
        and base == proof["prefix_proof"]
        and _check(space, proposal_model(space), p, child, loops, kw, edit)
        == proof["lead_replay"],
        "cross-step lead parent drift",
    )
    sub = d / "parent"
    sub.mkdir()
    control = space._assemble(
        sub, dict(family=source, order=row["order"]), p, base, original
    )
    seq = edit["motion"]["depctr"]["merged_order"]
    built = harness.build(d / "build", child.source, space.name, seq)
    require(
        len(control["pcs"]) == len(seq) and [r["id"] for r in built["pcs"]] == seq,
        "parent PC drift",
    )
    harness.check_binary(control, built, {})
    return built
