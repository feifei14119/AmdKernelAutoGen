"""Forward order constraints on stable IDs. No operator or device assumptions."""

from functools import lru_cache
from .core import require


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def reduce_edges(masks):
    """Only pure zero-distance precedence masks. Never rewrite the evidence graph."""
    closure = []
    result = []
    for i, pred in enumerate(masks):
        require(type(pred) is int and 0 <= pred < 1 << i, "non-forward dependency or cycle")
        reach = direct = 0
        while pred:
            j = pred.bit_length() - 1
            direct |= 1 << j
            reach |= (1 << j) | closure[j]
            pred &= ~reach
        closure.append(reach)
        result.append(direct)
    return tuple(result)


class Space:
    """All legal linear extensions of one constraint view, with incremental readiness."""

    def __init__(self, masks, groups=(), *, relaxed=(), identities=None):
        n = len(masks)
        require(n > 0, "empty domain")
        self.full = (1 << n) - 1
        hard = list(masks)
        reduce_edges(hard)
        self.soft = {}
        self.forced = {}
        self.atomic = set()
        names = set()
        twins = []
        for g in groups:
            require(
                isinstance(g, dict)
                and {"id", "instructions"}
                <= g.keys()
                <= {"id", "instructions", "ordering", "strength", "allow_interleave"},
                "invalid group",
            )
            name = g["id"]
            ids = tuple(g["instructions"])
            mode = g.get("ordering", "ordered")
            if mode == "preserve":
                mode = "ordered"
            interleave = g.get("allow_interleave", True)
            require(type(interleave) is bool, "invalid interleave flag")
            if not interleave:
                require(mode in ("ordered", "atomic"), "conflicting group mode")
                mode = "atomic"
            strength = g.get("strength", "hard")
            require(
                isinstance(name, str)
                and name
                and name not in names
                and ids
                and all(type(j) is int and 0 <= j < n for j in ids)
                and tuple(sorted(set(ids))) == ids,
                "invalid group IDs",
            )
            names.add(name)
            require(
                mode in ("free", "atomic", "pinned", "ordered", "equivalent")
                and (strength == "hard" or strength == "soft" and mode == "ordered"),
                "invalid constraint",
            )
            if mode == "free":
                continue
            if mode == "equivalent":
                require(
                    identities is not None
                    and len(identities) == n
                    and identities[ids[0]] is not None
                    and all(identities[i] == identities[ids[0]] for i in ids),
                    "unproven symmetry",
                )
                twins.append(ids)
                continue
            if strength == "soft":
                self.soft[name] = ids
                continue
            if mode == "pinned":
                for i in ids:
                    hard[i] |= (1 << i) - 1
                    for j in range(i + 1, n):
                        hard[j] |= 1 << i
            if mode == "atomic":
                require(
                    ids == tuple(range(ids[0], ids[-1] + 1)) and self.atomic.isdisjoint(ids),
                    "invalid atomic span",
                )
                self.atomic.update(ids)
                self.forced.update(zip(ids, ids[1:]))
            for a, b in zip(ids, ids[1:]):
                hard[b] |= 1 << a
        self.relaxed = set(relaxed)
        require(self.relaxed <= self.soft.keys(), "unknown relaxation")
        self.hard = tuple(hard)
        for name, ids in self.soft.items():
            if name not in self.relaxed:
                for a, b in zip(ids, ids[1:]):
                    hard[b] |= 1 << a
        symmetric = set()
        for ids in twins:
            require(
                self.atomic.isdisjoint(ids)
                and symmetric.isdisjoint(ids)
                and all(hard[i] == hard[ids[0]] for i in ids)
                and all(len({(m >> i) & 1 for i in ids}) == 1 for m in hard),
                "distinct group dependencies",
            )
            symmetric.update(ids)
            for a, b in zip(ids, ids[1:]):
                hard[b] |= 1 << a
        # Reserve an atomic block only when all its external prerequisites hold.
        for i, j in reversed(sorted(self.forced.items())):
            hard[i] |= hard[j] & ((1 << i) - 1)
        self.need = reduce_edges(hard)
        self.succ = [0] * n
        self.initial = 0
        for j, m in enumerate(self.need):
            if not m:
                self.initial |= 1 << j
            for i in bits(m):
                self.succ[i] |= 1 << j
        self.stats = dict(
            size=n,
            hard_edges=sum(m.bit_count() for m in self.hard),
            reduced_edges=sum(m.bit_count() for m in self.need),
            soft_groups=len(self.soft),
            relaxed=sorted(self.relaxed),
            symmetries=len(twins),
            atomic_links=len(self.forced),
        )

    def advance(self, mask, available, j):
        require(available >> j & 1, "not ready")
        mask |= 1 << j
        available ^= 1 << j
        for k in bits(self.succ[j]):
            if not self.need[k] & ~mask:
                available |= 1 << k
        return mask, available

    def choices(self, available, last=None):
        return 1 << self.forced[last] if last in self.forced else available

    def legal(self, order):
        mask, available, last = 0, self.initial, None
        for j in order:
            if (
                type(j) is not int
                or not 0 <= j < len(self.need)
                or not self.choices(available, last) >> j & 1
            ):
                return False
            mask, available = self.advance(mask, available, j)
            last = j
        return mask == self.full

    def sample(self, rng):
        mask, available, last = 0, self.initial, None
        order = []
        while available:
            last = rng.choice(list(bits(self.choices(available, last))))
            order.append(last)
            mask, available = self.advance(mask, available, last)
        return tuple(order)

    def count(self, cap=100000, states=4096):
        """Capped DP counts DAG paths, not post-proof survivors."""
        require(cap > 0 and states > 0, "invalid count limits")
        visited = 0

        @lru_cache(maxsize=states)
        def count(mask, available, forced):
            nonlocal visited
            if mask == self.full:
                return 1
            visited += 1
            if visited > states:
                raise OverflowError
            total = 0
            for j in bits(forced or available):
                total += count(
                    *self.advance(mask, available, j),
                    1 << self.forced[j] if j in self.forced else 0
                )
                if total > cap:
                    return cap + 1
            return total

        try:
            n = count(0, self.initial, 0)
            return dict(value=min(cap, n), exact=n <= cap, states=visited)
        except (OverflowError, RecursionError):
            return dict(value=None, exact=False, states=visited)
