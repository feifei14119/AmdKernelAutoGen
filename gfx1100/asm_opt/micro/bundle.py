"""Issue the union of physical operands needed by successive consumers.

Two separate lanes: stable merge of counters, or homogeneous inversions
behind an all-path completion proof. Never change an instruction or wait.
"""

from collections import defaultdict

from ..analysis import cfg
from ..core import digest, require
from ..depctr import validate
from ..frontend import parse
from ..group.proof import drain
from ..reorder import versions
from . import frontier, streams
from . import generations as g


def read(x):
    return bool(streams.stream(x) and x.memory.endswith(":R"))


def windows(p, loops, allowed, scopes, policy):
    require(policy in ("merge", "rank"), "invalid bundle policy")
    _, segments = g.ranges(p, loops, allowed, [sorted(s) for s in scopes])
    for s in segments:
        start = None
        track = None
        for i in s:
            x = p.code[i]
            mem = read(x)
            ok = mem or g.vector(x) or g.scalar(x)
            if not ok or (mem and policy == "rank" and track and x.counter != track):
                if start is not None and track:
                    yield range(start, i)
                start = track = None
            if ok:
                if start is None:
                    start = i
                if mem:
                    track = x.counter
        if start is not None and track:
            yield range(start, s.stop)


def consumers(p, loops):
    """Estimate first-use order from concrete dynamic positions and operand versions."""
    # Search only. Walk the supplied path twice for cyclic effects. No
    # inference about counter progress or static addressing from this pass.
    uses = defaultdict(set)
    for loop in loops:
        ids = list(loop["positions"])
        defs = {}
        for n, i in enumerate(ids + ids):
            x = p.code[i]
            for r in x.reads:
                if r in defs:
                    j, m = defs[r]
                    if m < len(ids):
                        uses[j].add((n - m, i))
            for r in x.writes:
                if read(x):
                    defs[r] = (i, n)
                else:
                    defs.pop(r, None)
    return uses


def _dependencies(code, s, extra, merge):
    pred = frontier.predecessors(code, s)
    last = {}
    for i in s:
        pred[i].update(j for j in extra.get(i, ()) if j in s)
        key = code[i].counter if read(code[i]) else ""
        if not key or merge:
            if key in last:
                pred[i].add(last[key])
            last[key] = i
    return pred


def _plan(code, s, pred, uses, hoist):
    # The key is the first consumer, not the age of the producer. After
    # scheduling the last member of each union, the entire prefix is ready
    # to be retired by a separately certified counter transformation.
    needs = {
        i: min((i + d for d, _ in uses.get(i, ())), default=float("inf"))
        for i in s
        if read(code[i])
    }
    if not needs or not any(i in uses for i in needs):
        return
    ready = {i for i in s if not pred[i]}
    out = defaultdict(list)
    remain = {i: len(pred[i]) for i in s}
    for i in s:
        for j in pred[i]:
            out[j].append(i)
    order = []
    for k in s:
        available = [i for i in ready if i in needs] if hoist or k in needs else []
        if available:
            i = min(available, key=lambda i: (needs[i], i))
        elif not hoist:
            if k not in ready or k in needs:
                return
            i = k
        else:
            i = min(ready)
        ready.remove(i)
        order.append(i)
        for j in out[i]:
            remain[j] -= 1
            if not remain[j]:
                ready.add(j)
    if order == list(s):
        return
    # Reject shifts without a useful improvement to an entire contiguous
    # prefix. Individual operands can move later within that prefix.
    old = new = -1
    pos = {i: j for i, j in zip(order, s)}
    groups = defaultdict(list)
    for i, k in needs.items():
        if k != float("inf"):
            groups[k].append(i)
    useful = False
    for k, ids in sorted(groups.items()):
        old = max(old, max(ids))
        new = max(new, max(pos[i] for i in ids))
        if new > old:
            return
        useful |= new < old
    if useful:
        return order


def _full(p, s, graph):
    # Keep every returned value untouched throughout the interval up to the
    # common completion point. No subsequent partial wait may distinguish
    # a moved request from the same physical slot in the original queue.
    loads = [i for i in s if read(p.code[i])]
    regs = set()
    for i in s:
        x = p.code[i]
        require(
            not regs.intersection(x.reads + x.writes),
            "bundle touches pending destination",
        )
        if read(x):
            regs.update(x.writes)
    return drain(p, graph, loads[-1], regs, p.code[loads[-1]].counter)


def _graph(p):
    succ, blocks = cfg(p)
    return {"successors": succ, "blocks": blocks}


