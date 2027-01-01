"""Retire one homogeneous load stream at first use in a validated Flat ISA.

See GFX11 Shader Programming Guide sections 2.4, 4.7.5 and 5.3.1.3–5.
The parent remains authoritative for all effects preceding its own waits.
The verifier permits no *new* exposure across any physical conflict.
"""

import re
from collections import deque
from itertools import chain

from ..analysis import cfg
from ..bursts import _shared, check_hints, expanded_order
from ..core import digest, require
from ..depctr import MODE2, validate
from ..frontend import parse
from .ordered_loads import _kind


def _text(counter, n):
    return f"s_waitcnt {counter}cnt({n})"


def _regions(p, loops, counter):
    require(counter in ("vm", "lgkm"), "bad ladder counter")
    active, cuts = _shared(loops)
    require(
        all(type(i) is int and 0 <= i < len(p.code) for i in active), "bad ladder path"
    )
    cuts.update(cfg(p)[1])
    anchor = None
    anchor_end = -1
    for i in sorted(active):
        x = p.code[i]
        kind = _kind(counter, x)
        if i in cuts or i - 1 not in active:
            if anchor is not None:
                yield anchor, anchor_end + 1
            anchor = None
        # Never modify or split mixed waits. A mixed full drain can start
        # a new region, since that counter is known to be empty afterwards.
        if kind is None or isinstance(kind, int) and x.text != _text(counter, kind):
            if anchor is not None:
                yield anchor, i
            anchor = i if kind == 0 else None
        elif kind == "barrier":
            if anchor is not None:
                yield anchor, i + 1
            anchor = None
        elif anchor is None and kind == 0:
            anchor = i
        anchor_end = i
    if anchor is not None:
        yield anchor, anchor_end + 1


def _join(a, b):
    """Oldest first. Align paths by distance from the newest issued load."""
    if a is None or b is None:
        return None
    if len(a) < len(b):
        a, b = b, a
    d = len(a) - len(b)
    return a[:d] + tuple(x | y for x, y in zip(a[d:], b))


def _incoming(p, counter, *, indexed_writes=False):
    """Whole parent CFG. Missing = unreachable, None = no FIFO proof.

    Only validated single-entry Mode 2 kernels start with empty queues.
    A rank contains *all* producer IDs possible at that age, not a single
    representative. Cap growing loops by losing precision until a full wait.
    """
    if not p.code or p.code[0].dep_mode != 2 or p.code[0].text != MODE2:
        return {}
    from .streams import stream
    succ, _ = cfg(p)
    states = {0: ()}
    todo = deque([0])
    while todo:
        i = todo.popleft()
        x = p.code[i]
        kind = _kind(counter, x)
        q = states[i]
        if kind == 0:
            q = ()
        elif q is None:
            # A partial wait cannot recover homogeneity. Propagate top.
            pass
        elif isinstance(kind, int):
            q = q[-kind:]
        elif kind == "read" or (indexed_writes and counter == "lgkm"
                                and x.memory == "ds:W" and stream(x) == counter):
            q = q + (frozenset([i]),) if len(q) < 62 else None
        elif kind is None:
            # Branches and these explicitly decoded prologue instructions
            # have no effect on the selected queue. A barrier never implies
            # a completion and still closes the editing interval.
            if not (
                i == 0 and x.text == MODE2
                or x.op in ("s_branch", "s_cbranch_scc0", "s_cbranch_scc1")
                or counter == "vm" and x.op in ("s_load_b32", "s_load_b64", "s_load_b128")
                or re.fullmatch(r"v_readfirstlane_b32 s[0-9]+, v[0-9]+", x.text)
            ):
                q = None
        for j in succ[i]:
            merged = _join(states[j], q) if j in states else q
            if j not in states or merged != states[j]:
                states[j] = merged
                todo.append(j)
    return states


def _spans(p, loops, counter, inherit, *, indexed_writes=False):
    """Exposures never cross an interval end, even on backedges."""
    if not inherit:
        for a, b in _regions(p, loops, counter):
            yield a, b, ()
        return
    # GFX11 Guide §5.3.1.5 orders ordinary indexed LDS operations.
    # Stores still terminate every editing interval. Never expose a
    # previously completed store. Only younger returning loads can survive.
    incoming = _incoming(p, counter, indexed_writes=indexed_writes)
    if not incoming:
        return
    active, cuts = _shared(loops)
    cuts.update(cfg(p)[1])
    start = None
    end = -1
    for i in sorted(active):
        x = p.code[i]
        kind = _kind(counter, x)
        opaque = kind is None or isinstance(kind, int) and x.text != _text(counter, kind)
        if start is not None and (opaque or i in cuts or i != end):
            yield start - 1, end, incoming[start]
            start = None
        if not opaque and start is None and incoming.get(i) is not None:
            start = i
        end = i + 1
        if kind == "barrier" and start is not None:
            yield start - 1, end, incoming[start]
            start = None
    if start is not None:
        yield start - 1, end, incoming[start]


def _overlap(x, rank, p):
    return any(_conflict(x, p.code[j]) for j in rank)


