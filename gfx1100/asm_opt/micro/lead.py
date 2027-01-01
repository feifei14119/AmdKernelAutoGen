"""Advance consumers of a complete value before a potential source overwrite.

All non-vector events, including full waits, retain relative order. The candidate
generator does not approve a partial wait. Pass its confirmed parent and the
subset from sites() to witness.variants(), which rebuilds *all* CFG obligations.
Neither timing nor a presumed resource retirement order is proof.
"""

from collections import defaultdict

from ..core import require
from ..depctr import DRAIN, validate
from . import anchors, bridge, frontier
from . import generations as g


def links(code, seg):
    consumers = defaultdict(list)
    last = {}
    for i in seg:
        x = code[i]
        if g.vector(x):
            for j in sorted({last[r] for r in x.reads if r in last}):
                if g.vector(code[j]) and all(
                    last.get(r) == j and r in x.reads for r in code[j].writes
                ):
                    consumers[j].append(i)
        for r in x.writes:
            last[r] = i
    return consumers


def demands(code, seg):
    work = []
    wait = None
    prev = []
    dest = set()
    for i in seg:
        x = code[i]
        if x.text == DRAIN:
            if wait is not None:
                yield wait, prev, dest
            prev, work = work, []
            wait = i
            dest = set()
        elif g.vector(x):
            work.append(i)
        elif x.memory and wait is not None:
            dest.update(x.writes)
    if wait is not None:
        yield wait, prev, dest


def targets(code, seg):
    consumers = links(code, seg)
    for wait, ops, dest in demands(code, seg):
        if any(dest.intersection(code[j].writes) for j in ops):
            continue
        need = [u for u in ops if dest.intersection(code[u].reads)]
        if not need:
            continue
        jobs = []
        for u in need:
            v = next(
                (
                    i
                    for i in consumers[u]
                    if not dest.intersection(code[i].reads + code[i].writes)
                ),
                None,
            )
            if v is None:
                break
            jobs.append(v)
        else:
            yield wait, jobs


def sites(p, loops, *, allowed=None, scopes=()):
    """Find waits followed by overwrites whose readers have an earlier use of their result.

    Keep preceding readers at consecutive proposed waits. An unchanged full
    drain ends the chain. The check is intentionally only a necessary filter.
    """
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    _, segments = g.ranges(p, loops, allowed, scopes, include_fences=True)
    out = []
    for seg in segments:
        pending = []
        children = links(p.code, seg)
        for k, prev, dest in demands(p.code, seg):
            pending.extend(prev)
            readers = [u for u in pending if dest.intersection(p.code[u].reads)]
            if (
                readers
                and not any(dest.intersection(p.code[u].writes) for u in pending)
                and all(any(v < k for v in children[u]) for u in readers)
            ):
                out.append(k)
            else:
                pending = []
    return out


def schedule(p, seg, tasks, waits, extra, style):
    code = p.code
    pred = frontier.predecessors(code, seg)
    for i in seg:
        pred[i].update(j for j in extra.get(i, ()) if j in seg)
    cuts = [i for i in seg if bridge.fence(code[i])]
    deadline = {}

    # Complete the register DAG backwards before moving any node. An opaque
    # event or unknown asynchronous crossing rejects the whole attempted pull.
    def pull(k, vs):
        moved = set()
        pending = list(vs)
        while pending:
            i = pending.pop()
            if i in moved or deadline.get(i, i) < k:
                continue
            if not g.vector(code[i]) or any(
                k < j < i and bridge.blocked(p, waits, j, i) for j in cuts
            ):
                return False
            moved.add(i)
            pending.extend(pred[i])
        for i in moved:
            deadline[i] = k
        return True

    successful = []
    for k, vs in tasks:
        if pull(k, vs):
            successful.append((k, vs))
    if not deadline:
        return
    first = None
    prefix = set()
    # Gather the next independent producers to increase the issue distance
    # to their consumers. Sweep additionally advances those consumers, leaving
    # fewer active full-wait intervals in the conservative parent.
    if style in ("gather", "sweep"):
        for k, vs in successful:
            if first is None:
                first = k
            before = [j for i in vs for j in pred[i] if g.vector(code[j]) and j < k]
            if not pull(first, before if style == "gather" else vs):
                first = k
            prefix.update(before)
    order = []
    buckets = defaultdict(list)
    for i, k in deadline.items():
        buckets[k].append(i)
    for j in seg:
        jobs = sorted(buckets.get(j, ()))
        if style == "sweep":
            jobs.sort(key=lambda i: i not in prefix)
        if style == "chain" and jobs:
            start = len(order)
            while start and g.vector(code[order[start - 1]]):
                start -= 1
            pending = set(jobs)
            for i in reversed(range(start, len(order))):
                for t in sorted(pending, reverse=True):
                    if order[i] in pred[t] and not pending.intersection(pred[t]):
                        order.insert(i + 1, t)
                        pending.remove(t)
            jobs = sorted(pending)
        order.extend(jobs)
        if j not in deadline:
            order.append(j)
    return order


def variants(p, loops, *, allowed=None, scopes=(), extra=()):
    if not p.code or p.code[0].dep_mode != 2 or not frontier.sortable(p.code):
        return
    if any(x.op == "s_waitcnt_depctr" and x.text != DRAIN for x in p.code):
        return
    validate(p, mandatory=True)
    extra = tuple(extra)
    loops = tuple(loops)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    _, segments = g.ranges(p, loops, allowed, scopes, include_fences=True)
    jobs = []
    for seg in segments:
        tasks = [(k, vs) for k, vs in targets(p.code, seg) if max(vs) > k]
        if tasks:
            jobs.append((seg, tasks))
    if not jobs:
        return
    waits = bridge.wait_view(p, fifo=False)
    preds = defaultdict(set)
    for e in extra:
        require(
            0 <= e.src < len(p.code)
            and 0 <= e.dst < len(p.code)
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid lead edge",
        )
        if not e.distance:
            preds[e.dst].add(e.src)
    seen = set()
    for style in ("late", "chain", "gather", "sweep"):
        order = list(range(len(p.code)))
        for seg, tasks in jobs:
            if row := schedule(p, seg, tasks, waits, preds, style):
                order[seg.start : seg.stop] = row
        if order == list(range(len(order))) or tuple(order) in seen:
            continue
        seen.add(tuple(order))
        proof = {
            "depctr": {
                "moves": {},
                "limits": {},
                "merged_order": order,
                "arithmetic": True,
                "anchors": True,
                "fifo": False,
            }
        }
        try:
            q = anchors.replay(
                p, loops, proof, allowed=allowed, scopes=scopes, extra=extra
            )
        except ValueError:
            continue
        yield "anchors_lead_consumer_" + style, q, proof
