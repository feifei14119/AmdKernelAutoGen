"""Joint arithmetic scheduling and full VA release point selection.

All non-vector events except full VA guards retain their exact order.
An event gap is indexed by the number of stationary events already issued.
Physical deadlines and weighted opportunities are proposals only.
"""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass

from ..core import require
from ..depctr import DRAIN, mask, validate
from ..frontend import parse
from ..reorder import versions
from . import allocation, bridge, loan, rotation
from . import frontier as f
from . import generations as g


@dataclass
class Window:
    ops: list
    fixed: list
    original: list
    slots: list
    pred: dict
    lo: dict
    hi: dict
    due: dict


def window(p, s, future, waits, extra):
    code = p.code
    ops = [i for i in s if g.vector(code[i])]
    fixed = [i for i in s if not g.vector(code[i]) and code[i].text != DRAIN]
    original = [i for i in s if code[i].text == DRAIN]
    if not ops or not any(code[i].memory for i in fixed):
        return None
    slots = [bisect_left(fixed, i) for i in original]
    pred = f.predecessors(code, s)
    for i in s:
        pred[i].update(j for j in extra.get(i, ()) if j in s)
    for i in fixed:
        if bridge.fence(code[i]):
            for j in ops:
                if bridge.blocked(p, waits, i, j):
                    pred[max(i, j)].add(min(i, j))
    ix = {i: k for k, i in enumerate(fixed)}
    n = len(fixed)
    lo = dict.fromkeys(ops, 0)
    hi = dict.fromkeys(ops, n)
    for i in s:
        for j in pred[i]:
            if i in lo and j in ix:
                lo[i] = max(lo[i], ix[j] + 1)
            elif j in hi and i in ix:
                hi[j] = min(hi[j], ix[i])
            elif i in lo and j in lo:
                lo[i] = max(lo[i], lo[j])
    _tighten(ops, hi, pred)
    need = {}
    for j in fixed:
        x = code[j]
        if x.memory:
            effect = mask(x.text)
            if not x.memory.endswith(":W"):
                effect |= mask(x.text.split(",")[0]) << 256
            need[j] = effect
    due = {}
    for i in ops:
        text = code[i].text
        touches = mask(text.split(",")[0]) | (mask(text) << 256)
        # First local WAR/WAW or RAW conflict. A tail may also reach a
        # conflicting access through a different successor, including a loop.
        for j, effect in need.items():
            if j > i and effect & touches:
                due[i] = ix[j]
                break
        else:
            if future[s.stop - 1] & touches:
                due[i] = n
    return Window(ops, fixed, original, slots, pred, lo, hi, due)


def _tighten(ops, hi, pred):
    for i in reversed(ops):
        for j in pred[i]:
            if j in hi:
                hi[j] = min(hi[j], hi[i])


def cuts(w, policy):
    # A guard can serve several readers even when an older placement
    # previously separated them. First cover every obligatory interval.
    pts = []
    for i, d in sorted(w.due.items(), key=lambda kv: kv[1]):
        if not pts or pts[-1] < w.lo[i]:
            pts.append(d)
    head = 0 if policy == "entry" else min(w.slots, default=None)
    if head is not None and (not pts or policy != "merge" and pts[0] > head):
        pts.insert(0, head)
    if policy == "close" and len(w.fixed) in w.due.values() and pts[-1] == len(w.fixed):
        # A release protecting a later successor can be moved up to
        # the final necessary arrival. Leave room for independent work.
        pts[-1] = max(w.lo[i] for i, d in w.due.items() if d == len(w.fixed))
        pts = sorted(set(pts))
    if policy in ("tail", "area"):
        candidates = set(w.due.values()) - set(pts)

        def gain(k):
            prev = max((x for x in pts if x < k), default=-1)
            changes = [
                min(k, w.hi[i]) - prev
                for i, d in w.due.items()
                if d >= k
                and w.lo[i] <= k
                and w.hi[i] > prev
                and not any(k < x <= d for x in pts)
            ]
            return sum(changes)

        choices = [(v, k) for k in candidates if (v := gain(k)) > 0]
        if choices:
            pts.append(
                max(choices, key=lambda a: a[::-1] if policy == "tail" else a)[1]
            )
    if len(pts) > len(w.slots) + 1:
        return None
    return sorted(pts)


