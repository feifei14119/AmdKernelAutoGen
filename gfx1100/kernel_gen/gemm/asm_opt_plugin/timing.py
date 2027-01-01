"""Translate Design period evidence using verified semantic event identities."""

from math import isclose, isfinite

from asm_opt.core import require
from asm_opt.timing import IssueWindow, TimingContract, TimingEdge


def _calendar(candidate, batch_windows, period):
    row = candidate.get("assessment", {}).get("joint_service", {})
    if row.get("status") != "constructed" or not isclose(
        row.get("period", 0), period, abs_tol=1e-3
    ):
        return {}
    keys, starts = row.get("keys", ()), row.get("starts", ())
    times = dict(zip(map(tuple, keys), starts))
    if len(times) != len(keys) or len(keys) != len(starts) or times.keys() != batch_windows.keys():
        return {}
    for key, (lo, hi, *_) in batch_windows.items():
        t = times[key]
        # The exported proof rounds times. A conflicting calendar cannot
        # strengthen a window, so downgrade the entire witness together.
        if not isfinite(t) or not lo - 1e-3 <= t <= hi + 1e-3:
            return {}
        times[key] = min(hi, max(lo, t))
    return times


def timing_for(mapped):
    c, pipe = mapped.base.cand, mapped.base.pipe
    bound = c["model"]["coreloop"].get("bound", {})
    steps = mapped.doc.get("steps", ())
    if not steps or not bound.get("windows") or not bound.get("period_cycles"):
        return None
    batch, unit = pipe["tiles_per_round"], bound["period_tiles"]
    repeats = bound["repeats"]
    require(unit > 0 and batch == unit * repeats, "invalid Design period")
    if len(steps) % batch:
        return None  # No proven translation across a partial round.
    cycles = bound["period_cycles"]
    rows = bound["windows"]
    index = {tuple(w["id"]): i for i, w in enumerate(rows)}
    require(len(index) == len(rows), "ambiguous Design timing event")

    # Design may compress translated copies. Rebuild a full round first,
    # preserving future tile offsets (modulo would alias prefetch events).
    batch_windows = {}
    for copy in range(repeats):
        for (tag, q, sub), i in index.items():
            key = (tag, q + copy * unit, sub)
            require(key not in batch_windows, "ambiguous translated event")
            w = rows[i]
            batch_windows[key] = (copy * cycles + w["earliest"], copy * cycles + w["latest"],
                                  copy * len(rows) + i, w["span"])
    duration = cycles * repeats
    times = _calendar(c, batch_windows, duration)
    windows = {}
    for step, (start, end) in enumerate(steps):
        lap = step // batch
        offset = lap * duration
        for i in range(start, end):
            key = tuple((mapped.ops[i] or {}).get("event", ()))
            if key not in batch_windows:
                continue
            lo, hi, event, span = batch_windows[key]
            preferred = times.get(key, (lo + hi) / 2)
            windows[i] = IssueWindow(offset + lo, offset + preferred, offset + hi,
                                     lap * len(batch_windows) + event, span)
    if not windows:
        return None

    copies = len(steps) // unit
    edges = []
    for src in range(copies):
        for e in bound.get("edges", ()):
            distance, dst = divmod(src + e["distance"], copies)
            edges.append(TimingEdge(src * len(rows) + index[tuple(e["source"])],
                                    dst * len(rows) + index[tuple(e["target"])],
                                    e["lag"], distance))
    resources = {k: v / batch for k, v in bound.get("services", {}).items()}
    return TimingContract(cycles / unit, len(steps), windows, resources, tuple(edges),
                          "calendar" if times else "bound", copies * len(rows))
