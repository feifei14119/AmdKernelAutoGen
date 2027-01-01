"""Hoist indexed LDS reads ahead of independently proven disjoint stores.

Disjoint means all physical bytes for the entire workgroup at these parent
PCs, for every occurrence. No alias inference from registers or offsets.
Only the read stream moves. Neither wait fields nor branch offsets change.
"""

from ..analysis import cfg, register_edges
from ..core import digest, require
from ..depctr import validate, DRAIN
from .witness import ONE
from ..frontend import parse
from ..reorder import versions
from . import allocation, braid, duplex, frontier, ladder, loan, streams


def _domain(p, loops, allowed, scopes, extra, disjoint):
    code = p.code

    def valid(i):
        return type(i) is int and 0 <= i < len(code)

    try:
        paths = tuple(tuple(path["positions"]) for path in loops)
        scopes = tuple(tuple(s) for s in scopes)
        allowed = tuple(allowed)
        extra = tuple(extra)
        disjoint = frozenset(disjoint)
    except (TypeError, KeyError) as e:
        raise ValueError("invalid LDS domain") from e
    require(
        len(code) <= 8192
        and 0 < len(paths) <= 256
        and sum(map(len, paths)) <= 16384
        and len(extra) <= 100000
        and len(disjoint) <= 1000000
        and scopes
        and len(scopes) <= 8192
        and sum(map(len, scopes)) <= 16384
        and all(valid(i) for i in allowed)
        and all(path and all(valid(i) for i in path) for path in paths)
        and all(all(valid(i) for i in s) for s in scopes),
        "invalid dynamic domain",
    )
    allowed = frozenset(allowed)
    scopes = tuple(map(frozenset, scopes))
    loops = tuple(dict(positions=x) for x in paths)
    validate(p, mandatory=True)
    require(
        allocation.direct_versions(p) and frontier.sortable(code),
        "unsupported LDS program",
    )
    for pair in disjoint:
        require(
            type(pair) is tuple
            and len(pair) == 2
            and all(valid(i) and streams.stream(code[i]) == "lgkm" for i in pair)
            and pair[0] < pair[1]
            and {code[i].memory for i in pair} == {"ds:R", "ds:W"},
            "invalid LDS disjoint proof",
        )
    for e in extra:
        require(
            valid(e.src)
            and valid(e.dst)
            and type(e.distance) is int
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid semantic edge",
        )
    # Only move across the two VA waits whose contracts we can prove.
    active = {
        i
        for i in allowed
        if code[i].op != "s_waitcnt_depctr" or code[i].text in (DRAIN, ONE)
    }
    parts = [
        (s, q) for s, q in duplex.regions(p, loops, active, scopes) if len(s) <= 512
    ]
    require(sum(len(s) ** 2 for s, _ in parts) <= 2000000, "LDS scope budget")
    context = digest([paths, sorted(allowed), sorted(sorted(s) for s in scopes)])
    return parts, scopes, extra, disjoint, context


def _snapshots(code, seq, seed):
    """Oldest first. Negative IDs distinguish entry ranks even on a backedge."""
    fifo = [list(range(-len(q), 0)) for q in seed]
    before = {}
    for i in seq:
        before[i] = tuple(tuple(q) for q in fifo)
        x = code[i]
        fields = duplex.fields(x)
        if fields:
            for q, n in zip(fifo, fields):
                if n < len(q):
                    del q[: len(q) - n]
        elif x.memory:
            q = fifo[duplex.COUNTERS.index(x.counter)]
            require(len(q) < 62, "unknown FIFO age")
            q.append(i)
    return before, tuple(tuple(q) for q in fifo)


def _suffix(a, b):
    return len(a) >= len(b) and a[len(a) - len(b) :] == b


