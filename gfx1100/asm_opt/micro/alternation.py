"""Separate successive input lifetimes without changing the request stream."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from itertools import islice

from ..analysis import cfg, liveness, register_edges
from ..core import require
from ..depctr import DRAIN, validate
from ..isa import registers
from . import allocation, anchors, frontier, loan, relay, rotation
from . import generations as g
from .ordered_loads import _kind


def versions(p, segments, succ, live):
    """Follow complete input tuples, including nonadjacent defining loads.

    A version closes inside one straight segment. Any use reaching an exit,
    another step, a different tuple, or an address pins its old location.
    """
    for seg in segments:
        writers = {}
        groups = {}
        users = defaultdict(set)
        pinned = set()
        for i in seg:
            x = p.code[i]
            # Stop grouping at each logical operand, not each instruction.
            if g.vector(x):
                for arg in x.text.split(",")[1:]:
                    regs = registers(arg)
                    defs = {writers[r] for r in regs if r in writers}
                    if not defs:
                        continue
                    if not regs <= writers.keys() or not regs.isdisjoint(x.writes):
                        pinned.update(defs)
                        continue
                    joined = set.union(*(groups[j] for j in defs))
                    for j in joined:
                        groups[j] = joined
                    for j in defs:
                        users[j].add(i)
            else:
                pinned.update(writers[r] for r in x.reads if r in writers)
            for r in x.writes:
                writers.pop(r, None)
            if (
                g.stream(x)
                and x.memory.endswith(":R")
                and x.writes
                and all(r.startswith("v") and r[1:].isdigit() for r in x.writes)
                and set(x.writes).isdisjoint(x.reads)
            ):
                groups[i] = {i}
                writers.update(dict.fromkeys(x.writes, i))

        for first, group in groups.items():
            if (
                first != min(group)
                or group & pinned
                or not all(users[j] for j in group)
            ):
                continue
            words = [r for j in group for r in p.code[j].writes]
            width = len(words)
            lo = min(int(r[1:]) for r in words)
            regs = {f"v{i}" for i in range(lo, lo + width)}
            if set(words) != regs:
                continue
            sites = sorted(group.union(*(users[j] for j in group)))
            # Reject mixed uses even when inversion would give identical
            # strings. No simultaneous old/new operand at an edited site.
            if any(
                not regs.isdisjoint(p.code[i].writes)
                for i in range(first, sites[-1] + 1)
                if i not in group
            ):
                continue
            if any(
                not regs.isdisjoint(p.code[i].reads)
                for i in range(first, sites[-1] + 1)
                if i not in sites or i in group
            ):
                continue
            if any(regs.intersection(live[k]) for k in succ[sites[-1]]):
                continue
            try:
                for i in sites:
                    allocation.rewrite(p.code[i].text, lo, width, lo)
            except ValueError:
                continue
            yield (lo, width, tuple(sites))


def domain(p, segments):
    require(allocation.direct_versions(p), "masked alternation")
    require(
        all(x.op != "s_waitcnt" or _kind("vm", x) is not None for x in p.code),
        "unknown alternation wait",
    )
    succ, _ = cfg(p)
    live = liveness(p.code, succ)
    _, fresh = rotation._pool(p, live)
    return fresh, list(versions(p, segments, succ, live))


def prove(p, segments, runs):
    """Independent permitted-version check before replay of the schedule."""
    validate(p, mandatory=True)
    fresh, valid = domain(p, segments)
    remaining = set(valid)
    occupied = defaultdict(list)
    for run in runs:
        key = run["lo"], run["width"], tuple(run["sites"])
        require(
            key in remaining and set(loan.regs(run)) <= fresh,
            "unavailable input version",
        )
        remaining.remove(key)
        first, last = key[2][0], key[2][-1]
        for r in loan.regs(run):
            require(
                all(b < first or last < a for a, b in occupied[r]),
                "input lifetime overlap",
            )
            occupied[r].append((first, last))
    require(runs, "empty input version plan")
    base, change = g.recolor(p, runs)
    loan.verify_versions(p, base, runs)
    loan.verify_async(base, rotation.targets(runs))
    return base, change


def conflicts(p):
    """Previous and next readers are inferred over the CFG, not by step parity."""
    for e in register_edges(p.code, cfg(p)[0]):
        result = p.code[e.dst]
        if (
            e.kind == "WAR"
            and g.vector(p.code[e.src])
            and g.stream(result)
            and result.memory.endswith(":R")
        ):
            yield e


def plans(p, segments):
    fresh, valid = domain(p, segments)
    if not fresh or not valid:
        return
    edges = list(conflicts(p))
    by_read, by_write = {}, {}
    for key in valid:
        lo, width, sites = key
        for i in sites:
            x = p.code[i]
            if g.stream(x):
                by_write[i] = key
            else:
                for j in range(lo, lo + width):
                    if f"v{j}" in x.reads:
                        by_read[i, f"v{j}"] = key
    drains = [x.id for x in p.code if x.text == DRAIN]
    before, after = defaultdict(set), defaultdict(set)
    neighbours = defaultdict(set)
    for e in edges:
        u, v = by_read.get((e.src, e.reason)), by_write.get(e.dst)
        if u == v:
            continue
        if u:
            after[u].add(e.dst)
        if v:
            before[v].add(e.dst)
        if u and v:
            neighbours[u].add(v)
            neighbours[v].add(u)

    def rank(i):
        j = bisect_left(drains, i)
        return i - drains[j - 1] if j else len(p.code)

    def assign(priority):
        taken = {}
        reserved = defaultdict(list)
        for key in sorted(
            priority,
            key=lambda key: (
                min(map(rank, priority[key])),
                -len(priority[key]),
                key[2][0],
            ),
        ):
            lo, width, sites = key
            first, last = sites[0], sites[-1]
            blocked = {
                r
                for other in neighbours[key]
                if other in taken
                for r in loan.regs(taken[other])
            }

            def free(j, blocked=blocked, first=first, last=last):
                if j not in fresh or j in blocked:
                    return False
                return all(
                    b < first
                    and bisect_right(drains, b) < bisect_left(drains, first)
                    or last < a
                    and bisect_right(drains, last) < bisect_left(drains, a)
                    for a, b in reserved[j]
                )

            options = (
                k for k in sorted(fresh) if all(free(j) for j in range(k, k + width))
            )
            target = min(
                options, key=lambda k: ((k - lo) % min(width, 4) != 0, k), default=None
            )
            if target is None:
                continue
            run = {"lo": lo, "width": width, "sites": list(sites), "target": target}
            for r in loan.regs(run):
                reserved[r].append((first, last))
            taken[key] = run
        return sorted(taken.values(), key=lambda r: r["sites"][0])

    seen = set()
    for label, priority in (("next", before), ("prior", after)):
        runs = assign(priority)
        key = tuple((r["lo"], r["target"], tuple(r["sites"])) for r in runs)
        if runs and key not in seen:
            seen.add(key)
            yield label, runs


def advance(p, loops, segments, changed, **args):
    """Move just the newly independent request prefixes, not whole arithmetic runs."""
    from collections import deque

    from ..depctr import _effects

    order = list(range(len(p.code)))
    effects = _effects(p.code, order)
    succ, _ = cfg(p)
    # Conservative union, ignoring all partial retirements. Moving a full
    # drain past requests leaves this bound at the end of the run unchanged.
    active = [-1] * len(order)
    active[0] = 0
    todo = deque([0])
    while todo:
        i = todo.popleft()
        add, _, level, _ = effects[i]
        out = active[i] | add if level else 0
        for k in succ[i]:
            if active[k] < 0 or out & ~active[k]:
                active[k] = out | max(active[k], 0)
                todo.append(k)
    pred = defaultdict(set)
    for e in args["extra"]:
        if not e.distance:
            pred[e.dst].add(e.src)
    for seg in segments:
        for i in seg:
            if p.code[i].text != DRAIN or active[i] < 0:
                continue
            first = i
            while first > seg.start and g.vector(p.code[first - 1]):
                first -= 1
            stop = i + 1
            while stop < seg.stop:
                x = p.code[stop]
                if not g.stream(x) or not x.memory.endswith(":R"):
                    break
                if active[i] & effects[stop][1] or i in pred[stop]:
                    break
                first = max(
                    first, 1 + max((j for j in pred[stop] if j < i), default=-1)
                )
                stop += 1
            if first == i or changed.isdisjoint(range(i + 1, stop)):
                continue
            order[first:stop] = [*range(i + 1, stop), *range(first, i + 1)]
    if order == list(range(len(order))):
        return
    proof = {
        "depctr": {
            "merged_order": order,
            "moves": {},
            "limits": {},
            "arithmetic": True,
            "fifo": True,
            "anchors": True,
        }
    }
    try:
        child = anchors.replay(p, loops, proof, **args)
    except ValueError:
        return
    yield "advance", child, proof


def variants(p, loops, *, allowed, scopes, extra, limit=4):
    if (
        not p.code
        or p.code[0].dep_mode != 2
        or not allocation.direct_versions(p)
        or limit <= 0
    ):
        return
    loops, scopes, extra = tuple(loops), tuple(scopes), tuple(extra)
    args = {"allowed": allowed, "scopes": scopes, "extra": extra}
    if not frontier.sortable(p.code) or any(
        x.op == "s_waitcnt" and _kind("vm", x) is None for x in p.code
    ):
        return
    _, segments = g.ranges(p, loops, allowed, scopes, include_fences=True)
    seen = set()
    wars = [(e.src, e.dst) for e in conflicts(p) if not e.distance]
    if not wars:
        return
    for label, runs in plans(p, segments):
        try:
            base, record = prove(p, segments, runs)
        except ValueError:
            continue
        changed = {
            j
            for i, j in wars
            if set(base.code[i].reads).isdisjoint(base.code[j].writes)
        }
        if not changed:
            continue
        streams = (
            advance(base, loops, segments, changed, **args),
            anchors.variants(base, loops, fifo=True, limit=4, **args),
            relay.variants(base, loops, **args),
        )
        for channel in streams:
            for name, q, change in islice(channel, 4):
                if change.get("guards") or q.source in seen:
                    continue
                pos = {j: i for i, j in enumerate(change["depctr"]["merged_order"])}
                if not any(j in changed and pos[i] > pos[j] for i, j in wars):
                    continue
                try:
                    anchors._parent_check(p, change["depctr"]["merged_order"], True)
                    loan.verify_async(q, rotation.targets(runs))
                except ValueError:
                    continue
                seen.add(q.source)
                yield (
                    f"alternate_{label}_{name}",
                    q,
                    dict(change, allocation=record, alternation=True),
                )
                limit -= 1
                if limit <= 0:
                    return
                break
