"""Local input version coloring for fixed memory streams in Mode 2.

Search uses gaps in the physical use lists. Only the separate CFG checks can
authorize an assignment. No bound on issue, latency or retirement is assumed.
"""

from bisect import bisect_left, bisect_right
from itertools import accumulate
import re

from ..analysis import cfg, liveness
from ..core import require
from ..depctr import DRAIN, validate
from ..isa import registers
from . import allocation, generations as g, loan
from .ordered_loads import _kind


def _vg(regs):
    return {int(r[1:]) for r in regs if re.fullmatch(r"v[0-9]+", r)}


def targets(runs):
    return {v for run in runs for v in loan.regs(run)}


def borrowed(p, runs):
    """Recompute from actual operands. Never trust a proof's family name."""
    mask = {f"v{v}" for v in targets(runs)}
    return any(mask.intersection(registers(x.text)) for x in p.code)


def _pool(p, live):
    reads, returns, used = set(), set(), set()
    reserved = set(range(3)) | _vg(live[0])
    for x in p.code:
        regs = _vg(registers(x.text))
        used.update(regs)
        if g.vector(x):
            reads.update(_vg(x.reads))
            reserved.update(_vg(x.writes))
        elif g.stream(x) and x.memory in ("global:R", "ds:R"):
            reserved.update(_vg(x.reads))
            returns.update(_vg(x.writes))
        else:
            # Never borrow addresses, store payloads or opaque operands.
            reserved.update(regs)
    declarations = re.findall(allocation.COUNT, p.source)
    if len(declarations) != 1 or not max(used, default=-1) < int(declarations[0][1]) <= 256:
        return set(), set()
    return (reads & returns) - reserved, set(range(256)) - used - reserved


def _versions(p, loops, segments):
    owners = {i: seg for seg in segments for i in seg}
    for lo, width, sites, end in allocation.versions(p, loops):
        seg = owners.get(sites[0])
        if seg and sites[-1] in seg and all(
            g.stream(p.code[i]) for i in range(sites[0], end + 1)
        ):
            yield lo, width, sites, end, seg


def plans(p, loops, segments):
    """Try whole dead tuples alone and in combination with unused registers."""
    if not allocation.direct_versions(p):
        return
    succ, _ = cfg(p)
    live = liveness(p.code, succ)
    donors, unused = _pool(p, live)
    if not donors:
        return
    versions = list(_versions(p, loops, segments))
    if not versions:
        return
    out = {s: _vg(set().union(*(live[j] for j in succ[s.stop - 1]))) for s in segments}
    uses = [[] for _ in range(256)]
    for x in p.code:
        for r in _vg(registers(x.text)):
            uses[r].append(x.id)
    work = list(accumulate((int(g.vector(x)) for x in p.code), initial=0))
    drains = list(accumulate((int(x.text == DRAIN) for x in p.code), initial=0))

    def color(pool, lookahead):
        timeline = [row.copy() for row in uses]
        taken = set()
        runs = []
        for lo, width, sites, end, seg in versions:
            start, last = sites[0], sites[-1]
            if not taken.isdisjoint(range(start, end + 1)):
                continue

            def previous(r):
                pos = bisect_left(timeline[r], start)
                return timeline[r][pos - 1] if pos else -1

            old = range(lo, lo + width)
            prior = max(map(previous, old))
            reuse = prior in seg and g.vector(p.code[prior])
            # A first definition in this segment may itself block an early
            # refill. Moving it away can release its successor as well.
            following = len(p.code)
            if lookahead:
                for r in old:
                    k = bisect_right(timeline[r], last)
                    if k < len(timeline[r]):
                        following = min(following, timeline[r][k])
            refill = following in seg and g.stream(p.code[following])
            if not (reuse or refill):
                continue
            free = {}
            for r in pool:
                events = timeline[r]
                cut = bisect_left(events, start)
                prev = events[cut - 1] if cut else -1
                nxt = events[cut] if cut < len(events) else len(p.code)
                if nxt <= last or not (reuse and prev < prior or refill and nxt > following):
                    continue
                if nxt >= seg.stop:
                    if r in out[seg]:
                        continue
                elif not g.stream(p.code[nxt]):
                    # A read before the next return makes this a live-through value.
                    continue
                if prev >= 0 and drains[prev] == drains[start]:
                    continue
                if nxt < len(p.code) and drains[last] == drains[nxt]:
                    continue
                free[r] = (work[start] - work[max(prev, 0)], work[nxt] - work[last])

            def choices():
                for j in free:
                    span = range(j, j + width)
                    if all(r in free for r in span):
                        before = min(free[r][0] for r in span)
                        after = min(free[r][1] for r in span)
                        bank = (j - lo) % min(width, 4) == 0
                        yield (min(before, after), before + after, bank, -j), j

            _, target = max(choices(), default=(None, None))
            if target is None:
                continue
            # The next definition may reuse the slot just relinquished. Apply
            # edits in the same order in the source, inverse and binary replay.
            for r in old:
                moved = [i for i in sites if i in timeline[r]]
                timeline[r] = [i for i in timeline[r] if i not in moved]
                timeline[target + r - lo].extend(moved)
                timeline[target + r - lo].sort()
            taken.update(range(start, end + 1))
            runs.append(dict(lo=lo, width=width, target=target, sites=sites))
        return runs

    for label, pool, lookahead in (
        ("rotate", donors | unused, False),
        ("rotate_next", donors | unused, True),
        ("rotate_local", donors, False),
    ):
        runs = color(pool, lookahead)
        if targets(runs) & donors:
            yield label, runs


def prove(p, loops, segments, runs):
    """Prove a supplied substitution independently of the coloring heuristic."""
    validate(p, mandatory=True)
    require(all(x.op != "s_waitcnt" or _kind("vm", x) is not None for x in p.code),
            "ambiguous rotation wait")
    require(allocation.direct_versions(p), "masked rotation")
    succ, _ = cfg(p)
    live = liveness(p.code, succ)
    donors, unused = _pool(p, live)
    used = targets(runs)
    require(used & donors and used <= donors | unused, "unsafe rotation pool")
    valid = {(lo, w, tuple(sites)): end for lo, w, sites, end, _ in _versions(p, loops, segments)}
    previous = -1
    for run in runs:
        key = run["lo"], run["width"], tuple(run["sites"])
        require(key in valid and key[2][0] > previous, "incomplete local version")
        require(set(loan.regs(run)).isdisjoint(range(key[0], key[0] + key[1])), "self overlap")
        previous = valid[key]

    base, change = g.recolor(p, runs)
    validate(base, mandatory=True)
    loan.verify_versions(p, base, runs)
    updated = liveness(base.code, succ)
    # Recheck actual holes on the fully substituted program. A dead old
    # definition can still be an asynchronous write, checked below.
    for run in runs:
        sites = run["sites"]
        mask = {f"v{v}" for v in loan.regs(run)}
        for i in range(sites[0], sites[-1] + 1):
            if i not in sites:
                x = base.code[i]
                require(mask.isdisjoint(x.reads + x.writes), "overlapping rotation")
        require(all(mask.isdisjoint(updated[j]) for j in succ[sites[-1]]),
                "rotation still live")
    for seg in segments:
        for cut in (seg.start, *succ[seg.stop - 1]):
            require(live[cut] == updated[cut], "rotation changed boundary liveness")
    loan.verify_async(base, used)
    return base, change
