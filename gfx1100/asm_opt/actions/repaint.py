"""Recolor a measured control in its own verified physical coordinates."""

from asm_opt import harness
from asm_opt.core import digest, require
from asm_opt.micro import allocation, repaint

from .bundles import mapping


def context(space, order, source):
    require(
        space.cfg["wait_level"] >= 2 and "repaint+" not in source,
        "invalid repaint ancestor",
    )
    p, proof = space.prove({"family": source, "order": order})
    require(source in space.controls, "unregistered repaint parent")
    loops = space.controls[source][2]
    kw = mapping(space, p, order, proof, loops)
    # Every edge retains both PC endpoints. Register and async lifetimes
    # are independently verified by repaint.replay on the final code.
    require(
        all(e.distance or e.src < e.dst for e in kw.pop("extra")),
        "repaint inverted semantic edge",
    )
    return p, proof, loops, kw


def variants(space, order, source):
    p, proof, loops, kw = context(space, order, source)
    for name, q, edit in repaint.variants(p, loops, **kw):
        tag = "repaint+" + name + "+" + source + "@" + digest(order)[:16]
        record = {
            "order": order,
            "prefix": source,
            "prefix_proof": proof,
            "repaint": edit,
        }
        space.controls[tag] = q, record, loops
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("repaint", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, parent, loops, kw = context(space, row["order"], source)
    change = proof["repaint"]
    alloc = change["allocation"]
    edits = sorted(map(int, change["depctr"]["limits"]))
    require(
        parent == proof["prefix_proof"]
        and original is not None
        and repaint.replay(p, loops, alloc["batch"], edits, **kw) == (child, change),
        "repaint replay drift",
    )
    sub = d / "parent"
    sub.mkdir()
    control = space._assemble(
        sub, {"family": source, "order": row["order"]}, p, parent, original
    )
    ids = list(range(len(p.code)))
    if alloc["before"] != alloc["after"]:
        resized = allocation.resize(p.source, alloc["before"], alloc["after"])
        enlarged = harness.build(d / "resized", resized, space.name, ids)
        require(
            [x["encoding"] for x in enlarged["pcs"]]
            == [x["encoding"] for x in control["pcs"]],
            "resize changed parent ISA",
        )
        control = enlarged
    fixed = allocation.binary_fixes(control, ids, alloc)
    fixed.update({int(i): v for i, v in change["depctr"]["limits"].items()})
    built = harness.build(d / "build", child.source, space.name, ids)
    require(
        len(control["pcs"]) == len(built["pcs"]) == len(ids)
        and all(
            a["id"] == i and len(a["encoding"]) == len(b["encoding"])
            for i, (a, b) in enumerate(zip(built["pcs"], control["pcs"]))
        )
        and all(
            control["pcs"][i]["encoding"].upper() == "BF880F9F"
            and built["pcs"][i]["encoding"].upper() == "BF881F9F"
            for i in edits
        ),
        "repaint width or wait drift",
    )
    harness.check_binary(control, built, fixed)
    return built
