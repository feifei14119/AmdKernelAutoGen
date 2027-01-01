"""Cover the largest cyclic issue holes using complete operand-release sets.

These are geometric opportunities in program order. A gap counts stationary
instructions, not cycles. No register is assumed retired at its last use.
"""

import itertools
from bisect import bisect_right, insort
from collections import defaultdict
from heapq import heappop, heappush

from ..core import require
from ..depctr import DRAIN, _analyse, validate
from ..frontend import _expand_program
from . import anchors, bridge, frontier
from . import generations as g


def cover(bounds, period, cost):
    """Sparse circular cover by distinct jobs with closed integer windows.

    Enumerate the leftmost occupied gap. For a given reach, reserve the
    earliest-deadline job intersecting the reachable prefix; put it as far
    right as possible. A later-deadline reachable job can cover any later
    position vacated by this choice. Unreserved jobs can still be placed
    freely to the right of the cut. The interval objective ignores timing.
    """
    items = sorted((a, b, cost.get(i, 0), i) for i, (a, b) in bounds.items())
    if not items:
        return period, {}
    first = items[0][0]
    stop = min(b for a, b in bounds.values())

    def trial(k):
        for start in range(first, stop + 1):
            q = []
            n = 0
            prev = start
            out = {}
            while True:
                edge = prev + k if out else start
                while n < len(items) and items[n][0] <= edge:
                    _, b, c, i = items[n]
                    heappush(q, (b, c, i))
                    n += 1
                while q and out and q[0][0] <= prev:
                    heappop(q)
                if not q:
                    break
                b, _, i = heappop(q)
                prev = min(edge, b)
                out[i] = prev
                if prev + k >= period + start:
                    return out
        return None

    left = (period + len(items) - 1) // len(items)
    right = period
    while left < right:
        k = (left + right) // 2
        if trial(k) is not None:
            right = k
        else:
            left = k + 1
    return left, trial(left)