def _layout(w, points):
    events = []
    drains = []
    ids = []
    for k in range(len(w.fixed) + 1):
        if k in points:
            drains.append(len(events))
            events.append(None)
        if k < len(w.fixed):
            ids.append(len(events))
            events.append(w.fixed[k])
    lo = {i: ids[w.lo[i] - 1] + 1 if w.lo[i] else 0 for i in w.ops}
    hi = {i: ids[w.hi[i]] if w.hi[i] < len(ids) else len(events) for i in w.ops}
    for i, d in w.due.items():
        k = bisect_right(points, d) - 1
        if k < 0:
            return None
        hi[i] = min(hi[i], drains[k])
    _tighten(w.ops, hi, w.pred)
    if any(lo[i] > hi[i] for i in w.ops):
        return None
    return w.ops, events, drains, lo, hi, w.pred


def place(layout, style):
    if style == "pack":
        return bridge.place(layout, "early")
    ops, events, drains, lo, hi, pred = layout
    by = defaultdict(list)
    for i in ops:
        by[bisect_left(drains, hi[i])].append(i)
    target = {}
    for k, jobs in by.items():
        first = drains[k - 1] + 1 if k else 0
        stop = drains[k] if k < len(drains) else len(events)
        for rank, j in enumerate(jobs):
            a = max(first, lo[j])
            b = min(stop, hi[j])
            if style == "lead":
                at = a
            elif style == "exit":
                at = a + (b - a) * (rank + 1) // len(jobs)
            elif style == "split":
                at = lo[j] + (b - lo[j]) * (rank + 1) // len(jobs)
            else:
                at = a + (b - a) * (2 * rank + 1) // (2 * len(jobs))
            target[j] = at
    groups = defaultdict(list)
    for i in ops:
        target[i] = max([target[i]] + [target[j] for j in pred[i] if j in target])
        if target[i] > hi[i]:
            return None
        groups[target[i]].append(i)
    out = []
    for k, i in enumerate(events):
        out.extend(groups[k])
        out.append(i)
    return out + groups[len(events)]


