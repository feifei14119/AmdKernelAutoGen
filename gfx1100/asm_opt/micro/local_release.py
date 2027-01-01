"""Local witness placement on a certified Mode 2 parent, without recoloring."""

from collections import defaultdict, deque

from ..analysis import cfg, wait_limits
from ..causal_war import _check, independent
from ..core import require
from ..depctr import DRAIN, _effects
from . import bridge, frontier, generations as g, slide, witness


def _gaps(code, loops, order):
    """Vector opportunities before each observed wait and first use, per path."""
    result = {}
    for k, path in enumerate(loops):
        reads, queues = {}, defaultdict(deque)
        rank = serial = 0
        for _ in range(2 if path.get("period") else 1):
            for pc in path["positions"]:
                i = order[pc]
                x = code[i]
                for r in x.reads:
                    if r in reads:
                        key, issued = reads[r]
                        result.setdefault(("use", key), rank - issued)
                for r in x.writes:
                    reads.pop(r, None)
                if x.memory:
                    key = (k, serial, i)
                    serial += 1
                    queues[x.counter].append((key, rank))
                    for r in x.writes:
                        reads[r] = (key, rank)
                for c, n in wait_limits(x).items():
                    if n < 63:
                        while len(queues[c]) > n:
                            key, issued = queues[c].popleft()
                            result["wait", key] = rank - issued
                rank += g.vector(x)
    return result


def _plans(p, parts, extra, decoded, radius):
    """Propose disjoint single insertions, never crossing a second cut."""
    code = p.code
    future = frontier.future_accesses(p)
    waits = bridge.wait_view(p, fifo=True)
    pred = defaultdict(set)
    for e in extra:
        if not e.distance:
            pred[e.dst].add(e.src)
    for s in parts:
        for i, deps in frontier.predecessors(code, s).items():
            pred[i].update(deps)
        start = s.start
        for d in s:
            if code[d].text != DRAIN:
                continue
            begin, start = start, d + 1
            if begin >= d:
                continue
            users = [j for j in range(begin, d) if j in decoded]
            if not users:
                continue
            u = users[-1]
            need = future[d]

            def touches(i):
                _, dest, src = decoded[i]
                return need & (dest | ((dest | src) << 256))

            if not touches(u):
                continue
            # First prefer leaving requests unmoved, then borrow a later
            # vector. Whole-CFG replay decides whether the successor counts.
            for v in [
                *range(u - 1, max(begin - 1, d - radius - 1), -1),
                *range(d + 1, min(s.stop, d + radius + 1)),
            ]:
                if code[v].text == DRAIN:
                    break
                if (
                    v not in decoded
                    or touches(v)
                    or not independent(code, u, v, decoded)
                ):
                    continue
                if v < d:
                    crossed = range(v + 1, d)
                    if any(v in pred[j] for j in crossed):
                        continue
                else:
                    crossed = range(d, v)
                    if pred[v].intersection(crossed):
                        continue
                if any(
                    bridge.fence(code[j]) and bridge.blocked(p, waits, j, v)
                    for j in crossed
                ):
                    continue
                yield d, v
                start = max(start, v + 1)
                break


def _order(p, parts, moves):
    seq = list(range(len(p.code)))
    last = -1
    for move in moves:
        require(type(move) is list and len(move) == 2, "invalid local release action")
        d, v = move
        require(
            type(d) is int
            and type(v) is int
            and 0 < abs(d - v) <= 24
            and min(d, v) > last
            and any(d in s and v in s for s in parts)
            and p.code[d].text == DRAIN
            and g.vector(p.code[v])
            and not any(
                p.code[i].op == "s_waitcnt_depctr"
                for i in range(min(d, v) + 1, max(d, v))
            ),
            "invalid local release move",
        )
        last = max(d, v)
        target = d - (v < d)
        require(target != v, "empty local move")
        seq.insert(target, seq.pop(v))
    return seq


def _prove(p, parts, loops, active, extra, moves, before, advisory):
    seq = _order(p, parts, moves)
    gaps = _gaps(p.code, loops, seq)
    require(gaps.keys() == before.keys(), "request endpoints changed")
    loss = [before[k] - v for k, v in gaps.items() if before[k] > v]
    require(max(loss, default=0) <= 1, "lost request distance")
    q, motion = slide._prove(p, parts, seq, extra)
    targets = {d + int(v > d): [d, v] for d, v in moves}
    if advisory:
        # Prune the obligations which would need another wait. Never
        # insert a new event or accept these estimates as a proof.
        pending, _ = witness._plan(
            q,
            cfg(q)[0],
            _effects(q.code, range(len(q.code))),
            _check(q, None),
            set(targets),
            set(),
            True,
        )
        if pending:
            return [m for i, m in targets.items() if i not in pending]
    child, proof = witness.replay(q, active, sorted(targets), [])
    proven = {
        w["wait"]
        for row in proof["readers"]
        for w in row["witnesses"]
        if w.get("successor") == w["wait"] - 1
    }
    if advisory and set(targets) - proven:
        return [m for i, m in targets.items() if i in proven]
    require(proven >= set(targets), "missing local witness")
    return child, dict(moves=moves, motion=motion, witness=proof, loss=len(loss))


