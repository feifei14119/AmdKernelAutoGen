"""Rebuild a lead-cut problem on each independently certified queue prefix."""

from itertools import islice


from asm_opt import harness
from asm_opt.core import digest, require
from asm_opt.micro import allocation, depctr, ladder, lead_cut
from asm_opt.micro.tiered import proposal_model


def _context(space, order, source):
    require(
        space.cfg.get("lead_queue") is True
        and order == space.ids
        and source.startswith("ladder_")
        and source.endswith("_1")
        and "+" not in source,
        "invalid lead queue prefix",
    )
    family, p, base, loops, active, scopes, extra = space.queue_domain(order, source)
    edit = {key: base[key] for key in ("ladder", "guards") if key in base}
    row = edit["ladder"]
    touched = {int(i) for i in (*row["fixes"], *row["inserts"])}
    require(
        touched <= space.allowed and touched <= set().union(*space.scopes),
        "lead wait outside step",
    )
    require(ladder.replay(space.program, space.loops, edit) == p, "lead queue drift")
    return family, p, base, loops, active, scopes, extra


def variants(space, order, source):
    from asm_opt.micro.lineages import interleave

    family, p, base, loops, active, scopes, extra = _context(space, order, source)
    model = proposal_model(space)
    kw = {
        "allowed": active,
        "scopes": scopes,
        "extra": tuple(space.transforms.anchors.constraints(p, extra, fifo=True)),
        "fifo": True,
    }
    streams = [lead_cut.variants(p, loops, model, **kw)]
    if space.cfg.get("lead_color") is True:
        streams.append(lead_cut.colored(p, loops, model, **kw))
    for label, child, edit in interleave(streams):
        stamp = space.transforms.anchors.replay(p, child, edit, extra, active, scopes, loops=loops)
        tag = "lead_queue+" + source + "+" + label + "@" + digest(order)[:16]
        record = {
            "order": order,
            "layer": edit,
            "prefix": family,
            "prefix_proof": base,
            "lead_replay": stamp,
        }
        space.controls[tag] = child, record, loops
        yield tag


def proposals(space, stats):
    # One first-use prefix per available queue policy. Each parent retains
    # separate ownership and proof, including any inserted waits.
    from asm_opt.micro.lineages import interleave

    def stream(source):
        try:
            for tag in variants(space, space.ids, source):
                yield tag, space.ids, space.base["id"]
        except ValueError as ex:
            stats["rejected"].append(str(ex))

    streams = []
    for tag in islice(space.ladders(space.ids), 3):
        source = tag.split("@", 1)[0]
        if source.endswith("_1"):
            streams.append(stream(source))
    yield from interleave(streams)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"].split("@", 1)[0]
    family, p, base, loops, active, scopes, extra = _context(
        space, row["order"], source
    )
    edit = proof["layer"]
    require(
        original is not None
        and proof["prefix"] == family
        and proof["prefix_proof"] == base
        and not edit.get("guards")
        and ("allocation" not in edit or space.cfg.get("lead_color") is True)
        and space.transforms.anchors.replay(p, child, edit, extra, active, scopes, loops=loops)
        == proof["lead_replay"],
        "lead queue proof drift",
    )
    sub = d / "queue"
    sub.mkdir()
    control = space._assemble(
        sub, {"order": row["order"], "family": family}, p, base, original
    )
    ids = list(range(len(p.code)))
    order, fixes = depctr.binary_order(ids, edit)
    require(not fixes, "lead cut changed ordinary wait fields")
    # Inserted waits belong to the queue parent. All downstream IDs and
    # allocation sites use that binary's concrete, renumbered PCs.
    if "allocation" in edit:
        a = edit["allocation"]
        if a["before"] != a["after"]:
            resized = allocation.resize(p.source, a["before"], a["after"])
            grown = harness.build(d / "resized", resized, space.name, ids)
            require(
                [x["encoding"] for x in grown["pcs"]]
                == [x["encoding"] for x in control["pcs"]],
                "lead allocation changed parent ISA",
            )
            control = grown
        fixes.update(allocation.binary_fixes(control, ids, a))
    built = harness.build(d / "build", child.source, space.name, order)
    require(
        all(
            len(x["encoding"]) == len(control["pcs"][x["id"]]["encoding"])
            for x in built["pcs"]
        ),
        "lead queue encoding width changed",
    )
    harness.check_binary(control, built, fixes)
    return built