def restore(w, row):
    # Assign every original guard once, keeping their relative order.
    # Spare guards can occupy only holes with no intervening computation.
    # Protect a potentially inherited dependency at the first cut. For
    # each actual local hazard keep a guard in its concrete release interval.
    # If the tentative split used a spare guard, reuse it before adding one.
    waits = [i for i, j in enumerate(row) if j is None]
    if len(waits) > len(w.original):
        loc = {j: i for i, j in enumerate(row) if j is not None}
        needed = {waits[0]}
        for j, due in w.due.items():
            end = loc[w.fixed[due]] if due < len(w.fixed) else len(row)
            right = bisect_left(waits, end) - 1
            if right < 0 or waits[right] <= loc[j]:
                return None
            needed.add(waits[right])
        spare = sorted(set(waits) - needed)
        if spare:
            row.pop(spare[0])
    missing = len(w.original) - row.count(None)
    if missing > 0:
        gaps = []
        work = True
        for k, i in enumerate(row):
            if i is None:
                work = False
            elif i in w.ops:
                work = True
            elif not work and (not k or row[k - 1] is not None):
                gaps.append(k)
        if len(gaps) > missing:
            gaps = [
                gaps[(2 * i + 1) * len(gaps) // (2 * missing)] for i in range(missing)
            ]
        for k in reversed(gaps):
            row.insert(k, None)
        for _ in range(missing - len(gaps)):
            row.insert(row.index(None), None)
    extra = None
    if missing < 0:
        # An added guard must be interior and immediately precede its request.
        obligations = {w.fixed[d] for d in w.due.values() if d < len(w.fixed)}
        legal = [
            k
            for k, i in enumerate(row)
            if i is None and 0 < k < len(row) - 1 and row[k + 1] in obligations
        ]
        if not legal:
            return None
        extra = legal[-1]
        row.pop(extra)
    it = iter(w.original)
    return [next(it) if i is None else i for i in row], extra


def _project(code, order):
    """Return old fixed-stream coordinates for the asynchronous crossing proof."""
    stable = iter(i for i, x in enumerate(code) if not g.vector(x))
    seq = []
    for i in order:
        if code[i].text == DRAIN:
            continue
        if not g.vector(code[i]):
            j = next(stable, None)
            while j is not None and code[j].text == DRAIN:
                seq.append(j)
                j = next(stable, None)
            require(i == j, "changed fixed stream")
        seq.append(i)
    for j in stable:
        require(code[j].text == DRAIN, "lost stationary event")
        seq.append(j)
    return seq


def _parent_check(p, order, fifo):
    f.verify_arithmetic(p.code, order, bridge=True)
    bridge.check(p, _project(p.code, order), fifo=fifo)


def replay(p, loops, proof, *, allowed=None, scopes=(), extra=()):
    """Cold verification. No search score or assumed issue latency is used."""
    validate(p, mandatory=True)
    require(
        f.sortable(p.code) and allocation.direct_versions(p), "unsupported anchor scope"
    )
    loops = tuple(loops)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    _, segments = g.ranges(p, loops, allowed, scopes, include_fences=True)
    edit = proof["depctr"]
    order = edit["merged_order"]
    ids = list(range(len(p.code)))
    require(
        all(type(i) is int for i in order)
        and sorted(order) == ids
        and edit.get("anchors") is True
        and type(edit.get("fifo")) is bool
        and edit.get("arithmetic") is True
        and edit.get("moves") == {}
        and edit.get("limits") == {},
        "invalid anchor order",
    )
    guards = proof.get("guards", [])
    require(
        all(type(i) is int for i in guards) and guards == sorted(set(guards)),
        "invalid guard list",
    )
    allocation_record = proof.get("allocation")
    require(
        "allocation" not in proof
        or isinstance(allocation_record, dict)
        and bool(allocation_record.get("batch")),
        "missing anchor allocation",
    )
    require("alternation" not in proof or (proof["alternation"] is True and allocation_record is not None),
            "missing alternation proof")
    if allocation_record is not None:
        require(not guards, "cannot combine physical growth and rotation")
        _parent_check(p, order, edit["fifo"])
        if proof.get("alternation") is True:
            from . import alternation
            p, expected_record = alternation.prove(p, segments, allocation_record["batch"])
        else:
            p, expected_record = rotation.prove(
                p, loops, segments, allocation_record["batch"]
            )
        require(expected_record == allocation_record, "anchor rotation record drift")
    if edit.get("repair"):
        from ..depctr import _analyse
        from ..frontend import _expand_program
        raw = _expand_program(p.render(order, flat=True))
        require(guards == sorted(_analyse(raw, None, True)), "wrong CFG release")
    left = set(guards)
    moved = {i for i, j in enumerate(order) if i != j}
    pos = {i: k for k, i in enumerate(order)}
    require(all(e.distance or pos[e.src] < pos[e.dst] for e in extra), "operator edge")
    for s in segments:
        seq = order[s.start : s.stop]
        if seq == list(s) and not left.intersection(s):
            continue
        require(sorted(seq) == list(s), "crossed anchor boundary")
        moved.difference_update(s)
        inserted = left.intersection(s)
        require(
            (edit.get("repair") or len(inserted) <= 1)
            and all(s.start < i and g.stream(p.code[order[i]]) for i in inserted),
            "unsupported added guard",
        )
        for k in (() if edit.get("repair") else inserted):
            # Never admit a new guard merely because the planner asked
            # for it. Require an actual local RAW, WAW or WAR obligation.
            mem = p.code[order[k]]
            use = mask(mem.text)
            if not mem.memory.endswith(":W"):
                use |= mask(mem.text.split(",")[0]) << 256
            conflict = False
            for j in reversed(order[s.start : k]):
                x = p.code[j]
                if x.text == DRAIN:
                    break
                if g.vector(x) and use & (
                    mask(x.text.split(",")[0]) | (mask(x.text) << 256)
                ):
                    conflict = True
                    break
            require(conflict, "unnecessary VA guard")
        left.difference_update(inserted)
        for i, pred in f.predecessors(p.code, s).items():
            require(all(pos[j] < pos[i] for j in pred), "anchor dependency")
        require(
            versions(p.code, s) == versions(p.code, seq), "changed reaching version"
        )
        require(
            [i for i in seq if p.code[i].text == DRAIN]
            == [i for i in s if p.code[i].text == DRAIN],
            "drain identity permutation",
        )
    require(not left and not moved, "inactive anchor edit")
    _parent_check(p, order, edit["fifo"])
    edits = {order[i]: DRAIN + "\n    " + p.code[order[i]].text for i in guards}
    q = parse(p.render(order, edits, flat=True))
    expected = [p.code[i].text for i in order]
    for i in reversed(guards):
        expected.insert(i, DRAIN)

    def lift(i):
        return i + bisect_left(guards, i)

    require(
        q.labels == {key: lift(i) for key, i in p.labels.items()}
        and q.boundaries == {lift(i) for i in p.boundaries}
        and [x.text for x in q.code] == expected,
        "expanded anchor drift",
    )
    validate(q, mandatory=True)
    if allocation_record is not None:
        loan.verify_async(q, rotation.targets(allocation_record["batch"]))
    return q


def entry_windows(p, windows, waits, pred):
    # Model an in-scope entry release at each *participant*. This scratch
    # view is used solely for candidate bounds; no instruction is replaced
    # in the actual edit. Any missing path is rejected in full CFG replay.
    starts = {s.start for s, w in windows if w.original}
    future = f.future_accesses(p, protected=starts)
    return [(s, window(p, s, future, waits, pred)) for s, w in windows if w.original]


def variants(p, loops, *, allowed=None, scopes=(), extra=(), fifo=False, limit=16):
    if (
        limit <= 0
        or not p.code
        or p.code[0].dep_mode != 2
        or not f.sortable(p.code)
        or not allocation.direct_versions(p)
    ):
        return
    validate(p, mandatory=True)
    loops = tuple(loops)
    extra = tuple(extra)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    _, segments = g.ranges(p, loops, allowed, scopes, include_fences=True)
    future = f.future_accesses(p)
    waits = bridge.wait_view(p, fifo=fifo)
    pred = defaultdict(set)
    for e in extra:
        require(
            0 <= e.src < len(p.code)
            and 0 <= e.dst < len(p.code)
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid anchor edge",
        )
        if not e.distance:
            pred[e.dst].add(e.src)
    windows = [(s, w) for s in segments if (w := window(p, s, future, waits, pred))]
    if not windows:
        return
    entry = entry_windows(p, windows, waits, pred)
    seen = set()
    policies = ("merge", "pack", "close", "tail", "entry", "area")
    prepared = {}
    for policy in policies:
        layouts = []
        for s, w in entry if policy == "entry" else windows:
            pts = cuts(w, policy)
            if pts is not None and (v := _layout(w, pts)) is not None:
                layouts.append((s, w, v))
        prepared[policy] = layouts
    for style in ("exit", "even", "split", "lead", "pack"):
        for policy in policies:
            order = list(range(len(p.code)))
            guards = []
            for s, w, v in prepared[policy]:
                row = place(v, style)
                if not row:
                    continue
                result = restore(w, row)
                if result is None:
                    continue
                row, add = result
                order[s.start : s.stop] = row
                if add is not None:
                    guards.append(s.start + add)
            key = tuple(order), tuple(guards)
            if key in seen or order == list(range(len(order))):
                continue
            seen.add(key)
            proof = {
                "depctr": {
                    "merged_order": order,
                    "moves": {},
                    "limits": {},
                    "arithmetic": True,
                    "fifo": fifo,
                    "anchors": True,
                }
            }
            if guards:
                proof["guards"] = guards
            try:
                child = replay(
                    p, loops, proof, allowed=allowed, scopes=scopes, extra=extra
                )
            except ValueError:
                continue
            yield "anchors_" + style + "_" + policy, child, proof
            limit -= 1
            if limit <= 0:
                return


def rotated(p, loops, *, allowed=None, scopes=(), extra=(), fifo=False, limit=8):
    """Schedule already proved local colorings. Never grow a renamed binary."""
    if limit <= 0 or not p.code or p.code[0].dep_mode != 2:
        return
    loops = tuple(loops)
    extra = tuple(extra)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    _, segments = g.ranges(p, loops, allowed, scopes, include_fences=True)
    seen = set()
    streams = []
    for label, runs in rotation.plans(p, loops, segments):
        try:
            base, record = rotation.prove(p, loops, segments, runs)
        except ValueError:
            continue
        if base.source in seen:
            continue
        seen.add(base.source)
        stream = variants(
            base,
            loops,
            allowed=allowed,
            scopes=scopes,
            extra=extra,
            fifo=fifo,
            limit=limit,
        )
        streams.append((label, record, stream))
    while streams:
        pending = []
        for label, record, stream in streams:
            for name, q, change in stream:
                if change.get("guards") or q.source in seen:
                    continue
                try:
                    _parent_check(p, change["depctr"]["merged_order"], fifo)
                    loan.verify_async(q, rotation.targets(record["batch"]))
                except ValueError:
                    continue
                seen.add(q.source)
                yield name + "_" + label, q, dict(change, allocation=record)
                limit -= 1
                if limit <= 0:
                    return
                pending.append((label, record, stream))
                break
        streams = pending
