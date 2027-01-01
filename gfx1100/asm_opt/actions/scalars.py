"""Reallocate scalar issue slots in original and certified schedules."""

from asm_opt.core import digest, require
from asm_opt.micro import scalar_flow
from asm_opt import harness
from .bundles import mapping


def variants(space, order, source):
    require(
        space.cfg["wait_level"] >= 2
        and (
            source == "asm"
            or ("@" in source and not source.startswith(("scalarflow_", "polish+")))
        ),
        "invalid scalar source",
    )
    p, base = space.prove(dict(family=source, order=order))
    loops = space.loops if source == "asm" else space.controls[source][2]
    kw = mapping(space, p, order, base, loops)
    for name, q, edit in scalar_flow.variants(p, loops, **kw):
        tag = name + "+" + source + "@" + digest(order)[:16]
        record = dict(order=order, prefix=source, prefix_proof=base, scalar_flow=edit)
        space.controls[tag] = q, record, loops
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.lineages import parent_priority

    ranked = sorted(
        (
            r
            for r in hist
            if r.get("confirmed")
            and "@" in r["family"]
            and not r["family"].startswith(("scalarflow_", "polish+"))
        ),
        key=parent_priority(hist),
    )
    for row in [*ranked[:2], space.base]:
        try:
            for tag in variants(space, row["order"], row["family"]):
                yield tag, row["order"], row["id"]
        except ValueError as exc:
            stats["rejected"].append(str(exc))


def assemble(space, d, row, child, proof, original):
    require(original is not None, "missing scalar baseline")
    prefix = dict(family=proof["prefix"], order=row["order"])
    parent, base = space.prove(prefix)
    require(base == proof["prefix_proof"], "scalar parent drift")
    loops = (
        space.loops
        if prefix["family"] == "asm"
        else space.controls[prefix["family"]][2]
    )
    kw = mapping(space, parent, row["order"], base, loops)
    edit = proof["scalar_flow"]
    require(
        scalar_flow.replay(parent, loops, edit, **kw) == child, "scalar child drift"
    )
    sub = d / "scalar"
    sub.mkdir()
    control = space._assemble(sub, prefix, parent, base, original)
    built = harness.build(d / "build", child.source, space.name, edit["order"])
    harness.check_binary(control, built, {})
    return built