def _flip(code, s, seq, disjoint):
    def split(ids):
        return tuple(
            [i for i in ids if (code[i].memory == "ds:R") == flag]
            for flag in (False, True)
        )

    require(sorted(seq) == list(s) and split(seq) == split(s), "LDS stream drift")
    inversions = []
    moved = set()
    for k, r in zip(s, seq):
        if code[r].memory != "ds:R" or r == k:
            continue
        require(k < r, "late LDS read")
        crossed = [
            i for i in seq[k - s.start + 1 :] if i < r and code[i].memory == "ds:W"
        ]
        require(
            crossed and all((i, r) in disjoint for i in crossed),
            "unproven LDS inversion",
        )
        moved.add(r)
        inversions.extend([i, r] for i in crossed)
    require(moved, "no LDS inversion")
    return moved, inversions


def _ledger(code, s, seq, seed, disjoint):
    moved, inversions = _flip(code, s, seq, disjoint)
    old, tail = _snapshots(code, s, seed)
    new, final = _snapshots(code, seq, seed)
    # A suffix preserves every remaining producer's age. Shorter actual
    # predecessors at merges just omit some oldest negative tokens. Every
    # wait transition commutes with this restriction, including on loops.
    require(all(_suffix(a, b) for a, b in zip(tail, final)), "LDS exit age drift")
    exposures = []
    waits = []
    aliases = set()
    for i in seq:
        x = code[i]
        for lane, counter in enumerate(duplex.COUNTERS):
            a, b = old[i][lane], new[i][lane]
            if a == b:
                continue
            if x.op == "s_waitcnt":
                waits.append([i, counter, list(a), list(b)])
            for tok in sorted(set(b).difference(a)):
                # An unchanged event can see an early read. No old request
                # retired by a parent wait may now be delayed past the event.
                require(
                    i in moved or tok in moved and tok > i, "weaker FIFO completion"
                )
                ids = seed[lane][tok] if tok < 0 else (tok,)
                for j in sorted(ids):
                    y = code[j]
                    require(not ladder._conflict(x, y), "new pending register conflict")
                    if x.counter == y.counter == "lgkm" and "ds:W" in (
                        x.memory,
                        y.memory,
                    ):
                        pair = min(i, j), max(i, j)
                        # A different iteration at the same PC cannot borrow
                        # a same-occurrence separation certificate.
                        require(
                            tok >= 0 and pair in disjoint, "unproven pending LDS store"
                        )
                        aliases.add(pair)
                    require(len(exposures) < 65536, "exposure budget")
                    exposures.append([i, counter, tok, j])
    return dict(
        span=[s.start, s.stop],
        inversions=inversions,
        overlap=[list(z) for z in sorted(aliases)],
        exposures=exposures,
        waits=waits,
        entry=[[sorted(x) for x in q] for q in seed],
        exit=[list(tail[1]), list(final[1])],
    )


def _registers(p, seq):
    return {
        (seq[e.src], seq[e.dst], e.kind, e.reason, e.distance)
        for e in register_edges(p.code, cfg(p)[0])
    }