def _conflict(x, producer):
    return set(producer.writes).intersection(x.reads + x.writes) or set(
        producer.reads
    ).intersection(x.writes)


def prove(p, loops, counter, fixes, inserts, *, indexed_writes=False):
    """Check arbitrary static index -> integer limit maps. No search dependence."""
    validate(p)
    require(
        fixes and not set(fixes).intersection(inserts), "empty or overlapping ladder"
    )
    require(
        all(
            type(i) is int and type(n) is int and 0 <= n <= 62
            for edits in (fixes, inserts)
            for i, n in edits.items()
        ),
        "invalid ladder edit",
    )
    seen = set()
    rows = []
    loops = tuple(loops)
    local = list(_regions(p, loops, counter))
    inherit = any(not any(a < i < b for a, b in local) for i in fixes)
    require(not indexed_writes or (counter == "lgkm" and inherit), "bad indexed prefix")
    for a, b, seed in _spans(p, loops, counter, inherit, indexed_writes=indexed_writes):
        if not any(a < i < b for i in fixes):
            continue
        # Track both actual suffix identities, independently of the generator's
        # prefix arithmetic. Their difference is the only new exposure.
        base = list(seed)
        candidate = list(seed)
        trace = []
        for i in range(a + 1, b):
            x = p.code[i]
            kind = _kind(counter, x)
            if i in inserts:
                n = inserts[i]
                require(
                    kind in ("other", "read", "barrier")
                    and not x.op.startswith("s_wait")
                    and len(base) <= n < len(candidate),
                    "unexpected ladder guard",
                )
                candidate = candidate[-n:] if n else []
                seen.add(i)
            if i in fixes:
                n = fixes[i]
                require(
                    isinstance(kind, int) and kind < n <= len(candidate),
                    "not a relaxed wait",
                )
                seen.add(i)
            if isinstance(kind, int):
                n = fixes.get(i, kind)
                base = base[-kind:] if kind else []
                candidate = candidate[-n:] if n else []
            else:
                split = len(candidate) - len(base)
                require(
                    all(not _overlap(x, rank, p) for rank in candidate[:split]),
                    "exposed pending load",
                )
                if kind == "barrier":
                    require(candidate == base, "open barrier")
                if kind == "read":
                    base.append((i,))
                    candidate.append((i,))
            require(
                len(candidate) >= len(base)
                and candidate[len(candidate) - len(base) :] == base,
                "bad suffix",
            )
            if counter == "lgkm":
                delta = candidate[:len(candidate)-len(base)]
                require(all(p.code[j].memory == "ds:R" for rank in delta for j in rank),
                        "exposed LDS write")
            if i in fixes or i in inserts:
                trace.append([i, len(base), len(candidate)])
        require(base == candidate, "open ladder exit")
        row = [a, b, trace]
        if inherit:
            row.append([sorted(rank) for rank in seed])
        rows.append(row)
    require(seen == set(fixes) | set(inserts), "unanchored ladder edit")

    def keys(edits):
        return {str(i): edits[i] for i in sorted(edits)}

    proof = {
        "ladder": {
            "policy": ("indexed-first-use-v1" if indexed_writes else
                       "cfg-first-use-v2" if inherit else "ordered-first-use-v1"),
            "parent": digest(p.source),
            "counter": counter,
            "fixes": keys(fixes),
            "original": keys({i: _kind(counter, p.code[i]) for i in fixes}),
            "inserts": keys(inserts),
            "regions": rows,
        }
    }
    if inserts:
        proof["guards"] = sorted(inserts)
    return proof


def _maps(proof):
    row = proof.get("ladder") if isinstance(proof, dict) else None
    require(
        isinstance(row, dict) and row.get("counter") in ("vm", "lgkm"), "invalid ladder"
    )

    def edits(key):
        d = row.get(key)
        require(
            isinstance(d, dict)
            and all(
                isinstance(i, str)
                and i.isdecimal()
                and str(int(i)) == i
                and type(n) is int
                and 0 <= n <= 62
                for i, n in d.items()
            ),
            "bad ladder edits",
        )
        return {int(i): n for i, n in d.items()}

    return row["counter"], edits("fixes"), edits("inserts")


def replay(p, loops, proof):
    """Cold revalidation, including all supplied paths and Mode 2 backedges."""
    counter, fixes, inserts = _maps(proof)
    indexed = proof["ladder"].get("policy") == "indexed-first-use-v1"
    require(
        digest(prove(p, loops, counter, fixes, inserts, indexed_writes=indexed)) == digest(proof),
        "ladder proof drift",
    )
    edits = {i: _text(counter, n) for i, n in fixes.items()}
    edits.update(
        {i: _text(counter, n) + "\n    " + p.code[i].text for i, n in inserts.items()}
    )
    child = parse(p.render(list(range(len(p.code))), edits, flat=True))
    require(
        child.labels
        == {k: v + sum(i < v for i in inserts) for k, v in p.labels.items()}
        and [x.text for x in child.code]
        == [s.strip() for x in p.code for s in edits.get(x.id, x.text).splitlines()],
        "ladder source drift",
    )
    validate(child)
    return child


