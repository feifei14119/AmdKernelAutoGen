"""Schedule both waitcnt fields within the parent's instruction budget.

Only ordinary waits move. GFX11 Shader Programming Guide 4.7.5 and
5.3.1.3-5: use ordered GLOBAL loads and indexed LDS, never combine their
queue ranks. Unknown states require an explicit recovery in the parent.
"""

from ..analysis import cfg
from ..bursts import _shared, check_hints
from ..core import digest, require
from ..depctr import validate
from ..frontend import parse
from .ladder import _conflict, _incoming
from .ordered_loads import _kind
from .streams import stream

COUNTERS = ("vm", "lgkm")


def text(pair):
    require(
        len(pair) == 2
        and all(type(n) is int and 0 <= n <= 63 for n in pair)
        and min(pair) < 63,
        "invalid wait fields",
    )
    return "s_waitcnt " + " ".join(
        f"{k}cnt({n})" for k, n in zip(COUNTERS, pair) if n < 63
    )


def fields(x):
    values = tuple(_kind(c, x) for c in COUNTERS)
    if x.op != "s_waitcnt" or not any(isinstance(v, int) for v in values):
        return None
    pair = tuple(63 if v == "other" else v for v in values)
    return pair if x.text == text(pair) else None


def regions(p, loops, allowed, scopes):
    from gpu_sim.isa import decode

    active, cuts = _shared(loops)
    if allowed is not None:
        active.intersection_update(allowed)
    cuts.update(cfg(p)[1])
    if scopes:
        active.intersection_update(set().union(*scopes))
        for scope in scopes:
            for i in scope:
                if i - 1 not in scope:
                    cuts.add(i)
                if i + 1 not in scope:
                    cuts.add(i + 1)
    incoming = [_incoming(p, c, indexed_writes=True) for c in COUNTERS]
    start = None
    for i, x in enumerate(p.code):
        if x.op == "s_clause":
            active.difference_update(range(i, i + 1 + decode(x.text).width))
        ok = i in active and all(t.get(i) is not None for t in incoming)
        if ok:
            if x.op == "s_waitcnt":
                ok = fields(x) is not None
            elif x.memory:
                ok = stream(x) is not None
            else:
                ok = all(_kind(c, x) == "other" for c in COUNTERS)
        if start is not None and (not ok or i in cuts):
            yield range(start, i), tuple(t[start] for t in incoming)
            start = None
        if ok and start is None:
            start = i
    if start is not None:
        yield range(start, len(p.code)), tuple(t[start] for t in incoming)


def split(code, ids):
    return (
        [i for i in ids if code[i].op != "s_waitcnt"],
        [i for i in ids if code[i].op == "s_waitcnt"],
    )


def conflict(p, rank, x, disjoint=frozenset()):
    # Only region-local requests may use a whole-TG non-alias proof.
    # Inherited ranks can refer to another iteration at the exact same PC.
    for i in rank:
        y = p.code[i]
        if _conflict(x, y) or (
            x.counter == y.counter == "lgkm"
            and "ds:W" in (x.memory, y.memory)
            and not (
                {x.memory, y.memory} == {"ds:R", "ds:W"}
                and (min(x.id, i), max(x.id, i)) in disjoint
                and stream(x) == stream(y) == "lgkm"
            )
        ):
            return True
    return False


def _before(code, seq, changes):
    q = []
    for i in seq:
        if code[i].op == "s_waitcnt":
            q.append(changes.get(i, fields(code[i])))
        else:
            yield q
            q = []
    yield q


