"""Streaming topological enumeration with prefix reuse and bounded representatives."""

from functools import lru_cache
from time import process_time
from ..core import require
from ..ready import ready
from gpu_sim.fast import State


def enumerate_window(need, ops, limit, *, keep=32, initial=None, deadline=None):
    """Exact only for this DAG and local issued/drained time, never for a loop."""
    n = len(need)
    require(0 < n <= 256 and n == len(ops) and keep > 0 and limit > 0, "invalid window")
    require(all(0 <= mask < 1 << i for i, mask in enumerate(need)), "non-forward constraints")
    end = (1 << n) - 1
    picks = {}
    visits = leaves = 0
    best = None
    ties = 0
    reason = "complete"
    order = [0] * n

    @lru_cache(maxsize=8192)
    def choices(mask):
        return ready(need, mask)

    def visit(mask, depth, s, last, changes, first):
        nonlocal visits, leaves, best, ties, reason
        if leaves >= limit:
            reason = "limit"
            return False
        if deadline is not None and visits % 1024 == 0 and process_time() >= deadline:
            reason = "cpu"
            return False
        visits += 1
        if mask == end:
            leaves += 1
            score = max(s.clock, s.tail)
            if best is None or score < best:
                best = score
                ties = 0
            ties += score == best
            # Keep the fastest representative of different run structures.
            key = first, last, changes
            if key not in picks or score < picks[key][0]:
                picks[key] = (score, tuple(order))
            return True
        for j in choices(mask):
            order[depth] = j
            child = s.fork()
            child.step(ops[j])
            port = ops[j].port
            if not visit(
                mask | 1 << j,
                depth + 1,
                child,
                port,
                changes + int(depth > 0 and last != port),
                port if depth == 0 else first,
            ):
                return False
        return True

    complete = visit(0, 0, initial or State(), None, 0, None)
    return dict(
        complete=complete,
        stop=reason,
        leaves=leaves,
        nodes=visits,
        best=best,
        ties=ties,
        representatives=sorted(picks.values())[:keep],
    )
