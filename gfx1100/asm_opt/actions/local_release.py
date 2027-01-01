"""Compose a bounded, proof-carrying local release with an actual parent."""

from asm_opt import harness
from asm_opt.core import require, digest
from asm_opt.micro import local_release as local
from .bundles import mapping


def _context(space, order, source):
    require(
        space.cfg.get("local_release") is True
        and space.cfg["wait_level"] >= 2
        and "local_release+" not in source,
        "unsupported local release parent",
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


def _check(space, p, child, loops, kw, edit):
    expected, proof = local.replay(p, loops, moves=edit["moves"], **kw)
    require(child == expected and proof == edit, "local release replay drift")
    # D1 only replaces concrete D0, so scope ownership and path length
    # are unchanged. Replay the operator projection on the pre-D1 order.
    from asm_opt.frontend import parse

    motion = edit["motion"]
    seq = motion["depctr"]["merged_order"]
    q = parse(p.render(seq, flat=True))
    stamp = space.transforms.generations.replay(
        p, q, motion, kw["extra"], kw["allowed"], kw["scopes"], loops=loops
    )
    return digest([edit, stamp, child.source])


def variants(space, order, source):
    p, base, loops, kw = _context(space, order, source)
    for name, q, edit in local.variants(p, loops, **kw):
        stamp = _check(space, p, q, loops, kw, edit)
        tag = "local_release+" + name + "+" + source + "@" + digest(order)[:16]
        record = dict(
            order=order,
            prefix=source,
            prefix_proof=base,
            local_release=edit,
            local_replay=stamp,
        )
        space.controls[tag] = q, record, loops
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("local_release", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = _context(space, row["order"], source)
    edit = proof["local_release"]
    require(
        original is not None
        and base == proof["prefix_proof"]
        and _check(space, p, child, loops, kw, edit) == proof["local_replay"],
        "local release parent drift",
    )
    sub = d / "parent"
    sub.mkdir()
    control = space._assemble(
        sub, dict(family=source, order=row["order"]), p, base, original
    )
    seq = edit["motion"]["depctr"]["merged_order"]
    built = harness.build(d / "build", child.source, space.name, seq)
    local.check_binary(control, built, edit)
    return built