def verify(p, s, seed, seq, changes, *, disjoint=frozenset()):
    issued = [0, 0]
    body, tokens = split(p.code, s)
    require(split(p.code, seq) == (body, tokens), "payload or token permutation")
    a, b = [list(z) for z in seed], [list(z) for z in seed]
    for i, parent, child in zip(
        body + [None],
        _before(p.code, s, {}),
        _before(p.code, seq, changes),
        strict=True,
    ):
        for waits, states in ((parent, a), (child, b)):
            for pair in waits:
                for j, n in enumerate(pair):
                    if n != 63:
                        states[j] = states[j][-n:] if n else []
        if i is None:
            require(a == b, "open queue at exit")
            break
        x = p.code[i]
        for j, c in enumerate(COUNTERS):
            diff = len(b[j]) - len(a[j])
            require(diff >= 0 and b[j][diff:] == a[j], "premature completion")
            require(
                not any(
                    conflict(p, r, x, disjoint if len(b[j]) - k <= issued[j] else ())
                    for k, r in enumerate(b[j][:diff])
                ),
                "new pending conflict",
            )
            if x.counter == c:
                require(len(b[j]) < 62, "unbounded exposure")
                issued[j] += 1
                a[j].append((i,))
                b[j].append((i,))


def _record(p, seq, changes):
    return {
        "duplex": {
            "policy": "two-fifo-v1",
            "parent": digest(p.source),
            "order": seq,
            "edits": [
                [i, list(fields(p.code[i])), list(v)]
                for i, v in sorted(changes.items())
            ],
        }
    }


def replay(p, loops, proof, *, allowed=None, scopes=(), extra=(), disjoint=frozenset()):
    validate(p, mandatory=True)
    row = proof["duplex"]
    order = row["order"]
    ids = list(range(len(p.code)))
    require(
        all(type(i) is int for i in order) and sorted(order) == ids,
        "bad duplex permutation",
    )
    changes = {}
    for i, old, new in row["edits"]:
        require(
            type(i) is int
            and 0 <= i < len(ids)
            and fields(p.code[i])
            and i not in changes
            and old != new,
            "invalid wait token",
        )
        text(new)
        changes[i] = new
    require(digest(_record(p, order, changes)) == digest(proof), "duplex proof drift")
    pos = {i: k for k, i in enumerate(order)}
    require(all(e.distance or pos[e.src] < pos[e.dst] for e in extra), "operator edge")
    left = set(changes) | {i for i in ids if pos[i] != i}
    require(left, "empty duplex")
    for s, seed in regions(p, loops, allowed, scopes):
        if not left.isdisjoint(s):
            verify(p, s, seed, order[s.start : s.stop], changes, disjoint=disjoint)
            left.difference_update(s)
    require(not left, "inactive duplex edit")
    edits = {i: text(pair) for i, pair in changes.items()}
    q = parse(p.render(order, edits, flat=True))
    require(
        q.labels == p.labels
        and q.boundaries == p.boundaries
        and [x.text for x in q.code] == [edits.get(i, p.code[i].text) for i in order],
        "duplex source drift",
    )
    validate(q, mandatory=True)
    return q


def demands(p, s, seed, *, disjoint=frozenset()):
    """Required prefix at each new conflict. The exit restores the old suffix."""
    ranks = [list(z) for z in seed]
    done = [0, 0]
    due = [0, 0]
    body, _ = split(p.code, s)
    for k, (i, old) in enumerate(
        zip(body + [None], _before(p.code, s, {}), strict=True)
    ):
        count = tuple(map(len, ranks))
        for pair in old:
            for j, n in enumerate(pair):
                if n != 63:
                    done[j] = max(done[j], count[j] - n)
        prev = tuple(due)
        for j, c in enumerate(COUNTERS):
            if i is None:
                due[j] = done[j]
                continue
            x = p.code[i]
            for idx in range(done[j] - 1, due[j] - 1, -1):
                if conflict(p, ranks[j][idx], x, disjoint if idx >= len(seed[j]) else ()):
                    due[j] = idx + 1
                    break
            if x.counter == c:
                due[j] = max(due[j], count[j] - 61)
                ranks[j].append((i,))
        if tuple(due) != prev:
            yield k, count, tuple(done), tuple(due)


