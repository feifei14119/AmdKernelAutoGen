"""Move existing GFX11 Mode 2 barriers within a pure register interval.

GFX11 Guide §§3.4.8, 5.3, 5.4.1. A barrier is never a completion witness.
Preserve all memory, wait and control events on the same side of each
barrier, on every path. The caller supplies an admitted whole program,
the actual per-step scopes and all mandatory edges in its coordinates.
"""

from ..analysis import cfg, requests, register_edges
from ..bursts import _shared
from ..core import digest, require
from ..frontend import parse
from . import allocation, frontier, loan
from .prune_wait import _arithmetic
from .streams import stream
from .sync import BARRIER


def _domain(p, loops, allowed, scopes, extra, *, early_va=False):
    code = p.code

    def valid(i):
        return type(i) is int and 0 <= i < len(code)

    try:
        paths = tuple(dict(positions=tuple(x["positions"])) for x in loops)
        scopes = tuple(tuple(s) for s in scopes)
        allowed = tuple(allowed)
        edges = tuple(extra)
    except (TypeError, KeyError) as ex:
        raise ValueError("missing barrier domain") from ex
    require(
        0 < len(code) <= 8192
        and 0 < len(paths) <= 256
        and sum(len(x["positions"]) for x in paths) <= 16384
        and all(x["positions"] and all(valid(i) for i in x["positions"]) for x in paths)
        and 0 < len(scopes) <= 8192
        and sum(map(len, scopes)) <= 16384
        and all(valid(i) for s in scopes for i in s)
        and all(valid(i) for i in allowed)
        and len(edges) <= 100000,
        "invalid barrier domain",
    )
    require(
        code[0].dep_mode == 2
        and allocation.direct_versions(p)
        and frontier.sortable(code)
        and parse(p.source) == p,
        "unsupported barrier parent",
    )
    # Includes full CFG Mode 2 validation. In particular, parent arrival at a
    # barrier does not allow a register to consume a pending load.
    loan.verify_async(p, range(256))
    scopes = tuple(map(frozenset, scopes))
    active, cuts = _shared(paths)
    active.intersection_update(allowed, set().union(*scopes))
    succ, blocks = cfg(p)
    cuts.update(blocks)
    for s in scopes:
        for i in s:
            if i - 1 not in s:
                cuts.add(i)
            if i + 1 not in s:
                cuts.add(i + 1)
    waits = requests(code, succ)
    movable = {i for i in active if _arithmetic(code[i])}

    def known(i):
        info = waits.get(i)
        return (info is not None and not info.get("opaque")
                and all(stream(code[j]) for j in info["possible"]))

    if early_va:
        from .duplex import fields
        from .va_window import guard

        anchors = [x.id for x in code if guard(x)]
        movable.update(
            i for i in active
            if (code[i].text == BARRIER or fields(code[i])) and known(i)
        )
    else:
        anchors = [x.id for x in code if x.op == BARRIER]
    windows = {}
    for i in anchors:
        if i not in active or not known(i):
            continue
        if not early_va and code[i].text != BARRIER:
            continue
        # No anchor may reach another anchor's original slot.
        lo = hi = i
        while lo not in cuts and lo - 1 in movable:
            lo -= 1
        if not early_va:
            while hi + 1 not in cuts and hi + 1 in movable:
                hi += 1
        windows[i] = [lo, hi]
    for e in edges:
        require(
            valid(e.src)
            and valid(e.dst)
            and type(e.distance) is int
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid semantic edge",
        )
        if e.distance:
            continue
        if e.src in windows:
            windows[e.src][1] = min(windows[e.src][1], e.dst - 1)
        if e.dst in windows:
            windows[e.dst][0] = max(windows[e.dst][0], e.src + 1)
    slots = {i: (a, b) for i, (a, b) in windows.items() if a < b}
    registers = _registers(p, range(len(code))) if slots else set()
    return anchors, slots, scopes, edges, registers


def _registers(p, order):
    return {
        (order[e.src], order[e.dst], e.kind, e.reason, e.distance)
        for e in register_edges(p.code, cfg(p)[0])
    }


def _verify(p, order, barriers, slots, scopes, edges, registers):
    ids = list(range(len(p.code)))
    require(
        isinstance(order, list)
        and all(type(i) is int for i in order)
        and sorted(order) == ids
        and order != ids,
        "invalid barrier permutation",
    )
    fixed = set(barriers)
    require(
        [i for i in order if i in fixed] == barriers
        and [i for i in order if i not in fixed] == [i for i in ids if i not in fixed],
        "barrier or payload stream drift",
    )
    pos = {j: i for i, j in enumerate(order)}
    require(
        all(e.distance or pos[e.src] < pos[e.dst] for e in edges),
        "barrier semantic edge",
    )
    for s in scopes:
        require({order[i] for i in s} == s, "barrier scope drift")
    for i in barriers:
        lo, hi = slots.get(i, (i, i))
        require(lo <= pos[i] <= hi, "barrier outside slot")
    q = parse(p.render(order, flat=True))
    require(
        p.labels == q.labels
        and p.boundaries == q.boundaries
        and cfg(p) == cfg(q)
        and [x.text for x in q.code] == [p.code[i].text for i in order],
        "barrier source drift",
    )
    require(registers == _registers(q, order), "barrier CFG register drift")
    loan.verify_async(q, range(256))
    return q


def replay(p, loops, edit, *, allowed, scopes, extra=()):
    """Reconstruct the legal intervals independently of any proposal style."""
    require(
        isinstance(edit, dict)
        and set(edit) == {"parent", "order"}
        and edit["parent"] == digest(p.source),
        "barrier parent drift",
    )
    return _verify(p, edit["order"], *_domain(p, loops, allowed, scopes, extra))


def _plans(slots):
    for name, choose in (
        ("early", lambda i, a, b: a),
        ("late", lambda i, a, b: b),
        ("prev", lambda i, a, b: max(a, i - 1)),
        ("next", lambda i, a, b: min(b, i + 1)),
        ("middle", lambda i, a, b: (a + b) // 2),
    ):
        yield name, {i: choose(i, a, b) for i, (a, b) in slots.items()}
    # Exhaust single-barrier slots by distance, so a wide first interval
    # cannot exhaust the entire search budget before the next interval.
    for d in range(1, 1 + max(max(i - a, b - i) for i, (a, b) in slots.items())):
        for i, (a, b) in slots.items():
            if a <= i - d:
                yield f"prev_{i}_{d}", {i: i - d}
            if b >= i + d:
                yield f"next_{i}_{d}", {i: i + d}


def variants(p, loops, *, allowed, scopes, extra=(), limit=5):
    if limit <= 0:
        return
    try:
        domain = _domain(p, loops, allowed, scopes, extra)
    except ValueError:
        return
    barriers, slots = domain[:2]
    if not slots:
        return
    ids = range(len(p.code))
    fixed = set(barriers)
    payload = [i for i in ids if i not in fixed]
    parent = digest(p.source)
    seen = {tuple(barriers)}
    for name, targets in _plans(slots):
        positions = tuple(targets.get(i, i) for i in barriers)
        if positions in seen or any(i >= j for i, j in zip(positions, positions[1:])):
            continue
        seen.add(positions)
        placed = dict(zip(positions, barriers))
        rest = iter(payload)
        order = [placed[i] if i in placed else next(rest) for i in ids]
        try:
            q = _verify(p, order, *domain)
        except ValueError:
            continue
        yield name, q, dict(order=order, parent=parent)
        limit -= 1
        if limit <= 0:
            return
