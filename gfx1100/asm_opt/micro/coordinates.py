"""Instruction coordinates for incremental edits on a separately proven program."""

from dataclasses import dataclass

from ..core import require


@dataclass(frozen=True)
class Frame:
    # source maps PCs to original instruction IDs; None means an inserted event.
    source: tuple
    # owner maps each event to a location in the original operation scope.
    owner: tuple

    @classmethod
    def initial(cls, n):
        ids = tuple(range(n))
        return cls(ids, ids)

    def apply(self, order, guards=()):
        """Permute existing instructions, then insert guards before new positions."""
        n = len(self.source)
        guards = list(guards)
        require(
            all(type(i) is int for i in order) and sorted(order) == list(range(n)),
            "bad frame permutation",
        )
        require(
            all(type(i) is int and 0 <= i < n for i in guards)
            and sorted(set(guards)) == guards,
            "bad frame inserts",
        )
        source = [self.source[j] for j in order]
        owner = list(self.owner)
        for i in reversed(guards):
            source.insert(i, None)
            owner.insert(i, owner[i])
        return Frame(tuple(source), tuple(owner))

    def verify(self, program, loops, original_loops, scopes):
        require(
            len(self.source) == len(program.code) == len(self.owner),
            "frame length drift",
        )
        require(
            all(
                program.code[i].op in ("s_waitcnt", "s_waitcnt_depctr", "s_clause")
                for i, j in enumerate(self.source)
                if j is None
            ),
            "unknown new event",
        )
        ids = {j: i for i, j in enumerate(self.source) if j is not None}
        active = {i for path in loops for i in path["positions"]}
        require(
            all(type(i) is int and 0 <= i < len(self.owner) for i in active),
            "bad parent paths",
        )
        require(len(loops) == len(original_loops), "path count drift")
        positions = {}
        for i, j in enumerate(self.owner):
            positions.setdefault(j, []).append(i)
        require(
            set(positions) == set(ids)
            and len(ids) == sum(j is not None for j in self.source),
            "bad scope owners",
        )
        for a, b in zip(loops, original_loops, strict=True):
            seq = [i for j in b["positions"] for i in positions[j]]
            require(dict(b, positions=seq) == a, "parent path drift")
        lifted = []
        for scope in scopes:
            subset = set(scope)
            members = [i for i, j in enumerate(self.owner) if j in subset]
            require(
                {self.source[i] for i in members if self.source[i] is not None}
                == subset,
                "parent moved between scopes",
            )
            lifted.append(members)
        return ids, lifted
