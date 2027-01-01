"""Rebuild an existing ready_gap schedule in the admitted parent's actual PCs."""


from asm_opt import harness
from asm_opt.core import digest, require
from asm_opt.micro import ready_gap
from asm_opt.micro.tiered import proposal_model

from .bundles import mapping


def context(space, order, source):
    require(
        space.cfg.get("ready_gap") is True
        and space.cfg["wait_level"] >= 2
        and "ready_gap+" not in source,
        "invalid ready_gap ancestor",
    )
    p, proof = space.prove({"family": source, "order": order})
    require(source in space.controls, "unregistered ready_gap ancestor")
    loops = space.controls[source][2]
    kw = mapping(space, p, order, proof, loops)
    kw["extra"] = tuple(space.transforms.va_window.constraints(p, space.transforms.anchors.constraints(p, kw["extra"], fifo=True)))
    return p, proof, loops, kw


def variants(space, order, source):
    p, base, loops, kw = context(space, order, source)
    for name, q, edit in ready_gap.variants(
        p, loops, proposal_model(space), **kw
    ):
        tag = "ready_gap+" + name + "+" + source + "@" + digest(order)[:16]
        record = {
            "order": order,
            "prefix": source,
            "prefix_proof": base,
            "ready_gap": edit,
        }
        space.controls[tag] = q, record, loops
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("ready_gap", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = context(space, row["order"], source)
    edit = proof["ready_gap"]
    require(
        original is not None
        and base == proof["prefix_proof"]
        and ready_gap.replay(p, loops, proposal_model(space), edit, **kw)
        == child,
        "ready_gap prefix drift",
    )
    sub = d / "parent"
    sub.mkdir()
    control = space._assemble(
        sub, {"family": source, "order": row["order"]}, p, base, original
    )
    order = edit["order"]
    built = harness.build(d / "build", child.source, space.name, order)
    require(
        [x["id"] for x in built["pcs"]] == order and len(control["pcs"]) == len(order),
        "ready_gap binary PCs",
    )
    harness.check_binary(control, built, {})
    return built