def _prove(p, seq, parts, scopes, extra, disjoint, context):
    ids = list(range(len(p.code)))
    require(
        isinstance(seq, list)
        and all(type(i) is int for i in seq)
        and sorted(seq) == ids,
        "invalid LDS order",
    )
    pos = {j: i for i, j in enumerate(seq)}
    require(all(e.distance or pos[e.src] < pos[e.dst] for e in extra), "operator edge")
    for scope in scopes:
        require({seq[i] for i in scope} == scope, "scope drift")
    touched = {i for i in ids if seq[i] != i}
    records = []
    budget = 250000
    for s, seed in parts:
        if touched.isdisjoint(s):
            continue
        row = seq[s.start : s.stop]
        records.append(_ledger(p.code, s, row, seed, disjoint))
        budget -= sum(
            len(records[-1][k]) for k in ("inversions", "exposures", "overlap")
        )
        require(budget >= 0, "LDS proof budget")
        require(
            versions(p.code, s) == versions(p.code, row)
            and all(
                pos[i] < pos[j]
                for j, prev in frontier.predecessors(p.code, s).items()
                for i in prev
            ),
            "LDS register order",
        )
        touched.difference_update(s)
    require(records and not touched, "inactive LDS edit")
    q = parse(p.render(seq, flat=True))
    require(
        q.labels == p.labels
        and q.boundaries == p.boundaries
        and cfg(q) == cfg(p)
        and [x.text for x in q.code] == [p.code[i].text for i in seq],
        "LDS source drift",
    )
    require(_registers(p, ids) == _registers(q, seq), "CFG register version drift")
    # The VM projection stays fixed. Use the full source-lifetime check
    # through all CFG exits, and check LGKM with the symbolic ledger above.
    region = {i for z in records for i in range(*z["span"])}
    braid._queue_proof(p, q, seq, {i for i in region if braid.lane(q.code[i]) == 0})
    incoming = ladder._incoming(q, "lgkm", indexed_writes=True)
    require(all(incoming.get(i) is not None for i in region), "unknown child LDS queue")
    loan.verify_async(q, range(256))
    return q, dict(parent=digest(p.source), context=context, order=seq, regions=records)


def replay(
    p, loops, model, edit, *, allowed, scopes, extra=(), disjoint=frozenset(), limit=2
):
    """Recompute physical conflicts and ages. Scores do not authorize edits."""
    require(isinstance(edit, dict), "missing LDS record")
    domain = _domain(p, loops, allowed, scopes, extra, disjoint)
    q, z = _prove(p, edit.get("order"), *domain)
    require(z == edit and digest(z) == digest(edit), "LDS record drift")
    return q


def _plan(code, s, seed, pred, disjoint, style):
    row = list(s)
    first = 0
    for r in s:
        if code[r].memory != "ds:R":
            continue
        end = r - s.start
        choices = []
        for j in range(end - 1, first - 1, -1):
            i = row[j]
            x = code[i]
            if i in pred.get(r, ()) or ladder._conflict(code[r], x):
                break
            if style == "guarded" and x.op == "s_waitcnt_depctr":
                break
            if x.memory == "ds:W":
                if (i, r) not in disjoint:
                    break
                choices.append(j)
        if choices:
            j = choices[0] if style == "near" else choices[-1]
            row.insert(j, row.pop(end))
            first = j + 1
        else:
            first = end + 1
    if row != list(s):
        _ledger(code, s, row, seed, disjoint)
        return row


def variants(
    p, loops, model, *, allowed, scopes, extra=(), disjoint=frozenset(), limit=2
):
    if limit <= 0 or not disjoint:
        return
    try:
        domain = _domain(p, loops, allowed, scopes, extra, disjoint)
    except ValueError:
        return
    parts, _, extra, disjoint, _ = domain
    pred = {}
    for e in extra:
        if not e.distance:
            pred.setdefault(e.dst, set()).add(e.src)
    ids = list(range(len(p.code)))
    seen = set()
    for style in ("early", "near", "guarded"):
        seq = ids.copy()
        for s, seed in parts:
            try:
                row = _plan(p.code, s, seed, pred, disjoint, style)
            except ValueError:
                continue
            if row:
                seq[s.start : s.stop] = row
        if seq == ids or tuple(seq) in seen:
            continue
        seen.add(tuple(seq))
        try:
            q, z = _prove(p, seq, *domain)
        except ValueError:
            continue
        yield style, q, z
        limit -= 1
        if limit <= 0:
            return


def queue_domain(mid, motion, *, allowed, scopes, extra, disjoint):
    """Project the certified parent onto the read permutation before retiming."""
    from dataclasses import replace

    order = motion["order"]
    pos = {i: k for k, i in enumerate(order)}
    require(len(order) == len(pos) == len(mid.code), "invalid intermediate projection")
    return dict(
        allowed=allowed,
        scopes=scopes,
        extra=tuple(replace(e, src=pos[e.src], dst=pos[e.dst]) for e in extra),
        disjoint=frozenset(tuple(sorted((pos[a], pos[b]))) for a, b in disjoint),
    )


