"""Bind a verified SGPR version change to independent wait and payload proposals."""

from asm_opt.analysis import dependencies
from asm_opt.core import digest, require
from asm_opt.bursts import remap_loops
from asm_opt.micro import address, ladder


def proposals(space, order):
    from asm_opt.micro.lineages import interleave

    require(
        order == space.ids and space.cfg["wait_level"] >= 2, "invalid address parent"
    )
    orig, _ = space.prove(dict(family="asm", order=order))
    extra = tuple(
        e for e in space.graph["edges"] if e.origin != "isa" or e.kind == "Semantic"
    )
    obligations = tuple(space.transforms.address.constraints(orig, extra))
    suffix = "@" + digest(order)[:16]
    for name, q, proof in address.variants(
        orig, space.loops, allowed=space.allowed, scopes=space.scopes, extra=obligations,
        reserved_sgprs=getattr(space.transforms.address, "reserved_sgprs", ()),
    ):
        replay = space.transforms.address.replay(
            orig, q, proof, extra, space.allowed, space.scopes, loops=space.loops
        )
        tag = "addr+" + name + suffix
        space.controls[tag] = (
            q,
            dict(proof, order=order, address_replay=replay),
            space.loops,
        )
        yield tag
        _, base = space.prove(dict(family=tag, order=order))
        projected = tuple(
            space.transforms.generations.constraints(q, proof["address"]["order"], obligations)
        )
        for label, child, edit in ladder.variants(
            q, space.loops, counter="vm", limit=2
        ):
            loops = remap_loops(space.loops, edit)
            first = "addr_wait+" + name + "+" + label + suffix
            space.controls[first] = (
                child,
                dict(order=order, prefix=tag, prefix_proof=base, layer=edit),
                loops,
            )
            yield first
            _, mid = space.prove(dict(family=first, order=order))
            active, scopes, lifted = space.transforms.generations.reindex_after_waits(
                child, order, edit, space.allowed, space.scopes, projected
            )
            graph = dependencies(child)
            fresh = (
                e
                for scope in scopes
                for e in space.transforms.fragments.guarded_edges(child, graph, scope, refill=True)
            )
            required = tuple(
                dict.fromkeys(
                    (
                        *lifted,
                        *space.transforms.generations.constraints(
                            child, list(range(len(child.code))), fresh
                        ),
                    )
                )
            )
            streams = space.bridge_streams(
                child, loops, required, active, scopes, fixed_only=True
            )
            for variant, y, change in interleave(list(streams)):
                evidence = space.transforms.generations.replay(
                    child, y, change, required, active, scopes, loops=loops
                )
                key = "addr_motion+" + name + "+" + label + "+" + variant + suffix
                space.controls[key] = (
                    y,
                    dict(
                        order=order,
                        layer=change,
                        prefix=first,
                        prefix_proof=mid,
                        generation_replay=evidence,
                    ),
                    loops,
                )
                yield key