def plan(p, s, seed, weights, *, disjoint=frozenset()):
    """Group successive prefix obligations, minimizing forced early completions.

    Distance is payload count, not a clock estimate. Enumerate contiguous
    groups under the same slot budget. Both counter fields may use one slot.
    """
    body, tokens = split(p.code, s)
    if not tokens or not body:
        return
    jobs = list(demands(p, s, seed, disjoint=disjoint))
    if not jobs:
        return
    edges = []
    for start, (gap, count, done, _) in enumerate(jobs):
        old = jobs[start - 1][3] if start else (0, 0)
        options = []
        cost = 0
        prev = old
        for end in range(start, len(jobs)):
            k, _, _, need = jobs[end]
            if any(a > b for a, b in zip(need, done)):
                break
            pair = tuple(n - a if a > b else 63 for n, a, b in zip(count, need, old))
            if any(a > b and n - a > 62 for n, a, b in zip(count, need, old)):
                break
            cost += (k - gap) * sum(w * (a - b) for w, a, b in zip(weights, need, prev))
            options.append((end + 1, cost, (gap, pair)))
            prev = need
        edges.append(options)
    layer = {0: (0, ())}
    best = None
    for _ in tokens:
        new = {}
        for start, (cost, path) in layer.items():
            for end, d, event in edges[start]:
                value = (cost + d, path + (event,))
                if end not in new or new[end] > value:
                    new[end] = value
        if len(jobs) in new:
            value = new.pop(len(jobs))
            if best is None or value[0] <= best[0]:
                best = value
        layer = new
        if not layer:
            break
    if not best:
        return
    route = list(best[1])
    for gap, pair in route.copy():
        if len(route) == len(tokens):
            break
        if max(pair) < 63:
            j = route.index((gap, pair))
            route[j : j + 1] = [(gap, (pair[0], 63)), (gap, (63, pair[1]))]
    # Reuse an otherwise redundant token at the same gap, where its
    # duplicate cannot block an additional request.
    route += [route[-1]] * (len(tokens) - len(route))
    seq = []
    cursor = 0
    changes = {}
    for i, (k, pair) in zip(tokens, route, strict=True):
        seq.extend(body[cursor:k])
        seq.append(i)
        cursor = k
        if pair != fields(p.code[i]):
            changes[i] = pair
    seq.extend(body[cursor:])
    return seq, changes


def variants(p, loops, *, allowed=None, scopes=(), extra=(), disjoint=frozenset()):
    loops = tuple(loops)
    extra = tuple(extra)
    scopes = tuple(map(frozenset, scopes))
    validate(p, mandatory=True)
    parts = list(regions(p, loops, allowed, scopes))
    seen = {tuple(x.text for x in p.code)}
    for label, w in (("even", (1, 1)), ("vm", (1, 0)), ("lgkm", (0, 1))):
        order = list(range(len(p.code)))
        changes = {}
        for s, seed in parts:
            item = plan(p, s, seed, w, disjoint=disjoint)
            if item is None:
                continue
            seq, edits = item
            loc = {i: j for i, j in zip(seq, s)}
            if any(
                not e.distance
                and e.src in loc
                and e.dst in loc
                and loc[e.src] >= loc[e.dst]
                for e in extra
            ):
                continue
            order[s.start : s.stop] = seq
            changes.update(edits)
        key = tuple(text(changes[i]) if i in changes else p.code[i].text for i in order)
        if key in seen:
            continue
        proof = _record(p, order, changes)
        child = replay(p, loops, proof, allowed=allowed, scopes=scopes, extra=extra, disjoint=disjoint)
        seen.add(key)
        yield "duplex_" + label, child, proof


def check_binary(original, built, proof):
    """Call after cold replay, using original token IDs in the new binary."""
    row = proof["duplex"]
    order = row["order"]
    pcs = original["pcs"].copy()
    require(
        [r["id"] for r in built["pcs"]] == order
        and sorted(order) == list(range(len(pcs))) == [r["id"] for r in pcs],
        "bad duplex identity",
    )

    def encoding(pair):
        text(pair)
        return f"{0xBF890007 | pair[0] << 10 | pair[1] << 4:08X}"

    for i, old, new in row["edits"]:
        require(pcs[i]["encoding"] == encoding(old), "unexpected original wait")
        pcs[i] = dict(pcs[i], encoding=encoding(new))
    check_hints(dict(original, pcs=pcs), built, [])
