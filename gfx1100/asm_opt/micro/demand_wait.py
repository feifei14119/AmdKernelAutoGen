"""Split VM and LGKM completion groups when extra waits expose vector work."""

from bisect import bisect_left
from dataclasses import replace

from ..bursts import remap_loops, expanded_order, check_hints
from ..core import digest, require
from ..depctr import validate
from ..frontend import parse
from . import duplex, generations as g, lead_cut

# A known queue has at most 62 ranks. Materialize extra token identities
# without requiring any completion. The final program uses only real waits.
_SPARE = duplex.text((62, 63))


def _routes(p, s, seed, latency):
    """Cost of coalescing FIFO deadlines in opportunities, not elapsed time."""
    body, tokens = duplex.split(p.code, s)
    if not tokens or len(s) > 512:
        return {}
    jobs = list(duplex.demands(p, s, seed))
    if not len(tokens) < len(jobs) <= 64:
        return {}
    work = [0]
    for i in body:
        work.append(work[-1] + int(g.vector(p.code[i])))
    # Incoming ranks have no known local issue position. Conservatively use
    # entry as their latest possible issue and the largest known opportunity
    # target across incoming definitions. Never infer completion from this.
    caps = [[max(latency.get(i, len(body)) for i in rank) for rank in q] for q in seed]
    for t, i in enumerate(body):
        if p.code[i].memory:
            j = duplex.COUNTERS.index(p.code[i].counter)
            caps[j].append(work[t] + latency.get(i, len(body)))
    arcs = []
    for a, (t, count, done, _) in enumerate(jobs):
        old = prev = jobs[a - 1][3] if a else (0, 0)
        cost = 0
        row = []
        for b in range(a, len(jobs)):
            k, _, _, need = jobs[b]
            # No group may need a prefix not yet retired by the parent.
            if any(x > y for x, y in zip(need, done)):
                break
            pair = tuple(n - z if z > r else 63 for n, r, z in zip(count, old, need))
            if min(pair) < 0 or min(pair) >= 63:
                break
            cost += sum(
                max(0, min(work[k], cap) - work[t])
                for j in range(2)
                for cap in caps[j][prev[j] : need[j]]
            )
            prev = need
            row.append((b + 1, cost, (t, pair)))
        arcs.append(row)
    # A path with n arcs proposes a grouping into n wait slots before
    # independent validation. Retain strictly better budget points only.
    states = {0: (0, ())}
    frontier = {}
    best = None
    for n in range(1, len(jobs) + 1):
        layer = {}
        for a, (value, path) in states.items():
            for b, increment, event in arcs[a]:
                item = value + increment, path + (event,)
                if b not in layer or item < layer[b]:
                    layer[b] = item
        stop = layer.pop(len(jobs), None)
        if stop and (best is None or stop[0] < best):
            best = stop[0]
            frontier[max(0, n - len(tokens))] = stop
        states = layer
        if best == 0 or not states:
            break
    return frontier if 0 in frontier and len(frontier) > 1 else {}


def expand(p, loops, sites, *, allowed, scopes, extra):
    """Validate the neutral intermediate on concrete, lifted parent PCs."""
    validate(p, mandatory=True)
    require(
        sites
        and len(sites) <= 256
        and all(type(i) is int for i in sites)
        and sites == sorted(set(sites)),
        "bad spare sites",
    )
    eligible = {i for s, _ in duplex.regions(p, loops, allowed, scopes) for i in s}
    require(set(sites) <= eligible, "unproven spare wait")
    ids = list(range(len(p.code)))
    fixes = {i: _SPARE + "\n    " + p.code[i].text for i in sites}
    q = parse(p.render(ids, fixes, flat=True))
    seq = expanded_order(ids, [dict(start=i) for i in sites])

    def lift(i):
        return i + bisect_left(sites, i)

    require(
        q.labels == {k: lift(v) for k, v in p.labels.items()}
        and q.boundaries == {lift(i) for i in p.boundaries}
        and [x.text for x in q.code]
        == [_SPARE if i < 0 else p.code[i].text for i in seq],
        "spare wait drift",
    )
    validate(q, mandatory=True)
    indices = {i: j for j, i in enumerate(seq) if i >= 0}
    owner = [i if i >= 0 else sites[-1 - i] for i in seq]

    def lifted(group):
        return [i for i, j in enumerate(owner) if j in group]

    kw = dict(
        allowed=set(lifted(allowed)),
        scopes=tuple(frozenset(lifted(group)) for group in scopes),
        extra=tuple(replace(e, src=indices[e.src], dst=indices[e.dst]) for e in extra),
    )
    return q, remap_loops(loops, dict(guards=sites)), kw


