"""Compose independent read windows with certified release schedules."""

from itertools import islice
from asm_opt import bursts, harness
from asm_opt.core import require, digest
from asm_opt.micro import bundle
from .continuation import coordinates


def mapping(space, parent, order, proof, loops):
    frame = coordinates(order, proof)
    extra = (
        e for e in space.graph["edges"] if e.origin != "isa" or e.kind == "Semantic"
    )
    active, scopes, edges = space.transforms.continuation.project(
        parent, frame, space.allowed, space.scopes, loops, space.loops, extra
    )
    if hasattr(space, "state"):
        # The projection adapter proves alias and fence inversions. Rebuild
        # the current physical state before offering a subsequent edit.
        state = space.state.project(parent, frame, edges)
        edges = state.edges
    return dict(allowed=active, scopes=scopes, extra=edges)


def variants(space, order, source):
    require(
        space.cfg["wait_level"] >= 2
        and order == space.ids
        and (
            source == "asm" or source.startswith(("anchors_", "relay_", "alternate_"))
        ),
        "invalid bundle parent",
    )
    p, base = space.prove(dict(family=source, order=order))
    loops = bursts.remap_loops(space.loops, base)
    if source != "asm":
        require(
            loops == space.controls[source][2] and base["anchor_replay"],
            "unproven bundle parent",
        )
    kwargs = mapping(space, p, order, base, loops)
    for name, q, edit in bundle.variants(p, loops, **kwargs):
        tag = name + "+" + source + "@" + digest(order)[:16]
        record = dict(order=order, prefix=source, prefix_proof=base, bundle=edit)
        space.controls[tag] = q, record, loops
        yield tag


def assemble(space, d, row, child, proof, original):
    prefix = dict(family=proof["prefix"], order=row["order"])
    parent, base = space.prove(prefix)
    require(
        base == proof["prefix_proof"] and original is not None, "bundle parent drift"
    )
    loops = bursts.remap_loops(space.loops, base)
    kw = mapping(space, parent, row["order"], base, loops)
    require(
        bundle.replay(parent, loops, proof["bundle"], **kw) == child,
        "bundle replay drift",
    )
    subdir = d / "bundle"
    subdir.mkdir()
    control = space._assemble(subdir, prefix, parent, base, original)
    built = harness.build(
        d / "build", child.source, space.name, proof["bundle"]["order"]
    )
    bundle.check_binary(control, built, proof["bundle"])
    return built


def proposals(space, hist, stats):
    from asm_opt.micro.lineages import parent_priority

    def sources():
        yield "asm", space.base["id"]
        ranked = sorted(
            (
                r
                for r in hist
                if r.get("confirmed")
                and r["order"] == space.ids
                and r["family"].startswith(("anchors_", "relay_", "alternate_"))
            ),
            key=parent_priority(hist),
        )
        for r in ranked[:2]:
            yield r["family"], r["id"]
        for generator in (space.consumers, space.alternations, space.anchors):
            for tag in islice(generator(space.ids), 1):
                yield tag, space.base["id"]

    seen = set()
    for source, key in sources():
        if source in seen:
            continue
        seen.add(source)
        try:
            for tag in variants(space, space.ids, source):
                yield tag, space.ids, key
                for q in islice(space.after_release(space.ids, tag), 1):
                    yield q, space.ids, key
                for alt in space.witnessed(space.ids, tag):
                    yield alt, space.ids, key
                    for q in islice(space.after_release(space.ids, alt), 1):
                        yield q, space.ids, key
        except ValueError as exc:
            stats["rejected"].append(str(exc))
