"""Operator-independent insertion frontier, gap layouts and bounded local edits."""

from collections import Counter, defaultdict
from itertools import groupby, permutations, zip_longest
from random import Random
from ..isa import resource
from ..weave import balanced, slot_layouts
from ..fair import round_robin
from .editor import destinations


def intervals(positions):
    return [
        [s[0], s[-1]]
        for _, items in groupby(enumerate(positions), lambda x: x[1] - x[0])
        if (s := [j for _, j in items])
    ]


def _weaves(code, seq):
    # Any neighboring streams can be anchors. Also try positional partitions
    # so a range without a class transition remains schedulable.
    runs = [list(g) for _, g in groupby(seq, lambda i: resource(code[i]) or code[i].op)]
    for a, b in [*zip(runs, runs[1:]), (seq[: len(seq) // 2], seq[len(seq) // 2 :])]:
        if min(len(a), len(b)) < 2:
            continue
        for anchors, fill in ((a, b), (b, a)):
            for skew in (0, 1, -1):
                slots = defaultdict(list)
                for n, x in enumerate(fill):
                    gap = n * (len(anchors) - 1) // len(fill)
                    if skew and n % 2:
                        gap = max(0, min(len(anchors) - 2, gap + skew))
                    slots[gap].append(x)
                layout = [v for i, k in enumerate(anchors) for v in (k, *slots[i])]
                yield (
                    a + b,
                    layout,
                    dict(
                        op="layout",
                        anchors=anchors,
                        slots={str(j): v for j, v in slots.items()},
                    ),
                )


def branches(domain, parent, history, seed, trace, hot=None):
    """Record all admissible positions before proposal limits. Only selected
    candidates go through the independent full proof and client replay."""
    order = parent["order"]
    pid = parent["id"]
    rng = Random(seed)
    tried = Counter()
    for row in history:
        a = row.get("action", {})
        if "edits" in a:
            for e in a["edits"]:
                if e.get("op") == "insert":
                    tried[e["source"]] += 1
    # Continue around a measured parent's edited boundaries, without making
    # its anchor class or even its having a known action a prerequisite.
    base = next(
        (x["order"] for x in history if x["id"] == parent.get("parent")), domain.ids
    )
    changes = {j for j, (u, v) in enumerate(zip(base, order, strict=True)) if u != v}
    edges = {j for j in changes if j - 1 not in changes or j + 1 not in changes}
    sites = []
    regions = []
    for ids, _, v, _ in domain.regions:
        seq = order[ids[0] : ids[-1] + 1]
        regions.append((ids, seq))
        for i, positions in destinations(ids, v, seq):
            start = order.index(i)
            trace["positions"].append(
                dict(source=i, position=start, allowed=intervals(positions))
            )
            for end in positions:
                if end != start:
                    sites.append((i, start, end))
    rng.shuffle(sites)
    rng.shuffle(regions)
    code = domain.p.code

    def rank(s):
        i, start, end = s
        return (
            tried[i],
            start not in edges and end not in edges,
            resource(code[i]) == resource(code[order[end]]),
            abs(end - start),
            -max((hot.get(k, (None, 0))[1] for k in (i, order[end])), default=0) if hot else 0,
        )

    sites.sort(key=rank)

    def singles():
        # Don't starve longer displacements under a small budget.
        queues = defaultdict(list)
        for s in sites:
            distance = abs(s[1] - s[2])
            queues[0 if distance == 1 else 1 if distance <= 4 else 2].append(s)
        for group in zip_longest(*(queues[k] for k in (0, 1, 2))):
            for s in group:
                if s is None:
                    continue
                i, start, end = s
                seq = order.copy()
                seq.insert(end, seq.pop(start))
                yield "insert", seq, [dict(op="insert", source=i, position=end)]

    def adjacent_layouts():
        for ids, local in regions:
            for span, new, action in _weaves(code, local):
                start = order.index(span[0])
                seq = order.copy()
                seq[start : start + len(span)] = new
                yield "layout", seq, [action]

    def ready_layouts():
        hard_views = {ids[0]: v for ids, _, v, _ in domain.regions}
        # Whole-region interleaving also works when the streams are scattered
        # and their feasible gaps differ. The hard domain includes fences.
        for ids, local in regions:
            view = hard_views[ids[0]]
            first = ids[0]
            kinds = [resource(code[i]) or code[i].op for i in ids]
            parent_ids = [i-first for i in local]
            for result in round_robin((balanced(view, kinds, parent_ids),
                                       slot_layouts(view, [code[i] for i in ids], kinds, parent_ids))):
                new = [i+first for i in result]
                seq = order.copy()
                seq[first:first+len(ids)] = new
                # One layout action. Do not count unchanged nodes as individual
                # insertions when learning which sources have been explored.
                yield "layout", seq, [dict(op="layout", anchors=new[:1], slots={"0": new[1:]})]

    def swaps():
        for i, start, end in sites:
            if end - start < 2:
                continue
            seq = order.copy()
            seq[start], seq[end] = seq[end], seq[start]
            yield "swap", seq, [dict(op="swap", source=i, target=order[end])]

    def pairs():
        # Independent displacements can jointly win even when neither wins alone.
        near = [s for s in sites if abs(s[1] - s[2]) <= 4]
        for i, start, end in near:
            for j, x, y in near:
                if max(start, end) < min(x, y) or max(x, y) < min(start, end):
                    seq = order.copy()
                    seq.insert(end, seq.pop(start))
                    seq.insert(y, seq.pop(x))
                    yield (
                        "pair",
                        seq,
                        [
                            dict(op="insert", source=i, position=end),
                            dict(op="insert", source=j, position=y),
                        ],
                    )
                    break

    def windows():
        # Exhaust each visited tiny window, subject to the outer attempt cap.
        starts = [
            (j, w)
            for ids, _ in regions
            for w in (3, 4)
            for j in ids
            if j + w - 1 <= ids[-1]
        ]
        rng.shuffle(starts)
        for j, w in starts:
            orig = order[j : j + w]
            for perm in permutations(orig):
                if all(x == y for x, y in zip(orig, perm)):
                    continue
                seq = order.copy()
                seq[j : j + w] = perm
                yield (
                    "window",
                    seq,
                    [
                        dict(op="insert", source=i, position=j + k)
                        for k, i in enumerate(perm)
                    ],
                )

    trace["parent"] = pid
    streams = [singles(), round_robin((adjacent_layouts(), ready_layouts())), swaps(), pairs(), windows()]
    while streams:
        for it in streams.copy():
            item = next(it, None)
            if item is None:
                streams.remove(it)
                continue
            kind, seq, edits = item
            if seq == order:
                continue
            trial = dict(kind=kind, edits=edits, status="dependency")
            trace["attempts"].append(trial)
            yield seq, trial


def proposals(domain, parents, history, seed, limit, traces, *, feedback=None):
    """Round-robin across measured branches. No class or template is required."""
    streams = []
    for n, parent in enumerate(parents):
        t = dict(parent=parent["id"], positions=[], attempts=[])
        traces.append(t)
        hot = feedback.get("hot") if feedback and feedback["parent"] == parent["id"] else None
        streams.append((parent, branches(domain, parent, history, seed + n, t, hot)))
    used = set()
    attempts = 0
    while streams and attempts < limit:
        for parent, it in streams.copy():
            if attempts >= limit:
                break
            item = next(it, None)
            if item is None:
                streams.remove((parent, it))
                continue
            attempts += 1
            seq, trial = item
            # A rescued control branch must not suppress a plain permutation.
            key = (parent.get("proof", {}).get("control") and parent["id"], tuple(seq))
            if key in used:
                trial["status"] = "duplicate"
                continue
            used.add(key)
            # Local insertion masks alone cannot check counter projections.
            if (trial["kind"] != "insert" or domain.streams) and not domain.accepts(seq):
                continue
            trial["status"] = "eligible"
            tag = "position_" + trial["kind"]
            yield (
                tag,
                seq,
                parent["id"],
                dict(mechanism=tag, edits=trial["edits"]),
                trial,
            )


def nominate(pool, n, history):
    """Keep individual edits and combinations in separate lanes."""
    by = defaultdict(list)
    lanes = ["insert", "layout", "insert", "pair", "insert", "swap", "insert", "window"]
    for row in pool:
        mechanism = row["action"].get("mechanism", "")
        if mechanism in {"position_" + k for k in lanes}:
            by[mechanism].append(row)
    result = []
    # Prefer previously untested sources when alternating branches.
    seen = Counter()
    for row in history:
        for edit in row.get("action", {}).get("edits", []):
            if edit["op"] == "insert":
                seen[edit["source"]] += 1

    hot_rank = any(r.get("trace_weight") for group in by.values() for r in group)

    def weight(x):
        e = x["action"]["edits"][0]
        return (seen[e["source"]] if e["op"] == "insert" else 0,
                (x.get("prediction") or float("inf")) if hot_rank else 0,
                -x.get("trace_weight", 0))

    # Rotate the secondary lane even with a very small per-round quota.
    shift = (max((x.get("round", 0) for x in history), default=-1) + 1) % 4
    lanes = lanes[shift * 2 :] + lanes[: shift * 2]
    while len(result) < n and any(by.values()):
        for lane in lanes:
            q = by["position_" + lane]
            if not q:
                continue
            row = min(q, key=weight)
            q.remove(row)
            result.append(dict(row, origin="position"))
            if lane == "insert":
                seen[row["action"]["edits"][0]["source"]] += 1
            if len(result) == n:
                break
    return result
