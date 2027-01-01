"""Stable interleaving of ordinary GLOBAL and indexed DS requests.

No change to either stream's ordered projection, including completion
events. Requests can move in front of another queue's wait, never their own.
"""

import itertools
from collections import defaultdict

from ..analysis import cfg, wait_limits
from ..core import digest, require
from ..depctr import DRAIN, _effects, validate, war_proof
from ..frontend import parse
from ..reorder import versions
from . import allocation, coloring, duplex, frontier, loan, streams
from .generations import vector
from .ladder import _incoming


def lane(x):
    key = streams.stream(x)
    if key:
        return int(key == "lgkm")
    fields = duplex.fields(x)
    if fields and 63 in fields:
        return int(fields[0] == 63)
    return None


def parts(p, loops, allowed, scopes):
    require(
        allocation.direct_versions(p) and frontier.sortable(p.code), "unsupported braid"
    )
    for span, seed in duplex.regions(p, loops, allowed, scopes):
        a = span.start
        for i in span:
            if p.code[i].op == "s_waitcnt" and lane(p.code[i]) is None:
                if a < i:
                    yield range(a, i)
                a = i + 1
        if a < span.stop:
            yield range(a, span.stop)


def projections(code, seq):
    fixed = []
    lanes = [[], []]
    memory = []
    for i in seq:
        key = lane(code[i])
        if key is not None:
            lanes[key].append(i)
        if code[i].memory:
            memory.append(i)
        else:
            fixed.append(i)
    return fixed, lanes, memory


def _queue_proof(p, q, seq, edited):
    # Compare exact parent IDs in every possible incoming FIFO rank,
    # including joins and backedges. Do not use the opposite FIFO's age.
    for k, key in enumerate(duplex.COUNTERS):
        before = _incoming(p, key, indexed_writes=True)
        after = _incoming(q, key, indexed_writes=True)
        for j in edited:
            i = seq[j]
            if lane(p.code[i]) != k:
                continue
            old = before.get(i)
            new = after.get(j)
            require(
                old is not None
                and new is not None
                and tuple(frozenset(seq[x] for x in rank) for rank in new) == old,
                "braid FIFO rank drift",
            )

    # Protect addresses as well as store data. Mode 2 retains VM_VSRC
    # on VALU and transitions between ordinary VM and indexed DS. Guide
    # §5.4.1.3. Check every reachable path until release, even outside
    # the edited region. Unknown requests are not release witnesses.
    succ = cfg(q)[0]
    for x in q.code:
        key = streams.stream(x)
        if not key:
            continue
        held = {r for r in x.reads if r.startswith("v")}
        todo = list(succ[x.id])
        seen = set()
        while todo and held:
            i = todo.pop()
            if i in seen:
                continue
            seen.add(i)
            y = q.code[i]
            if (
                vector(y)
                or wait_limits(y).get(key) == 0
                or streams.stream(y) not in (None, key)
            ):
                continue
            require(held.isdisjoint(y.writes), "pending request source")
            todo.extend(succ[i])


def replay(p, loops, edit, *, allowed, scopes, extra=()):
    validate(p, mandatory=True)
    require(
        set(edit) == {"parent", "order"} and edit["parent"] == digest(p.source),
        "braid parent drift",
    )
    code = p.code
    ids = list(range(len(code)))
    seq = edit["order"]
    require(
        isinstance(seq, list)
        and all(type(i) is int for i in seq)
        and sorted(seq) == ids,
        "bad braid order",
    )
    pos = {i: j for j, i in enumerate(seq)}
    require(
        all(
            e.src in pos
            and e.dst in pos
            and (
                e.distance > 0
                or e.distance == 0
                and e.src < e.dst
                and pos[e.src] < pos[e.dst]
            )
            for e in extra
        ),
        "braid operator edge",
    )
    edited = set()
    pending = {i for i in ids if pos[i] != i}
    scopes = tuple(map(frozenset, scopes))
    for s in scopes:
        require(
            all(0 <= i < len(code) for i in s) and {seq[i] for i in s} == s,
            "braid scope drift",
        )
    for span in parts(p, loops, allowed, scopes):
        if pending.isdisjoint(span):
            continue
        row = seq[span.start : span.stop]
        require(sorted(row) == list(span), "escaped braid region")
        a, b, c = projections(code, span)
        x, y, z = projections(code, row)
        require(a == x and b == y and c != z, "not an independent request merge")
        require(
            versions(code, span) == versions(code, row)
            and all(
                pos[i] < pos[j]
                for j, pred in frontier.predecessors(code, span).items()
                for i in pred
            ),
            "braid register drift",
        )
        edited.update(span)
        pending.difference_update(span)
    require(not pending and ids != seq, "inactive braid")
    streams.stream_order(code, ids, seq)
    q = parse(p.render(seq, flat=True))
    require(
        cfg(p) == cfg(q)
        and q.labels == p.labels
        and q.boundaries == p.boundaries
        and [x.text for x in q.code] == [code[i].text for i in seq],
        "braid control drift",
    )
    # Final concrete CFG, not a cached rank estimate. Validate every
    # potential return and every old LDS store source through backedges.
    _queue_proof(p, q, seq, edited)
    loan.verify_async(q, range(256))
    return q


