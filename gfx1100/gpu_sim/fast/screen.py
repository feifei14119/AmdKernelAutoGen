"""Two-pass advisory cost for already compiled paths. No legality or pruning."""

from . import State
from ..profile import check


def estimate(code, steps=1):
    """Carry the first lap into one measured lap, without claiming convergence.

    The caller certifies the dynamic path and step count. For close costs,
    asynchronous tails or variable loop paths, retain alternatives for replay.
    """
    check(isinstance(code, (list, tuple)) and code and type(steps) is int and steps > 0, "invalid loop")
    state = State()
    for op in code:
        state.step(op)
    first = state.clock
    for op in code:
        state.step(op)
    return (state.clock - first) / steps
