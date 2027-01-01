"""Joint extra wait slots in the concrete coordinates of a certified parent."""

from asm_opt import harness
from asm_opt.core import digest, require
from asm_opt.micro import demand_wait as dw
from asm_opt.micro.tiered import proposal_model
from .bundles import mapping


def context(space, order, source):
    require(
        space.cfg.get("demand_wait") is True
        and space.cfg["wait_level"] >= 2
        and "demand_wait+" not in source,
        "invalid demand wait parent",
    )
    p, proof = space.prove(dict(family=source, order=order))
    if source in space.controls:
        loops = space.controls[source][2]
    else:
        from asm_opt.bursts import remap_loops

        loops = remap_loops(space.loops, proof)
    kw = mapping(space, p, order, proof, loops)
    return p, proof, loops, kw


def check(space, p, child, loops, kw, edit):
    require(
        set(edit) == {"parent", "sites", "schedule"}
        and edit["parent"] == digest(p.source),
        "demand parent drift",
    )
    sites = set(edit["sites"])
    require(
        sites <= kw["allowed"] and sites <= set().union(*kw["scopes"]),
        "spare wait outside step",
    )
    q, paths, args = dw.expand(p, loops, edit["sites"], **kw)
    # Only the operator adapter can discharge recognized guards. Edges
    # here have been rebased through the neutral insertion, never dropped.
    stamp = space.transforms.duplex.replay(
        q,
        child,
        edit["schedule"],
        args["extra"],
        args["allowed"],
        args["scopes"],
        loops=paths,
    )
    return q, paths, digest([edit, stamp, paths])


def variants(space, order, source):
    p, proof, loops, kw = context(space, order, source)
    edges = tuple(space.transforms.duplex.constraints(p, kw["extra"]))
    for name, q, edit in dw.variants(
        p, loops, proposal_model(space), **dict(kw, extra=edges)
    ):
        _, paths, stamp = check(space, p, q, loops, kw, edit)
        tag = "demand_wait+" + name + "+" + source + "@" + digest(order)[:16]
        record = dict(
            order=order,
            prefix=source,
            prefix_proof=proof,
            demand_wait=edit,
            demand_replay=stamp,
        )
        space.controls[tag] = q, record, paths
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("demand_wait", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = context(space, row["order"], source)
    edit = proof["demand_wait"]
    neutral, _, stamp = check(space, p, child, loops, kw, edit)
    require(
        original is not None
        and base == proof["prefix_proof"]
        and stamp == proof["demand_replay"],
        "wait parent drift",
    )
    sub = d / "parent"
    sub.mkdir()
    control = space._assemble(
        sub, dict(family=source, order=row["order"]), p, base, original
    )
    middle = harness.build(
        d / "neutral", neutral.source, space.name, dw.insertion_order(p, edit)
    )
    built = harness.build(
        d / "build", child.source, space.name, edit["schedule"]["duplex"]["order"]
    )
    dw.check_binary(control, middle, built, edit)
    return built
