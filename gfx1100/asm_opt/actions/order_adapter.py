"""Rebuild fixed-length permutations on the actual immediate parent."""

from dataclasses import dataclass

from asm_opt import harness
from asm_opt.core import digest, require
from .bundles import mapping


@dataclass(frozen=True)
class OrderAdapter:
    key: str
    engine: object
    constraints: object = None

    def context(self, space, order, source):
        require(
            space.cfg.get(self.key) is True
            and space.cfg["wait_level"] >= 2
            and (self.key + "+") not in source,
            "invalid permutation ancestor",
        )
        p, proof = space.prove({"family": source, "order": order})
        require(source in space.controls, "unregistered permutation ancestor")
        loops = space.controls[source][2]
        kw = mapping(space, p, order, proof, loops)
        if self.constraints is not None:
            kw["extra"] = tuple(getattr(space.transforms, self.constraints).constraints(p, kw["extra"]))
        return p, proof, loops, kw

    def variants(self, space, order, source):
        p, base, loops, kw = self.context(space, order, source)
        for name, q, edit in self.engine.variants(p, loops, **kw):
            tag = self.key + "+" + name + "+" + source + "@" + digest(order)[:16]
            record = {
                "order": order,
                "prefix": source,
                "prefix_proof": base,
                self.key: edit,
            }
            space.controls[tag] = q, record, loops
            yield tag

    def proposals(self, space, hist, stats):
        from asm_opt.micro.composite import propose
        yield from propose(self.key, space, hist, stats)

    def assemble(self, space, d, row, child, proof, original):
        source = proof["prefix"]
        p, base, loops, kw = self.context(space, row["order"], source)
        edit = proof[self.key]
        require(
            original is not None
            and base == proof["prefix_proof"]
            and self.engine.replay(p, loops, edit, **kw) == child,
            "permutation prefix drift",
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
            "permutation binary PCs",
        )
        harness.check_binary(control, built, {})
        return built
