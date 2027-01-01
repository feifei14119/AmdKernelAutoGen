"""Rebuild terminal wait deletions and check their linked ISA."""

from dataclasses import dataclass

from asm_opt import harness
from asm_opt.core import digest, require
from asm_opt.micro import prune_wait as pw
from asm_opt.micro.coordinates import Frame
from .bundles import mapping


@dataclass(frozen=True)
class FinalFrame:
    source: tuple
    owner: tuple
    omitted: tuple
    child: str

    def apply(self, *args, **kwargs):
        raise ValueError("wait deletion must be final")

    def verify(self, program, loops, original_loops, scopes):
        require(
            digest(program.source) == self.child
            and len(program.code) == len(self.source) == len(self.owner),
            "compact source drift",
        )
        positions = {}
        for i, j in enumerate(self.owner):
            positions.setdefault(j, []).append(i)
        for a, b in zip(loops, original_loops, strict=True):
            expected = [i for j in b["positions"] for i in positions.get(j, ())]
            require(dict(b, positions=expected) == a, "compact path drift")
        for scope in scopes:
            subset = set(scope)
            require(
                {
                    v
                    for i, v in enumerate(self.source)
                    if self.owner[i] in subset and v is not None
                }
                == subset.difference(self.omitted),
                "compact scope drift",
            )
        # No reusable index map. A removed original PC has no live equivalent.
        return None


def coordinates(parent, edit):
    require(type(parent) is Frame, "nested wait deletion")
    keep = pw.kept(len(parent.source), edit)
    return FinalFrame(
        tuple(parent.source[i] for i in keep),
        tuple(parent.owner[i] for i in keep),
        tuple(parent.source[i] for i in edit["removed"]),
        edit["child"],
    )


def context(space, order, source):
    require(
        space.cfg.get("prune_wait") is True
        and space.cfg["wait_level"] >= 2
        and "prune_wait+" not in source,
        "invalid deletion parent",
    )
    p, base = space.prove(dict(family=source, order=order))
    require(source in space.controls, "unregistered deletion parent")
    loops = space.controls[source][2]
    kw = mapping(space, p, order, base, loops)
    edges = space.transforms.va_window.constraints(p, space.transforms.anchors.constraints(p, kw["extra"], fifo=True))
    kw["extra"] = tuple(space.transforms.duplex.constraints(p, edges))
    return p, base, loops, kw


def verify(space, proof, q, paths):
    from .continuation import coordinates as resolve

    frame = resolve(proof["order"], proof)
    frame.verify(q, paths, space.loops, space.scopes)
    return digest([frame.source, frame.owner, frame.omitted, paths])


def variants(space, order, source):
    p, base, loops, kw = context(space, order, source)
    for name, q, z, paths in pw.variants(p, loops, **kw):
        tag = "prune_wait+" + name + "+" + source + "@" + digest(order)[:16]
        proof = dict(order=order, prefix=source, prefix_proof=base, prune_wait=z)
        proof["compact_frame"] = verify(space, proof, q, paths)
        space.controls[tag] = q, proof, paths
        yield tag


def proposals(space, hist, stats):
    from asm_opt.micro.composite import propose
    yield from propose("prune_wait", space, hist, stats)


def assemble(space, d, row, child, proof, original):
    source = proof["prefix"]
    p, base, loops, kw = context(space, row["order"], source)
    edit = proof["prune_wait"]
    q, paths = pw.replay(p, loops, edit, **kw)
    require(
        original is not None
        and base == proof["prefix_proof"]
        and q == child
        and paths == space.controls[row["family"]][2]
        and verify(space, proof, q, paths) == proof["compact_frame"],
        "deletion parent drift",
    )
    sub = d / "parent"
    sub.mkdir()
    control = space._assemble(
        sub, dict(family=source, order=row["order"]), p, base, original
    )
    built = harness.build(d / "build", q.source, space.name, pw.kept(len(p.code), edit))
    pw.check_binary(p, control, built, edit)
    return built
