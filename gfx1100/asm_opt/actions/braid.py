"""Rebuild an existing braid schedule in the admitted parent's actual PCs."""


from asm_opt import harness
from asm_opt.core import digest, require
from asm_opt.micro import braid

from .bundles import mapping


def context(space, order, source):
    require(
        space.cfg.get("braid") is True
        and space.cfg["wait_level"] >= 2
        and "braid+" not in source,
        "invalid braid ancestor",
    )
    p, proof = space.prove({"family": source, "order": order})
    require(source in space.controls, "unregistered braid ancestor")
    loops = space.controls[source][2]
    kw = mapping(space, p, order, proof, loops)
    kw["extra"] = tuple(space.transforms.braid.constraints(p, kw["extra"]))
    return p, proof, loops, kw


def variants(space, order, source):
    p, base, loops, kw = context(space, order, source)
    for name, q, edit in braid.variants(p, loops, **kw):
        tag = "braid+" + name + "+" + source + "@" + digest(order)[:16]
        record = {
            "order": order,
            "prefix": source,
            "prefix_proof": base,
            "braid": edit,
        }
        space.controls[tag] = q, record, loops
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("braid", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = context(space, row["order"], source)
    edit = proof["braid"]
    require(
        original is not None
        and base == proof["prefix_proof"]
        and braid.replay(p, loops, edit, **kw) == child,
        "braid prefix drift",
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
        "braid binary PCs",
    )
    harness.check_binary(control, built, {})
    return built