def replay(p, loops, proof, *, allowed, scopes, extra=()):
    """All authority is recomputed from the committed parent and its edges."""
    validate(p, mandatory=True)
    require(
        g.allocation.direct_versions(p) and frontier.sortable(p.code),
        "unsupported bundle program",
    )
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    loops = tuple(loops)
    require(
        isinstance(proof, dict)
        and set(proof) == {"parent", "policy", "order"}
        and isinstance(proof["order"], list),
        "unsupported bundle edit",
    )
    ids = list(range(len(p.code)))
    order = proof["order"]
    require(
        all(type(i) is int for i in order)
        and sorted(order) == ids
        and order != ids
        and proof["parent"] == digest(p.source),
        "invalid bundle permutation",
    )
    pos = {i: j for j, i in enumerate(order)}
    require(
        all(
            0 <= e.src < len(order)
            and 0 <= e.dst < len(order)
            and (
                e.distance > 0
                or (e.distance == 0 and e.src < e.dst and pos[e.src] < pos[e.dst])
            )
            for e in extra
        ),
        "bundle operator edge",
    )
    for scope in scopes:
        require(
            all(0 <= i < len(order) for i in scope)
            and {order[i] for i in scope} == set(scope),
            "bundle scope drift",
        )
    changed = {i for i in ids if pos[i] != i}
    graph = _graph(p)
    rank_swaps = False
    edited = []
    for s in windows(p, loops, allowed, scopes, proof["policy"]):
        if changed.isdisjoint(s):
            continue
        seq = order[s.start : s.stop]
        require(sorted(seq) == list(s), "escaped bundle window")
        changed.difference_update(s)
        edited.append(s)
        require(
            [i for i in s if not read(p.code[i])]
            == [i for i in seq if not read(p.code[i])],
            "changed fixed stream",
        )
        require(
            versions(p.code, s) == versions(p.code, seq), "bundle register versions"
        )
        pred = frontier.predecessors(p.code, s)
        require(
            all(pos[j] < pos[i] for i in s for j in pred[i]),
            "bundle register dependency",
        )
        if proof["policy"] == "merge":
            for counter in {p.code[j].counter for j in s if read(p.code[j])}:
                require(
                    [i for i in s if p.code[i].counter == counter]
                    == [i for i in seq if p.code[i].counter == counter],
                    "counter order changed",
                )
        elif [i for i in s if read(p.code[i])] != [i for i in seq if read(p.code[i])]:
            _full(p, s, graph)
            rank_swaps = True
    require(not changed, "bundle outside authorized scope")
    streams.stream_order(p.code, ids, order)
    if rank_swaps:
        # Keep the existing whole-block gate in addition to each local proof.
        # In particular it can decline register reuse across distinct groups.
        from ..analysis import dependencies
        from .proof import certify

        certify(p, dependencies(p), order, {}, set().union(*edited), 2, edited)
    child = parse(p.render(order, flat=True))
    require(
        child.labels == p.labels
        and child.boundaries == p.boundaries
        and [x.text for x in child.code] == [p.code[i].text for i in order],
        "bundle render drift",
    )
    require(cfg(child) == cfg(p), "bundle control flow drift")
    validate(child, mandatory=True)
    return child


def variants(p, loops, *, allowed, scopes, extra=()):
    if (
        not p.code
        or p.code[0].dep_mode != 2
        or not frontier.sortable(p.code)
        or not g.allocation.direct_versions(p)
    ):
        return
    loops = tuple(loops)
    scopes = tuple(tuple(sorted(s)) for s in scopes)
    extra = tuple(extra)
    guards = defaultdict(set)
    for e in extra:
        require(
            0 <= e.src < len(p.code)
            and 0 <= e.dst < len(p.code)
            and (e.distance > 0 or e.distance == 0 and e.src < e.dst),
            "invalid bundle edge",
        )
        if not e.distance:
            guards[e.dst].add(e.src)
    uses = consumers(p, loops)
    ids = list(range(len(p.code)))
    graph = _graph(p)
    seen = set()
    for policy in ("merge", "rank"):
        for hoist in (False, True):
            order = ids.copy()
            for s in windows(p, loops, allowed, scopes, policy):
                pred = _dependencies(p.code, s, guards, policy == "merge")
                seq = _plan(p.code, s, pred, uses, hoist)
                if not seq:
                    continue
                if policy == "rank" and [i for i in s if read(p.code[i])] != [
                    i for i in seq if read(p.code[i])
                ]:
                    try:
                        _full(p, s, graph)
                    except ValueError:
                        continue
                order[s.start : s.stop] = seq
            if order == ids or tuple(order) in seen:
                continue
            proof = {"order": order, "policy": policy, "parent": digest(p.source)}
            try:
                child = replay(
                    p, loops, proof, allowed=allowed, scopes=scopes, extra=extra
                )
            except ValueError:
                continue
            seen.add(tuple(order))
            yield "bundle_" + policy + ("_early" if hoist else "_slots"), child, proof


def check_binary(parent, built, proof):
    """Verify the immediate parent, even when a prior stage inserted waits."""
    from ..harness import check_binary as check

    order = proof["order"]
    require(
        sorted(order) == list(range(len(parent["pcs"])))
        and [r["id"] for r in built["pcs"]] == order,
        "bundle identity drift",
    )
    check(parent, built, {})
