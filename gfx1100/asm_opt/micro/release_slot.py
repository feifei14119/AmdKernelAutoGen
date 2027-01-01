"""Move a VA wait earlier around fixed synchronization and arithmetic.

Only the existing VA guard stream may move. The arithmetic, requests,
ordinary waits and barriers retain their exact relative order on all paths.
The new partial-wait witnesses must exist in the final CFG.
"""

from ..core import digest, require
from . import barrier_slot as slot
from .generations import vector
from .sync import BARRIER


def replay(p, loops, edit, *, allowed, scopes, extra=()):
    require(
        isinstance(edit, dict)
        and set(edit) == {"parent", "order"}
        and edit["parent"] == digest(p.source),
        "release parent drift",
    )
    domain = slot._domain(p, loops, allowed, scopes, extra, early_va=True)
    return slot._verify(p, edit["order"], *domain)


def _plans(code, slots):
    # Every guard moves left within its own interval. Try synchronizations
    # separately so one failed causal proof need not veto unrelated shifts.
    for kind in (BARRIER, "s_waitcnt"):
        cuts = {}
        for i, (lo, _) in slots.items():
            cut = next((j for j in range(i - 1, lo - 1, -1) if code[j].op == kind), None)
            if cut is not None:
                cuts[i] = [cut] + [
                    j for j in range(cut - 1, lo - 1, -1) if vector(code[j])
                ]
        if not cuts:
            continue
        for depth in (1, 0, 2, -1):
            yield kind + "_" + str(depth), {
                i: choices[min(depth, len(choices) - 1)] for i, choices in cuts.items()
            }
    for n in (1, 2):
        yield "left_" + str(n), {i: max(i - n, lo) for i, (lo, _) in slots.items()}


def variants(p, loops, *, allowed, scopes, extra=(), limit=5):
    if limit <= 0:
        return
    try:
        domain = slot._domain(p, loops, allowed, scopes, extra, early_va=True)
    except ValueError:
        return
    slots = domain[1]
    if not slots:
        return
    seen = set()
    parent = digest(p.source)
    for label, moves in _plans(p.code, slots):
        key = tuple(sorted(moves.items()))
        if key in seen:
            continue
        seen.add(key)
        ids = list(range(len(p.code)))
        for i, j in key:
            ids.insert(j, ids.pop(i))
        edit = {"parent": parent, "order": ids}
        try:
            child = slot._verify(p, ids, *domain)
        except ValueError:
            continue
        yield label, child, edit
        limit -= 1
        if not limit:
            return