def replay(p, loops, allowed, scopes, extra, moves):
    """Derive both the intermediate schedule and final release from parent PCs."""
    loops, allowed, scopes, extra = (
        tuple(loops),
        set(allowed),
        tuple(scopes),
        tuple(extra),
    )
    parts = slide._parts(p, loops, allowed, scopes)
    require(moves and len(moves) <= 256, "bad local move count")
    return _prove(
        p,
        parts,
        loops,
        set(allowed),
        extra,
        moves,
        _gaps(p.code, loops, list(range(len(p.code)))),
        False,
    )


def variants(p, loops, *, allowed, scopes, extra=(), limit=2):
    loops, allowed, scopes, extra = (
        tuple(loops),
        set(allowed),
        tuple(scopes),
        tuple(extra),
    )
    if (
        limit <= 0
        or not p.code
        or len(p.code) > 8192
        or sum(len(x["positions"]) for x in loops) > 16384
        or len(extra) > 100000
        or len(loops) > 256
    ):
        return
    try:
        decoded = _check(p, None)
        parts = slide._parts(p, loops, allowed, scopes)
    except ValueError:
        return
    if not decoded or len(parts) > 256 or any(len(s) > 512 for s in parts):
        return
    before = _gaps(p.code, loops, list(range(len(p.code))))
    seen = set()
    emitted = set()
    for radius in (4, 12, 24):
        moves = list(_plans(p, parts, extra, decoded, radius))[:256]
        for _ in range(4):
            if not moves or tuple(map(tuple, moves)) in seen:
                break
            seen.add(tuple(map(tuple, moves)))
            try:
                out = _prove(
                    p,
                    parts,
                    loops,
                    set(allowed),
                    extra,
                    [list(m) for m in moves],
                    before,
                    True,
                )
            except ValueError:
                break
            if isinstance(out, list):
                moves = out
                continue
            emitted.add(tuple(map(tuple, moves)))
            yield str(radius), *out
            limit -= 1
            if not limit:
                return
            break

    # A later guard can independently discharge a borrowed reader's own WAR.
    # The future-union filter cannot see this. Retry with concrete CFG proof.
    pending = deque([_next_readers(p, parts, decoded, extra)])
    for trial in range(8):
        if not pending or not limit:
            break
        moves = pending.popleft()
        if not moves:
            continue
        try:
            out = _prove(p, parts, loops, set(allowed), extra, moves, before, False)
        except ValueError:
            if len(moves) > 1:
                half = len(moves) // 2
                pending.extend((moves[:half], moves[half:]))
            continue
        if tuple(map(tuple, moves)) not in emitted:
            yield f"cfg{trial}", *out
            limit -= 1


def _next_readers(p, parts, decoded, extra):
    """Try an independent ready successor before each full guard.

    Later uses of the new reader's operands need their own protection. Do
    not predict safety here or infer retirement from instruction distance.
    """
    pred = defaultdict(set)
    for edge in extra:
        if not edge.distance:
            pred[edge.dst].add(edge.src)
    moves = []
    for s in parts:
        last = guard = None
        for i in s:
            if p.code[i].text == DRAIN:
                guard = i
            elif i in decoded:
                if (
                    last is not None and guard is not None
                    and i - guard <= 24
                    and not pred[i].intersection(range(guard, i))
                    and independent(p.code, last, i, decoded)
                ):
                    moves.append([guard, i])
                last, guard = i, None
    return moves[:256]


def check_binary(control, built, proof):
    """Compare parent PCs after a width-preserving permutation and D0→D1 edits."""
    seq = proof["motion"]["depctr"]["merged_order"]
    before, after = control["pcs"], built["pcs"]
    require(
        len(before) == len(after) == len(seq)
        and sorted(seq) == list(range(len(seq)))
        and [r["id"] for r in after] == seq
        and control["metadata"] == built["metadata"],
        "local release binary order",
    )
    changed = set(proof["witness"]["changed"])
    require(
        changed
        and changed <= set(range(len(seq)))
        and not proof["witness"]["inserted"],
        "invalid local waits",
    )
    for j, i in enumerate(seq):
        old, new = (r["encoding"].upper() for r in (before[i], after[j]))
        if j in changed:
            require((old, new) == ("BF880F9F", "BF881F9F"), "expected D0 to D1")
        else:
            require(old == new, "local release encoding changed")