def _build(p, loops, plans, kw):
    # Allocate distinct static identities inside each verified region;
    # the order below places them at the eventual prefix deadlines.
    slots = sorted(i for s, n, _ in plans for i in s[:n])
    q, paths, args = expand(p, loops, slots, **kw)
    seq = list(range(len(q.code)))
    edits = {}
    for s, n, route in plans:
        start = s.start + bisect_left(slots, s.start)
        part = range(start, start + len(s) + n)
        body, tokens = duplex.split(q.code, part)
        out = []
        prev = 0
        for i, (pos, pair) in zip(tokens, route, strict=True):
            out.extend(body[prev:pos])
            out.append(i)
            prev = pos
            if pair != duplex.fields(q.code[i]):
                edits[i] = pair
        seq[part.start : part.stop] = out + body[prev:]
    inner = duplex._record(q, seq, edits)
    child = duplex.replay(q, paths, inner, **args)
    return child, dict(parent=digest(p.source), sites=slots, schedule=inner)


def replay(p, loops, edit, *, allowed, scopes, extra=()):
    require(
        set(edit) == {"parent", "sites", "schedule"}
        and edit["parent"] == digest(p.source),
        "demand parent drift",
    )
    q, paths, args = expand(
        p, loops, edit["sites"], allowed=allowed, scopes=scopes, extra=extra
    )
    return duplex.replay(q, paths, edit["schedule"], **args)


def _opportunities(p, loops, model):
    """Keep issue targets a search objective only, independent of replay."""
    active = {i for x in loops for i in x["positions"]}
    work, latency = lead_cut._metadata(p, active, model, None)
    terms = lead_cut._requests(p.code, loops, work, latency)
    return (
        sum(max(0, k) * n for (_, _, k), n in terms.items()),
        sum(terms.values()),
        latency,
    )


def variants(p, loops, model, *, allowed, scopes, extra=(), limit=2):
    loops = tuple(loops)
    kw = dict(
        allowed=set(allowed), scopes=tuple(map(frozenset, scopes)), extra=tuple(extra)
    )
    if (
        limit <= 0
        or not model
        or len(loops) > 256
        or len(kw["extra"]) > 100000
        or not p.code
        or len(p.code) > 8192
        or sum(len(x["positions"]) for x in loops) > 16384
    ):
        return
    validate(p, mandatory=True)
    try:
        current, count, latency = _opportunities(p, loops, model)
    except (lead_cut._Stop, ValueError):
        return
    if not current:
        return
    parts = []
    for s, seed in duplex.regions(p, loops, kw["allowed"], kw["scopes"]):
        choices = _routes(p, s, seed, latency)
        if choices:
            parts.append((s, choices))
    seen = set()
    for label, exact in (("sparse", False), ("full", True)):
        plans = []
        used = 0
        for s, choices in parts:
            n = max(choices) if exact else min(i for i in choices if i)
            if used + n > 256:
                continue
            plans.append((s, n, choices[n][1]))
            used += n
        key = tuple((s.start, n) for s, n, _ in plans)
        if not plans or key in seen:
            continue
        seen.add(key)
        try:
            q, z = _build(p, loops, plans, kw)
            value, new_count, _ = _opportunities(
                q, remap_loops(loops, dict(guards=z["sites"])), model
            )
        except (lead_cut._Stop, ValueError):
            continue
        if count != new_count or value >= current:
            continue
        current = value
        yield label, q, z
        limit -= 1
        if not limit:
            return


def insertion_order(p, edit):
    return expanded_order(
        list(range(len(p.code))), [dict(start=i) for i in edit["sites"]]
    )


def check_binary(control, neutral, built, edit):
    """Check relocated branches and immediate encodings at each layer."""

    def normal(blob):
        return dict(blob, pcs=[dict(x, id=i) for i, x in enumerate(blob["pcs"])])

    adds = [dict(start=i) for i in edit["sites"]]
    ids = expanded_order(list(range(len(control["pcs"]))), adds)
    require([x["id"] for x in neutral["pcs"]] == ids, "spare binary order")
    check_hints(normal(control), neutral, adds, ladder=["BF89FBF7"] * len(adds))
    duplex.check_binary(normal(neutral), built, edit["schedule"])
