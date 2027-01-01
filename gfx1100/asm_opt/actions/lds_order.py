"""Rebuild an existing lds_order schedule in the admitted parent's actual PCs."""

from asm_opt.micro.tiered import proposal_model
from .continuation import coordinates

from asm_opt import harness
from asm_opt.core import digest, require
from asm_opt.micro import lds_order, duplex as queues

from .bundles import mapping


def context(space, order, source):
    require(
        space.cfg.get("lds_order") is True
        and space.cfg["wait_level"] >= 2
        and "lds_order+" not in source,
        "invalid lds_order ancestor",
    )
    p, proof = space.prove({"family": source, "order": order})
    require(source in space.controls or source == "asm" and order == space.ids, "unregistered lds_order ancestor")
    loops = space.loops if source == "asm" else space.controls[source][2]
    kw = mapping(space, p, order, proof, loops)
    pairs = space.transforms.lds_alias.disjoint(
        space, p, order, proof, loops, frame=coordinates(order, proof)
    )
    edges = space.transforms.va_window.constraints(p, space.transforms.duplex.constraints(p, kw["extra"]))
    kw["extra"] = tuple(space.transforms.fragments.restrict_lds(p, edges, pairs))
    kw["disjoint"] = pairs
    return p, proof, loops, kw


def variants(space, order, source):
    p, base, loops, kw = context(space, order, source)
    for name, q, edit in lds_order.joint(p, loops, proposal_model(space), **kw):
        tag = "lds_order+" + name + "+" + source + "@" + digest(order)[:16]
        record = {
            "order": order,
            "prefix": source,
            "prefix_proof": base,
            "lds_order": edit,
        }
        space.controls[tag] = q, record, loops
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("lds_order", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = context(space, row["order"], source)
    edit = proof["lds_order"]
    mid, q = lds_order.replay_joint(p, loops, proposal_model(space), edit, **kw)
    require(
        original is not None
        and base == proof["prefix_proof"]
        and q == child,
        "lds_order prefix drift",
    )
    sub = d / "parent"
    sub.mkdir()
    control = space._assemble(
        sub, {"family": source, "order": row["order"]}, p, base, original
    )
    order = edit["order"]
    built = harness.build(d / ("motion" if edit["queue"] else "build"), mid.source, space.name, order)
    require(
        [x["id"] for x in built["pcs"]] == order and len(control["pcs"]) == len(order),
        "lds_order binary PCs",
    )
    harness.check_binary(control, built, {})
    if edit["queue"] is None:
        return built
    normal = dict(built, pcs=[dict(x, id=i) for i, x in enumerate(built["pcs"])])
    final = harness.build(d / "build", child.source, space.name, edit["queue"]["duplex"]["order"])
    queues.check_binary(normal, final, edit["queue"])
    return final
