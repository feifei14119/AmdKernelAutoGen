"""Necessary partial-wait checks for TG panels with inactive trailing waves."""

from math import floor
from itertools import accumulate
from .service_schedule import EPS, FIXED

POLICY = "guaranteed-full-packs-v1"


def suffix_table(counts):
    """Cumulative periodic request counts, including negative indices."""
    sums = list(accumulate(counts, initial=0))

    def prefix(end):
        q, r = divmod(end, len(counts))
        return q * sums[-1] + sums[r]

    return lambda first, stop: prefix(stop) - prefix(first)


def uniform(ir, group, slots, plan):
    """Require a common VMEM suffix across all waves using the same immediate.

    A masked trailing vector counts toward the largest possible outstanding
    suffix but not the number of guaranteed younger requests. No physical
    queue depth or instruction encoding limit is assumed.
    """
    from .counter_calendar import events

    steps = ir["phases"]["coreloop"]
    req, waits = events(group, ir["tiles_per_round"], plan, steps, "vmem")
    if not waits:
        return dict(partial=0, conflicts=0)
    layout = {
        tuple(step["id"]): step["access"]
        for step in steps
        if step["op"] == "global_load"
    }
    high = []
    low = []
    finished = []
    period = plan["period"]
    for i in req:
        x = group[i]
        tag, q, s = x.key
        access = layout[tag.split("#")[0], q, s]
        count, tail = divmod(x.count, slots)
        if tail:
            raise ValueError("nonintegral TG issue batch")
        high.append(count)
        if access["scope"] == "tg":
            width = access["width_B"] * 32
            full, extra = divmod(access["payload_B"], width * ir["waves_per_tg"])
            if extra:
                if full + 1 != count:
                    raise ValueError("inconsistent partial panel")
                count = full + int(extra > (ir["waves_per_tg"] - 1) * width)
        low.append(count)
        end = plan["starts"][i] + x.ready
        for name, t in plan["services"][i].items():
            if name not in FIXED:
                end = max(end, t + x.costs[name])
        finished.append(end)
    report = dict(partial=sum(a != b for a, b in zip(high, low)), conflicts=0)
    if not report["partial"]:
        return report
    worst = suffix_table(high)
    guaranteed = suffix_table(low)
    n = len(req)
    covered = max(last for _, last, _, _ in waits) - n
    for v, last, cut, hard in waits:
        if not hard and last <= covered:
            continue
        covered = max(covered, last)
        t = plan["starts"][v]
        first = min(
            j + n * (floor((t + EPS - d) / period) + 1) for j, d in enumerate(finished)
        )
        lower = worst(first, cut + 1) if first <= cut else 0
        upper = guaranteed(last + 1, cut + 1)
        if lower > upper:
            report["conflicts"] += 1
            report.setdefault(
                "example", dict(wait=list(group[v].key), minimum=lower, maximum=upper)
            )
    return report
