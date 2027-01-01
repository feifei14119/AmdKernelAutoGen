"""Rebuild an existing reuse_tail schedule in the admitted parent's actual PCs."""


from asm_opt import harness
from asm_opt.core import digest, require
from asm_opt.micro import reuse_tail
from asm_opt.micro.tiered import proposal_model

from .bundles import mapping


def context(space, order, source):
    require(
        space.cfg.get("reuse_tail") is True
        and space.cfg["wait_level"] >= 2
        and "reuse_tail+" not in source,
        "invalid reuse_tail ancestor",
    )
    p, proof = space.prove({"family": source, "order": order})
    require(source in space.controls, "unregistered reuse_tail ancestor")
    loops = space.controls[source][2]
    kw = mapping(space, p, order, proof, loops)
    kw["extra"] = tuple(space.transforms.va_window.constraints(p, kw["extra"]))
    return p, proof, loops, kw


def variants(space, order, source):
    p, base, loops, kw = context(space, order, source)
    for name, q, edit in reuse_tail.variants(
        p, loops, proposal_model(space), **kw
    ):
        tag = "reuse_tail+" + name + "+" + source + "@" + digest(order)[:16]
        record = {
            "order": order,
            "prefix": source,
            "prefix_proof": base,
            "reuse_tail": edit,
        }
        space.controls[tag] = q, record, loops
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("reuse_tail", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = context(space, row["order"], source)
    edit = proof["reuse_tail"]
    require(
        original is not None
        and base == proof["prefix_proof"]
        and reuse_tail.replay(p, loops, proposal_model(space), edit, **kw)
        == child,
        "reuse_tail prefix drift",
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
        "reuse_tail binary PCs",
    )
    harness.check_binary(control, built, {})
    return built
