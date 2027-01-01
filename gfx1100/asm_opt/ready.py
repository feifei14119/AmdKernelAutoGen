"""Shared ready-set expansion. Only gpu_sim advances hardware state."""

from .space import Space, bits


def ready(need, mask):
    return [j for j, pred in enumerate(need) if not (mask >> j & 1 or pred & ~mask)]


def advance(state, code, j, addresses):
    if state is None:
        return None
    child = state.fork()
    child.step(code[j], addresses=addresses.get(str(j)))
    return child


def beam_paths(need, code, initial, width, rng, addresses, stats, policy="tail"):
    space = need if isinstance(need, Space) else Space(need)
    frontier = [(0, (), initial, space.initial)]
    for _ in space.need:
        choices = []
        for mask, order, state, available in frontier:
            for j in bits(space.choices(available, order[-1] if order else None)):
                nxt, after = space.advance(mask, available, j)
                child = advance(state, code, j, addresses)
                rank = child.priority() if child else ()
                if rank and policy == "issue":
                    rank = rank[1], rank[0], rank[2]
                choices.append(((*rank, rng.random()), nxt, order + (j,), child, after))
        stats["expanded"] += len(choices)
        # Diversity is heuristic. Identical remaining DAGs need not have equal timing.
        selected, extra, seen = [], [], set()
        for _, mask, order, state, available in sorted(choices, key=lambda row: row[0]):
            (extra if mask in seen else selected).append((mask, order, state, available))
            seen.add(mask)
        frontier = (selected + extra)[:width]
        stats["beam_dropped"] += len(choices) - len(frontier)
    for _, order, state, _ in frontier:
        yield order, state


def random_order(need, rng):
    seq = []
    mask = 0
    for _ in need:
        j = rng.choice(ready(need, mask))
        seq.append(j)
        mask |= 1 << j
    return tuple(seq)
