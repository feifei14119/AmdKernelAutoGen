"""Stable-ID edits, exact insertion positions and transactional replay."""

from functools import lru_cache
from .proof import certify
from ..core import require
from ..space import bits


class ScheduleEditor:
    """One immutable ISA and dependency domain, mutable order only.

    Positions are final zero-based positions. Ordinal handles refer to the
    original program, even on branches. Pass a semantic check for client rules.
    """

    def __init__(self, domain, order=None, *, check=None, strict=False):
        self.domain = domain
        self.order = tuple(domain.ids if order is None else order)
        self.history = []
        self.regions = {
            ids[0]: (ids, s if strict else h) for ids, s, h, _ in domain.regions
        }
        require(
            all(type(i) == int for i in self.order)
            and domain.accepts(self.order, strict),
            "invalid parent",
        )

        @lru_cache(maxsize=256)
        def validate(seq):
            if list(seq) != domain.ids:
                certify(
                    domain.p,
                    domain.graph,
                    list(seq),
                    {},
                    domain.allowed,
                    domain.level,
                    domain.scopes,
                )
            if check is not None:
                require(check(list(seq)) is not False, "client check rejected schedule")
            return True

        self.validate = validate
        validate(self.order)

    def resolve(self, ref):
        if type(ref) == int:
            require(0 <= ref < len(self.order), "unknown instruction")
            return ref
        require(
            isinstance(ref, str) and "#" in ref, "expected ID, #id or opcode#ordinal"
        )
        op, idx = ref.rsplit("#", 1)
        require(idx.isdecimal(), "invalid ordinal")
        if not op:
            return self.resolve(int(idx))
        ids = [i for i, x in enumerate(self.domain.p.code) if x.op == op]
        require(int(idx) < len(ids), "unknown opcode or ordinal")
        return ids[int(idx)]

    def fork(self):
        from copy import copy

        branch = copy(self)
        branch.history = []
        return branch

    def undo(self):
        require(self.history, "no edit to undo")
        self.order = self.history.pop()
        return self.order

    def _edit(self, seq, a):
        require(isinstance(a, dict), "invalid edit")
        op = a.get("op")
        fields = {
            "move_before": {"source", "target"},
            "move_after": {"source", "target"},
            "swap": {"source", "target"},
            "insert": {"source", "position"},
            "move_block": {"source", "position"},
            "layout": {"anchors", "slots"},
        }
        require(
            isinstance(op, str) and op in fields and set(a) == fields[op] | {"op"},
            "unknown or malformed edit",
        )
        if op == "layout":
            anchors = a["anchors"]
            require(
                isinstance(anchors, list) and anchors and isinstance(a["slots"], dict),
                "invalid layout",
            )
            anchors = list(map(self.resolve, anchors))
            require(
                [i for i in seq if i in anchors] == anchors,
                "duplicate or unordered anchors",
            )
            inserts = {}
            for k, v in a["slots"].items():
                require(
                    str(k).isdecimal()
                    and int(k) < len(anchors)
                    and isinstance(v, list),
                    "invalid gap",
                )
                key = anchors[int(k)]
                require(key not in inserts, "duplicate gap")
                inserts[key] = list(map(self.resolve, v))
            dest = [i for group in inserts.values() for i in group]
            require(
                len(dest) == len(set(dest)) and not set(dest) & set(anchors),
                "duplicate filler or anchor",
            )
            return [x for i in seq if i not in dest for x in (i, *inserts.get(i, ()))]
        if op == "move_block":
            require(isinstance(a["source"], list) and a["source"], "missing block")
            src = list(map(self.resolve, a["source"]))
        else:
            src = [self.resolve(a["source"])]
        start = seq.index(src[0])
        require(seq[start : start + len(src)] == src, "non-contiguous block")
        if op == "swap":
            j = seq.index(self.resolve(a["target"]))
            seq[start], seq[j] = seq[j], seq[start]
            return seq
        del seq[start : start + len(src)]
        if "position" in a:
            j = a["position"]
            require(type(j) == int and 0 <= j <= len(seq), "invalid position")
        else:
            target = self.resolve(a["target"])
            require(target in seq, "self anchor")
            j = seq.index(target) + (op == "move_after")
        seq[j:j] = src
        return seq

    def apply(self, actions):
        """All or nothing. Only the resulting order can be emitted."""
        seq = list(self.order)
        for action in actions:
            seq = self._edit(seq, action)
        affected = set()
        for j, (a, b) in enumerate(zip(seq, self.order, strict=True)):
            if a != b:
                owner = self.domain.owner.get(j)
                require(
                    owner is not None and self.domain.owner.get(a) == owner,
                    f"fixed or cross-region move {a}->{j}",
                )
                affected.add(owner)
        for start in affected:
            ids, view = self.regions[start]
            mask = 0
            last = None
            for i in ids:
                x = seq[i] - start
                missing = view.need[x] & ~mask
                if missing:
                    pred = start + next(bits(missing))
                    raise ValueError(f"predecessor {pred} required before {seq[i]}")
                require(view.forced.get(last, x) == x, f"atomic link before {seq[i]}")
                mask |= 1 << x
                last = x
        result = tuple(seq)
        if result != self.order:
            self.validate(result)
            self.history.append(self.order)
            self.order = result
        return result

    def move_before(self, i, target):
        return self.apply([dict(op="move_before", source=i, target=target)])

    def move_after(self, i, target):
        return self.apply([dict(op="move_after", source=i, target=target)])

    def swap(self, i, j):
        return self.apply([dict(op="swap", source=i, target=j)])

    def insert(self, i, pos):
        return self.apply([dict(op="insert", source=i, position=pos)])

    def move_block(self, ids, pos):
        return self.apply([dict(op="move_block", source=list(ids), position=pos)])

    def set_gap_layout(self, anchors, slots):
        return self.apply([dict(op="layout", anchors=list(anchors), slots=slots)])

    def propose_layouts(self, anchors, layouts):
        anchors = list(anchors)
        for slots in layouts:
            try:
                seq = self.fork().set_gap_layout(anchors, slots)
                yield dict(slots=slots, order=list(seq))
            except ValueError as exc:
                yield dict(slots=slots, rejected=str(exc))

    def positions(self, ref):
        i = self.resolve(ref)
        start = self.domain.owner.get(i)
        if start is None:
            yield dict(position=self.order.index(i), current=True)
            return
        for pos in self.regions[start][0]:
            try:
                self.fork().insert(i, pos)
                yield dict(position=pos, current=self.order[pos] == i)
            except ValueError as exc:
                yield dict(position=pos, rejected=str(exc))

    def legal_positions(self, ref):
        return [x["position"] for x in self.positions(ref) if "rejected" not in x]


def destinations(ids, view, seq):
    """Exact hard-domain single moves for a *legal* region order. Linear
    plus output size per node. No replay of unchanged DAG edges or regions.
    """
    start = ids[0]
    positions = {i - start: j for j, i in zip(ids, seq, strict=True)}
    for src in seq:
        node = src - start
        lo = max((positions[j] + 1 for j in bits(view.need[node])), default=start)
        hi = min((positions[j] - 1 for j in bits(view.succ[node])), default=ids[-1])
        current = positions[node]
        if node in view.atomic:
            yield src, [current]
            continue
        yield (
            src,
            [
                j
                for j in range(lo, hi + 1)
                if j == current
                or (
                    j < current
                    and (j == start or seq[j - start - 1] - start not in view.forced)
                )
                or (j > current and seq[j - start] - start not in view.forced)
            ],
        )
