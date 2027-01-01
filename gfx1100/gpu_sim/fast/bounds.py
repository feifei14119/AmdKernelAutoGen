"""Separate mandatory issue work from reduced-scoreboard estimates."""
from . import resource_floor


def path_evidence(paths, order, steps, complete_steps=0):
    """Paths are alternatives; count only complete, mandatory timed laps.

    A decoded wave instruction takes at least one issue slot (including a
    dual instruction encoded as one op). Ignore the first issue, all tail
    work, waits beyond issue, and every assumed service/latency for proof.
    The caller must certify the common timed prefix; zero disables it.
    """
    if not paths or not 0 <= complete_steps <= steps:
        raise ValueError("invalid timed prefix")
    floors, reduced, profiles = [], [], []
    for ids, ops, period in paths:
        if not ids or period <= 0:
            raise ValueError("invalid dynamic path")
        seq = [ops[order[i]] for i in ids]
        laps = complete_steps // period
        floors.append(max(0, laps * len(seq) - 1))
        ports = resource_floor(seq, period)
        reduced.append(ports["period"] * steps)
        profiles.append(max(ports["ports"], key=ports["ports"].get))
    return dict(issue_floor=min(floors), model_floor=max(reduced),
                bottleneck=sorted(set(profiles)))
