"""Free complete consumers for execution after a dependency-counter cut.

Candidate selection only. Independent replay must prove the entire renamed
program, including segment boundaries, pending requests and back edges.
"""

from collections import defaultdict

from ..depctr import DRAIN, mask
from . import frontier, generations as g, loan, rotation


def inputs(p, loops, segments):
    """Group local returns by the consumer blocked on their future reuse."""
    owners = defaultdict(dict)
    for lo, width, sites, _, seg in rotation._versions(p, loops, segments):
        for i in sites:
            if not g.vector(p.code[i]):
                continue
            for r in range(lo, lo + width):
                old = owners[i].get(r)
                if old is None or width < old[1]:
                    owners[i][r] = (lo, width, tuple(sites))
    hazards = frontier.future_accesses(p)
    for seg in segments:
        if not any(p.code[i].text == DRAIN for i in seg):
            continue
        future = hazards[seg.stop - 1]
        groups = []
        for i in seg:
            if i not in owners:
                continue
            x = p.code[i]
            if mask(x.text.split(",")[0]) & future:
                continue
            hit = mask(x.text) & (future >> 256)
            if not hit:
                continue
            regs = [r for r in owners[i] if hit & (1 << r)]
            if len(regs) != hit.bit_count():
                continue
            group = frozenset(owners[i][r] for r in regs)
            if group:
                groups.append(group)
        if groups:
            yield seg, groups


def assign(groups, free, aligned):
    """Buy all missing inputs of one use at a time. Prefer reuse and small sets."""
    selected = {}
    while groups:

        def cost(group):
            new = group.difference(selected)
            return sum(v[1] for v in new), -sum(len(v[2]) for v in new)

        group = min(groups, key=cost)
        groups.remove(group)
        pending = {}
        room = free.copy()
        for value in sorted(group.difference(selected)):
            lo, width, sites = value
            possible = [r for r in room if all(k in room for k in range(r, r + width))]
            if aligned:
                possible = [r for r in possible if (r - lo) % 4 == 0]
            if not possible:
                break
            target = min(possible)
            pending[value] = dict(lo=lo, width=width, sites=list(sites), target=target)
            room.difference_update(range(target, target + width))
        else:
            selected.update(pending)
            free = room
    return sorted(selected.values(), key=lambda x: x["sites"][0])


def plans(p, loops, segments):
    from ..analysis import cfg, liveness

    _, free = rotation._pool(p, liveness(p.code, cfg(p)[0]))
    if not free:
        return
    cohorts = list(inputs(p, loops, segments))
    if not cohorts:
        return
    for aligned in (True, False):
        for offset in range(min(2, len(cohorts))):
            runs = []
            for _, groups in cohorts[offset::2]:
                runs.extend(assign(groups.copy(), free, aligned))
            if runs:
                yield f"shelter_{int(aligned)}_{offset}", runs


def place(layout, code, front):
    """Reserve independent work behind the last cut, fill earlier waits first."""
    from .bridge import fence
    from bisect import bisect_right

    ops, fixed, drains, lo, hi, pred = layout
    # A wait can be hidden by consumers from the previous release. Don't
    # force an early consumer to wait for unrelated outstanding returns.
    releases = sorted({lo[i] for i in ops} | {len(fixed)})
    stops = [k for k, i in enumerate(fixed) if fence(code[i])]
    used = set()
    assigned = {}
    buckets = defaultdict(list)
    for i in ops:
        start = lo[i]
        if hi[i] > drains[-1]:
            start = max(start, drains[-1] + 1)
        start = max([start] + [assigned[j] for j in pred[i] if j in assigned])
        if start > hi[i]:
            return
        nxt = bisect_right(releases, start)
        end = min(hi[i], releases[nxt] - 1 if nxt < len(releases) else hi[i])
        gates = [k for k in stops if start < k <= end]
        at = gates[-1] if gates else end
        if front and start not in used:
            at = start
        used.add(start)
        assigned[i] = at
        buckets[at].append(i)
    seq = []
    for k, j in enumerate(fixed):
        seq.extend(buckets[k])
        seq.append(j)
    return seq + buckets[len(fixed)]


def prove(p, loops, segments, runs):
    """Reconstruct full local definitions and independent physical lifetimes."""
    from ..analysis import cfg, liveness
    from ..core import require

    _, free = rotation._pool(p, liveness(p.code, cfg(p)[0]))
    require(runs and rotation.targets(runs) <= free, "unavailable shelter register")
    valid = {
        (lo, w, tuple(sites)): end
        for lo, w, sites, end, _ in rotation._versions(p, loops, segments)
    }
    previous = -1
    for run in runs:
        key = run["lo"], run["width"], tuple(run["sites"])
        require(key in valid and key[2][0] > previous, "incomplete shelter version")
        previous = valid[key]
    child, change = g.recolor(p, runs)
    loan.verify_versions(p, child, runs)
    loan.verify_async(child, rotation.targets(runs))
    return child, change