def fill(bounds, period, cost, balance):
    _, at = cover(bounds, period, cost)
    if not at:
        return {}
    start = min(at.values())
    pts = sorted(set(at.values())) + [start + period]
    for i in sorted(
        bounds.keys() - at.keys(), key=lambda j: (cost.get(j, 0), bounds[j][1], j)
    ):
        a, b = bounds[i]
        a = max(start, a)
        t = a
        if balance:
            best = 0
            for l, r in itertools.pairwise(pts):
                if r <= a or b <= l:
                    continue
                mid = min(b, max(a, (l + r) // 2))
                gain = (mid - l) * (r - mid)
                if gain > best:
                    best, t = gain, mid
            if best:
                insort(pts, t)
        at[i] = t
    return at


def place(ops, pred, at, uses):
    """Uncross inverted comparable jobs, then prioritize real last uses.

    Along each arc both ends of the feasible interval are nondecreasing.
    Swapping the assigned points of an inversion therefore preserves both
    windows and the geometric cover. Each swap reduces the inversion count
    in the original topological order.
    """
    jobs = set(ops)
    edges = {i: sorted(pred[i] & jobs) for i in ops}
    while True:
        changed = False
        for i, parents in edges.items():
            for j in parents:
                if at[i] < at[j]:
                    at[i], at[j] = at[j], at[i]
                    changed = True
        if not changed:
            break
    remaining = {v: len(readers) for v, readers in uses.items()}
    words = defaultdict(list)
    for v, readers in uses.items():
        for i in readers:
            words[i].append(v)
    groups = defaultdict(set)
    for i in ops:
        groups[at[i]].add(i)
    result = defaultdict(list)
    for k, pool in sorted(groups.items()):

        def priority(i):
            left = [remaining[v] for v in words[i]]
            return (left.count(1), sum(1 / n for n in left), -i)

        while pool:
            ready = [i for i in pool if pool.isdisjoint(edges[i])]
            i = max(ready, key=priority)
            pool.remove(i)
            for v in words[i]:
                remaining[v] -= 1
            result[k].append(i)
    return result


def releases(p, seg):
    """Per-word versions whose next definition is a memory return."""
    consumers = defaultdict(set)
    writer = {}
    for i in reversed(seg):
        x = p.code[i]
        for r in x.writes:
            if x.memory:
                writer[r] = i
            else:
                writer.pop(r, None)
        if g.vector(x):
            for r in x.reads:
                if r in writer:
                    consumers[writer[r], r].add(i)
    return consumers


def layout(w, policy):
    # Keep every existing drain, in relative order. For the shared policy
    # reserve a sufficient cover first, then fill spare positions near the
    # original ones. Re-check the actual emitted CFG independently below.
    slots = list(w.slots)
    if policy not in ("pinned", "repair"):
        pts = anchors.cuts(w, policy)
        if pts is None or len(pts) > len(slots):
            return
        for x in pts:
            slots.remove(min(slots, key=lambda y: abs(y - x)))
        slots = sorted(pts + slots)
    fixed = []
    ids = []
    for k, i in enumerate(w.fixed):
        fixed.extend(j for j, t in zip(w.original, slots) if t == k)
        ids.append(len(fixed))
        fixed.append(i)
    fixed.extend(j for j, t in zip(w.original, slots) if t == len(w.fixed))
    pos = {i: k for k, i in enumerate(fixed)}
    lo = {i: ids[w.lo[i] - 1] + 1 if w.lo[i] else 0 for i in w.ops}
    hi = {i: ids[w.hi[i]] if w.hi[i] < len(ids) else len(fixed) for i in w.ops}
    # A repair candidate need not pay a future VA debt at an *existing*
    # drain. Keep all true register and fence constraints. The rendered
    # CFG determines the necessary additional drains. Recompute on replay.
    for i, d in () if policy == "repair" else w.due.items():
        j = bisect_right(slots, d) - 1
        if j < 0:
            return
        hi[i] = min(hi[i], pos[w.original[j]])
    for i in sorted(w.pred):
        for j in w.pred[i]:
            if i in lo and j in pos:
                lo[i] = max(lo[i], pos[j] + 1)
            elif j in hi and i in pos:
                hi[j] = min(hi[j], pos[i])
            elif i in lo and j in lo:
                lo[i] = max(lo[i], lo[j])
    anchors._tighten(w.ops, hi, w.pred)
    if all(lo[i] <= hi[i] for i in w.ops):
        return fixed, lo, hi


def arrange(p, ids, windows, policy, balance):
    bounds = {}
    offset = 0
    tables = []
    cost = defaultdict(float)
    emitted = set()
    for i in ids:
        if i in emitted:
            continue
        if i in windows:
            seg, w, uses = windows[i]
            row = layout(w, policy)
            if row:
                fixed, lo, hi = row
                for j in w.ops:
                    bounds[j] = (offset + lo[j], offset + hi[j])
                for readers in uses.values():
                    for j in readers:
                        cost[j] += 1 / len(readers)
                tables.append((seg, w, fixed, offset, uses))
                emitted.update(seg)
                offset += len(fixed)
                continue
        if g.vector(p.code[i]):
            bounds[i] = (offset, offset)
        else:
            offset += 1
    if not tables:
        return
    at = fill(bounds, offset, cost, balance)
    order = list(range(len(p.code)))
    for seg, w, fixed, start, uses in tables:
        groups = place(w.ops, w.pred, at, uses)
        row = []
        for k, i in enumerate(fixed, start):
            row.extend(groups[k])
            row.append(i)
        row.extend(groups[start + len(fixed)])
        order[seg.start : seg.stop] = row
    return order


def variants(
    p, loops, *, allowed=None, scopes=(), extra=(), fifo=False, repair=False, limit=8
):
    """Yield independently replayable proposals, bounded across paths.

    Optimize a single static traversal of each path, deduplicating repeated
    instruction IDs. Never cross a partition. With repair=True inserted drains
    may increase final gaps; use remap_loops for the rendered coordinates.
    No timing claim or legal-space completeness follows from the cover.
    """
    if (
        limit <= 0
        or not p.code
        or p.code[0].dep_mode != 2
        or not frontier.sortable(p.code)
        or not g.allocation.direct_versions(p)
    ):
        return
    if any(x.op == "s_waitcnt_depctr" and x.text != DRAIN for x in p.code):
        return
    validate(p, mandatory=True)
    loops = tuple(loops)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    extra = tuple(extra)
    pred = defaultdict(set)
    for e in extra:
        require(
            0 <= e.src < len(p.code)
            and 0 <= e.dst < len(p.code)
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid coverage edge",
        )
        if not e.distance:
            pred[e.dst].add(e.src)
    waits = bridge.wait_view(p, fifo=fifo)
    _, segs = g.ranges(p, loops, allowed, scopes, include_fences=True)
    future = frontier.future_accesses(p)
    all_windows = {
        s.start: (s, w, releases(p, s))
        for s in segs
        if (w := anchors.window(p, s, future, waits, pred))
    }
    seen = set()
    count = 0
    for idx, path in enumerate(loops):
        ids = list(dict.fromkeys(path["positions"]))
        index = {i: k for k, i in enumerate(ids)}
        windows = {
            i: item
            for i, item in all_windows.items()
            if i in index and ids[index[i] : index[i] + len(item[0])] == list(item[0])
        }
        if not windows:
            continue
        for policy in (
            ("pinned", "merge", "area", "repair")
            if repair
            else ("pinned", "merge", "area")
        ):
            for balance in (False, True):
                if count >= limit:
                    return
                order = arrange(p, ids, windows, policy, balance)
                if (
                    not order
                    or order == list(range(len(order)))
                    or tuple(order) in seen
                ):
                    continue
                seen.add(tuple(order))
                z = {
                    "depctr": {
                        "merged_order": order,
                        "moves": {},
                        "limits": {},
                        "arithmetic": True,
                        "anchors": True,
                        "fifo": fifo,
                    }
                }
                if policy == "repair":
                    raw = _expand_program(p.render(order, flat=True))
                    z["guards"] = sorted(_analyse(raw, None, True))
                    z["depctr"]["repair"] = True
                try:
                    q = anchors.replay(
                        p, loops, z, allowed=allowed, scopes=scopes, extra=extra
                    )
                except ValueError:
                    continue
                count += 1
                yield f"anchors_cycle_{idx}_{policy}_{int(balance)}", q, z
