"""Bounded, deterministic sharing of proposal budgets across lazy sources."""

from collections import deque


def round_robin(sources):
    pending = deque(iter(s) for s in sources)
    while pending:
        it = pending.popleft()
        try:
            item = next(it)
        except StopIteration:
            continue
        pending.append(it)
        yield item


def shape(order, fixes):
    """Bucket by edit geometry, not by producer or opcode."""
    if fixes:
        return ("patch", tuple(sorted(map(int, fixes))))
    moved = [abs(j-i) for i, j in enumerate(order) if i != j]
    return ("order", len(moved).bit_length(), max(moved, default=0).bit_length())
