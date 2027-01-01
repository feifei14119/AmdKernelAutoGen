"""Bind entry FIFO scheduling to the measured parent's exact coordinates."""

from asm_opt import harness
from asm_opt.core import digest, require
from asm_opt.micro import demand_wait, duplex as queues, entry_wait
from asm_opt.micro.tiered import proposal_model

from .bundles import mapping


def context(space, order, source):
    require(
        space.cfg.get("entry_wait") is True
        and space.cfg["wait_level"] >= 2
        and "entry_wait+" not in source,
        "invalid entry parent",
    )
    p, base = space.prove(dict(family=source, order=order))
    require(source in space.controls, "unregistered entry parent")
    loops = space.controls[source][2]
    kw = mapping(space, p, order, base, loops)
    edges = space.transforms.va_window.constraints(p, space.transforms.anchors.constraints(p, kw["extra"], fifo=True))
    kw["extra"] = tuple(space.transforms.duplex.constraints(p, edges))
    return p, base, loops, kw


def variants(space, order, source):
    p, base, loops, kw = context(space, order, source)
    for name, q, z, paths in entry_wait.variants(
        p, loops, proposal_model(space), **kw
    ):
        tag = "entry_wait+" + name + "+" + source + "@" + digest(order)[:16]
        proof = dict(order=order, prefix=source, prefix_proof=base, entry_wait=z)
        space.controls[tag] = q, proof, paths
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("entry_wait", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = context(space, row["order"], source)
    edit = proof["entry_wait"]
    q, (mid, neutral, paths) = entry_wait.replay(
        p, loops, proposal_model(space), edit, **kw
    )
    require(
        original is not None
        and base == proof["prefix_proof"]
        and q == child
        and paths == space.controls[row["family"]][2],
        "entry parent drift",
    )
    sub = d / "parent"
    sub.mkdir()
    control = space._assemble(
        sub, dict(family=source, order=row["order"]), p, base, original
    )
    middle = harness.build(d / "motion", mid.source, space.name, edit["order"])
    require(
        [x["id"] for x in middle["pcs"]] == edit["order"]
        and len(control["pcs"]) == len(edit["order"]),
        "entry binary PCs",
    )
    harness.check_binary(control, middle, {})
    schedule = edit["schedule"]
    built = harness.build(
        d / "build", child.source, space.name, schedule["duplex"]["order"]
    )
    if edit["sites"]:
        spare = harness.build(
            d / "neutral",
            neutral.source,
            space.name,
            demand_wait.insertion_order(mid, edit),
        )
        demand_wait.check_binary(middle, spare, built, edit)
    else:
        normal = dict(middle, pcs=[dict(x, id=i) for i, x in enumerate(middle["pcs"])])
        queues.check_binary(normal, built, schedule)
    return built