def _plan(p, counter, a, b, batch, seed=()):
    """Minimize completion at each first use, optionally round up in batches."""
    loads = list(seed)
    old = new = 0
    fixes = {}
    guards = {}
    useful = False
    for i in range(a + 1, b):
        x = p.code[i]
        kind = _kind(counter, x)
        count = len(loads)
        if isinstance(kind, int):
            old = max(old, count - kind)
            if counter == "lgkm":
                # Preserve at least the original completed store prefix
                # including every alternative at a CFG join.
                for k in range(old-1, new-1, -1):
                    if any(p.code[j].memory != "ds:R" for j in loads[k]):
                        new = k+1
                        break
            if i + 1 == b:
                new = max(new, count - kind)
            elif count - new > kind:
                # Keep the original slot and its instruction ID.
                if count - new > 62:
                    return {}, {}
                fixes[i] = count - new
            continue
        if old > new:
            need = next(
                (j + 1 for j in range(old - 1, new - 1, -1) if _overlap(x, loads[j], p)),
                new,
            )
            if i + 1 == b:
                need = old
            if need > new:
                new = min(old, new + ((need - new + batch - 1) // batch) * batch)
                n = count - new
                if n > 62 or x.op.startswith("s_wait"):
                    return {}, {}
                # Reuse an adjacent wait instead of inserting a second one.
                if i - 1 in fixes and n >= _kind(counter, p.code[i - 1]):
                    if n == _kind(counter, p.code[i - 1]):
                        del fixes[i - 1]
                    else:
                        fixes[i - 1] = n
                else:
                    guards[i] = n
            if old > new and not x.op.startswith("s_wait"):
                useful = True
        if kind == "read":
            loads.append((i,))
    if old != new or not useful:
        return {}, {}
    return fixes, guards


def variants(p, loops, limit=12, counter="vm", *, indexed_writes=False):
    """All-region first-use, coarser confirmations, then individual regions."""
    if limit <= 0:
        return
    loops = tuple(loops)
    local = list(_spans(p, loops, counter, False))
    inherited = list(_spans(p, loops, counter, True, indexed_writes=indexed_writes))
    added = set()
    if indexed_writes:
        require(counter == "lgkm", "indexed stores require the LGKM queue")
        # Preserve the original stream and its exact budget. Only emit
        # programs exercising a wait that the read-only search cannot edit.
        known = _incoming(p, counter)
        added = {i for a,b,_ in inherited for i in range(a+1,b)
                 if known.get(i) is None and isinstance(_kind(counter, p.code[i]), int)}
        if not added:
            return

    def proposals(regions):
        parts = []
        for batch in (1, 2, 4, 8):
            fixes = {}
            guards = {}
            for a, b, seed in regions:
                d, g = _plan(p, counter, a, b, batch, seed)
                if d and batch == 1:
                    parts.append((d, g))
                fixes.update(d)
                guards.update(g)
            yield fixes, guards
        yield from parts

    seen = set()
    for fixes, inserts in chain(proposals(inherited), proposals(local)):
        key = digest([fixes, inserts])
        if not fixes or key in seen or indexed_writes and added.isdisjoint(fixes):
            continue
        proof = prove(p, loops, counter, fixes, inserts, indexed_writes=indexed_writes)
        child = replay(p, loops, proof)
        seen.add(key)
        label = "indexed_" if indexed_writes else ""
        yield f"ladder_{counter}_{label}{len(seen)}", child, proof
        if len(seen) >= limit:
            return


def check_binary(original, built, proof, order):
    """Verify a replayed candidate against the pre-permutation machine code."""
    counter, fixes, inserts = _maps(proof)
    pcs = original["pcs"].copy()
    require(
        sorted(order) == list(range(len(pcs))) == [r["id"] for r in pcs],
        "bad ladder permutation",
    )
    require(
        fixes
        and set(inserts).isdisjoint(fixes)
        and sorted(inserts) == proof.get("guards", [])
        and all(i < len(pcs) for i in set(inserts) | set(fixes)),
        "bad ladder identity",
    )
    clauses = [{"start": i} for i in sorted(inserts)]
    require(
        expanded_order(order, clauses) == [r["id"] for r in built["pcs"]],
        "ladder identity drift",
    )
    shift = 10 if counter == "vm" else 4
    mask = 63 << shift
    base = 0xBF89FFF7 ^ mask

    def encoding(n):
        return f"{base | n << shift:08X}"

    for i, n in fixes.items():
        r = pcs[order[i]]
        previous = proof["ladder"].get("original", {}).get(str(i))
        require(
            type(previous) is int
            and 0 <= previous < n
            and r["encoding"].upper() == encoding(previous),
            "bad original ladder wait",
        )
        pcs[order[i]] = dict(r, encoding=encoding(n))
    check_hints(
        dict(original, pcs=pcs),
        built,
        clauses,
        ladder=[encoding(inserts[i]) for i in sorted(inserts)],
    )