def _hazards(p):
    effects = _effects(p.code, range(len(p.code)))
    full = {x.id for x in p.code if x.text == DRAIN}
    pending, _ = coloring.propagation(cfg(p)[0], [a for a, *_ in effects], full)
    masks = {i: pending[i] for i in full}
    for row in war_proof(p):
        for w in row["witnesses"]:
            i = w["wait"]
            masks[i] = masks.get(i, 0) | sum(1 << (256 + r) for r in w["sources"])
    return effects, masks


def _domain(code, s, extra, hazards):
    fixed, lanes, mem = projections(code, s)
    if not all(any(code[i].memory for i in row) for row in lanes):
        return
    slots = sorted(lanes[0] + lanes[1])
    loc = {i: (k, n + 1) for k, row in enumerate(lanes) for n, i in enumerate(row)}
    pred = frontier.predecessors(code, s)
    # Retain fixed event order, even for a single-counter wait which
    # can move through requests from the opposite lane.
    for i, j in itertools.pairwise(fixed):
        pred[j].add(i)
    effects, masks = hazards
    for i in s:
        if i in masks:
            for j in mem:
                if j > i and effects[j][1] & masks[i]:
                    pred[j].add(i)
        pred[i].update(j for j in extra.get(i, ()) if j in s)
    lo = dict.fromkeys(slots, s.start)
    hi = dict.fromkeys(slots, s.stop - 1)
    need = {i: [0, 0] for i in slots}
    for j, ps in pred.items():
        for i in ps:
            if i in loc and j in loc:
                k, n = loc[i]
                need[j][k] = max(need[j][k], n)
            elif j in loc:
                lo[j] = max(lo[j], i + 1)
            elif i in loc:
                hi[i] = min(hi[i], j - 1)
    # Only local issue→wait pairs receive optimization credit. Incoming
    # queue ranks and cross-step distances are not search objectives.
    weights = defaultdict(int)
    for k, row in enumerate(lanes):
        queue = []
        for i in row:
            if code[i].memory:
                queue.append(i)
            else:
                n = duplex.fields(code[i])[k]
                count = max(0, len(queue) - n)
                for j in queue[:count]:
                    weights[j] -= 1
                weights[i] += count
                del queue[:count]
    return slots, lanes, mem, lo, hi, need, weights


def _plan(code, domain, spread):
    slots, lanes, mem, lo, hi, need, weights = domain
    # A state is the two consumed prefixes plus last memory lane.
    # Keep only the best path ending at that state. Minimize lane changes
    # for equal objective, then prefer minimal movement.
    best = {(0, 0, -1): ((0, 0, 0, 0), ())}
    for slot in slots:
        nxt = {}
        for (a, b, last), (cost, prior) in best.items():
            for k, n in enumerate((a, b)):
                if n == len(lanes[k]):
                    continue
                i = lanes[k][n]
                if not lo[i] <= slot <= hi[i] or need[i][0] > a or need[i][1] > b:
                    continue
                request = bool(code[i].memory)
                idle = (
                    abs((a + (k == 0)) * len(lanes[1]) - (b + (k == 1)) * len(lanes[0]))
                    if request
                    else 0
                )
                switch = int(request and last not in (-1, k))
                lead = weights[i] * (slot - i)
                inc = (
                    (idle, -lead, switch, abs(slot - i))
                    if spread
                    else (-lead, switch, idle, abs(slot - i))
                )
                key = (a + (k == 0), b + (k == 1), k if request else last)
                value = tuple(x + y for x, y in zip(cost, inc)), (*prior, i)
                if key not in nxt or value < nxt[key]:
                    nxt[key] = value
        best = nxt
    if not best:
        return
    _, order = min(best.values())
    if [i for i in order if code[i].memory] == mem:
        return
    return dict(zip(slots, order))


def variants(p, loops, *, allowed, scopes, extra=(), limit=2):
    if limit <= 0 or not p.code or p.code[0].dep_mode != 2 or len(p.code) > 8192:
        return
    loops = tuple(loops)
    scopes = tuple(map(frozenset, scopes))
    extra = tuple(extra)
    validate(p, mandatory=True)
    hazards = _hazards(p)
    pred = defaultdict(set)
    for e in extra:
        if not e.distance:
            pred[e.dst].add(e.src)
    domains = []
    for s in parts(p, loops, allowed, scopes):
        if (
            len(s) <= 512
            and (d := _domain(p.code, s, pred, hazards))
            and len(d[0]) <= 128
        ):
            domains.append(d)
    ids = list(range(len(p.code)))
    seen = {tuple(ids)}
    for style in ("lead", "spread"):
        order = ids.copy()
        gain = 0
        for d in domains:
            plan = _plan(p.code, d, style == "spread")
            if plan:
                for j, i in plan.items():
                    order[j] = i
                    gain += d[-1].get(i, 0) * (j - i)
        # A balanced merge alone is not worth a net loss of static
        # request-to-wait opportunities. This is not a latency proof.
        if gain < 0 or tuple(order) in seen:
            continue
        seen.add(tuple(order))
        edit = {"parent": digest(p.source), "order": order}
        try:
            q = replay(p, loops, edit, allowed=allowed, scopes=scopes, extra=extra)
        except ValueError:
            continue
        yield style, q, edit
        limit -= 1
        if not limit:
            return
