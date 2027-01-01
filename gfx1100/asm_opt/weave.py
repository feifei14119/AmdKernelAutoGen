"""Resource-balanced linear extensions of a proven dependency domain."""

from collections import Counter
from .space import bits


def balanced(view, resources, parent):
    """Emit ready nodes only. Rotate resource tie breaks and vary service shares.

    Resource names are opaque equivalence classes. The parent controls all
    ties inside a class. The caller must still certify counters and aliases.
    """
    kinds = list(dict.fromkeys(resources[i] for i in parent))
    count = Counter(resources)
    if len(kinds) < 2:
        return
    seen = {tuple(parent)}
    rank = {j:i for i,j in enumerate(parent)}
    for proportional in (True, False):
        for shift in range(len(kinds)):
            turn = {k:(i-shift) % len(kinds) for i,k in enumerate(kinds)}
            used = Counter()
            order = []
            mask, ready, last = 0, view.initial, None
            while ready:
                def cost(j):
                    kind = resources[j]
                    share = count[kind] if proportional else 1
                    return (used[kind] / share, turn[kind], rank[j])
                last = min(bits(view.choices(ready, last)), key=cost)
                mask, ready = view.advance(mask, ready, last)
                order.append(last)
                used[resources[last]] += 1
            key = tuple(order)
            if key not in seen:
                seen.add(key)
                yield order


def extensions(view):
    """Exhaust only small domains. Cost scales with legal prefixes."""
    def visit(mask, ready, last, path):
        if mask == view.full:
            yield path
        else:
            for j in bits(view.choices(ready, last)):
                yield from visit(*view.advance(mask, ready, j), j, path + [j])
    yield from visit(0, view.initial, None, [])


def slot_layouts(view, code, kinds, parent):
    """Vary backbone resource; dependency windows constrain ideal gap targets.

    Ancestors inherit their consumers' deadlines. Ready masks (including
    atomic groups), not the target gaps, determine legality. Register
    pressure is a tie breaker, never a reason to remove a candidate.
    """
    n = len(parent)
    rank = {v: j for j, v in enumerate(parent)}
    seen = {tuple(parent)}
    counts = Counter(kinds)
    for key in sorted(counts, key=lambda k: -counts[k]):
        slots = counts[key]
        if slots == n or slots < 2:
            continue
        anchors = {i: j for j, i in enumerate(i for i in parent if kinds[i] == key)}
        low, high = [0] * n, [slots] * n
        for i in range(n):
            for j in bits(view.need[i]):
                low[i] = max(low[i], low[j] + (j in anchors))
            if i in anchors:
                low[i] = anchors[i]
        for i in reversed(range(n)):
            for j in bits(view.succ[i]):
                high[i] = min(high[i], high[j] - (i in anchors))
            if i in anchors:
                high[i] = anchors[i]
        # A parent's projected anchor order may itself be infeasible.
        if any(a > b for a,b in zip(low,high)):
            continue
        used = Counter()
        target = {}
        for i in parent:
            k = kinds[i]
            ideal = (2*used[k]+1)*(slots+1)//(2*counts[k])
            target[i] = min(high[i], max(low[i], ideal))
            used[k] += 1
        remaining = Counter(r for x in code for r in x.reads)
        mask, ready, last = 0, view.initial, None
        order = []
        while ready:
            def cost(i):
                released = sum(remaining[r] == 1 for r in code[i].reads)
                return (target[i], i in anchors, high[i], len(code[i].writes)-released, rank[i])
            last = min(bits(view.choices(ready, last)), key=cost)
            mask, ready = view.advance(mask, ready, last)
            remaining.subtract(code[last].reads)
            order.append(last)
        if tuple(order) not in seen:
            seen.add(tuple(order))
            yield order