def _prefix(p, loops, order, opts):
    from . import va_window

    if order == list(range(len(p.code))):
        return p, opts
    mid = va_window.replay(
        p, loops, dict(order=order, parent=digest(p.source)),
        **{k: opts[k] for k in ("allowed", "scopes", "extra")},
    )
    return mid, queue_domain(mid, dict(order=order), **opts)


def _gates(p, loops, opts):
    """Collect existing VA guards before eligible writes in the same issue gap."""
    from . import va_window
    from .generations import vector

    ids = list(range(len(p.code)))
    yield "", ids, p, opts
    order = ids.copy()
    writers = {i for i, j in opts["disjoint"] if p.code[i].memory == "ds:W"}
    for s in va_window._parts(p, loops, opts["allowed"], opts["scopes"]):
        first = None
        for i in s:
            if vector(p.code[i]):
                first = None
            elif first is None and i in writers:
                first = i
            elif first is not None and va_window.guard(p.code[i]):
                order.insert(first, order.pop(i))
                first += 1
    if order != ids:
        try:
            mid, kw = _prefix(p, loops, order, opts)
        except ValueError:
            return
        yield "protect_", order, mid, kw


def _retime_only(p, loops, options):
    """Keep issued requests fixed. Require a real local disjointness gain."""
    options = {"extra": (), **options}
    _, _, _, pairs, _ = _domain(p, loops, **options)
    if not pairs:
        return
    for label, q, queue in duplex.variants(p, loops, **options):
        try:
            duplex.replay(p, loops, queue, **dict(options, disjoint=frozenset()))
        except ValueError:
            # The same edit already passed duplex.replay with the proof.
            # Without it the only changed test is local pending aliasing.
            loan.verify_async(q, range(256))
            ids = list(range(len(p.code)))
            yield "overlap_" + label, q, dict(
                gate=ids, motion=None, order=ids, queue=queue
            )


def joint(p, loops, model, **kwargs):
    """Try fixed-order overlap as well as read moves with new waits."""
    kwargs.setdefault("extra", ())
    if not kwargs["disjoint"]:
        return
    seen = set()
    try:
        yield from _retime_only(p, loops, kwargs)
    except ValueError:
        pass
    for prefix, gate, start, domain in _gates(p, loops, kwargs):
        for name, mid, motion in variants(start, loops, model, **domain):
            if mid.source in seen:
                continue
            seen.add(mid.source)
            seq = [gate[j] for j in motion["order"]]
            edit = dict(gate=gate, motion=motion, order=seq, queue=None)
            opts = queue_domain(mid, motion, **domain)
            try:
                for label, q, queue in duplex.variants(mid, loops, **opts):
                    loan.verify_async(q, range(256))
                    yield prefix + name + "_" + label, q, dict(edit, queue=queue)
                    break
            except ValueError:
                pass
            yield prefix + name, mid, edit


def replay_joint(p, loops, model, edit, **kwargs):
    require(set(edit) == {"motion", "queue", "gate", "order"}, "invalid LDS joint record")
    if edit["motion"] is None:
        for _, child, proof in _retime_only(p, loops, kwargs):
            if proof == edit and digest(proof) == digest(edit):
                return p, child
        raise ValueError("LDS overlap proof drift")
    start, domain = _prefix(p, loops, edit["gate"], kwargs)
    mid = replay(start, loops, model, edit["motion"], **domain)
    order = [edit["gate"][i] for i in edit["motion"]["order"]]
    require(digest(order) == digest(edit["order"]), "LDS final permutation drift")
    if edit["queue"] is None:
        return mid, mid
    opts = queue_domain(mid, edit["motion"], **domain)
    q = duplex.replay(mid, loops, edit["queue"], **opts)
    loan.verify_async(q, range(256))
    return mid, q
