"""Operator boundary for physical ISA. Hints never manufacture dependencies."""
from dataclasses import dataclass
from functools import cached_property

from .analysis import dependencies
from .core import require
from .micro.coordinates import Frame
from .reorder import versions


@dataclass(frozen=True)
class ScheduleContract:
    allowed: frozenset
    scopes: tuple
    edges: tuple
    groups: tuple
    paths: tuple

    @classmethod
    def from_context(cls, p, ctx):
        return cls(frozenset(ctx.allowed), tuple(map(tuple, ctx.sync_scopes())),
                   tuple(ctx.constraints(p)), tuple(ctx.operation_groups()), tuple(ctx.loops()))

    def initial(self, p):
        n = len(p.code)
        flat = [i for s in self.scopes for i in s]
        require(self.allowed <= set(range(n)) and len(set(flat)) == len(flat)
                and all(0 <= i < n for i in flat), "bad scope or movable instruction")
        for g in self.groups:
            require(set(g["instructions"]) <= set(range(n)), "unknown operation member")
        for path in self.paths:
            require(all(0 <= i < n for i in path["positions"]), "path outside program")
        return ProgramState(p, Frame.initial(n), self.edges)


@dataclass(frozen=True)
class ProgramState:
    """A concrete program, original PC identities and current semantic obligations.

    A child gets fresh dataflow, including loop liveness and wait queues. Projected
    edges must already include any changes proved by the operator adapter.
    """
    program: object
    frame: Frame
    edges: tuple

    @cached_property
    def graph(self):
        return dependencies(self.program, self.edges)

    @cached_property
    def values(self):
        return versions(self.program.code, range(len(self.program.code)))

    def verify_permutation(self, order):
        """Independent reaching definitions check within original basic blocks.

        Semantic/memory ordering, hazard repair and binary checks still apply.
        Renames and inserted instructions use their own replay proofs.
        """
        blocks = self.graph["blocks"]
        require(len(order) == len(self.program.code), "wrong permutation length")
        for a, b in zip(blocks, blocks[1:]):
            require(sorted(order[a:b]) == list(range(a,b)), "cross-block move")
        require(versions(self.program.code, order) == self.values, "register version drift")

    def project(self, child, frame, projected):
        """Rebase onto certified child PCs. Never carry stale liveness across edits."""
        n = len(child.code)
        require(len(frame.source) == len(frame.owner) == n, "frame length drift")
        original = {i for i in self.frame.source if i is not None}
        ids = [i for i in frame.source if i is not None]
        require(len(set(ids)) == len(ids) and set(ids) == original
                and set(frame.owner) <= set(self.frame.owner), "identity drift")
        return ProgramState(child, frame, tuple(projected))
