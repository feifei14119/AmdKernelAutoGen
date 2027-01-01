"""Propose schedules by last-use pressure. Normal DAG and operator proof still required."""

from collections import Counter, defaultdict
from .scheduling import windows
from ..isa import resource


def orders(p, graph, allowed):
    code = p.code
    base = list(range(len(code)))
    pred = defaultdict(set)
    reuse = defaultdict(dict)
    for e in graph["edges"]:
        if not e.distance:
            pred[e.dst].add(e.src)
        if e.kind == "WAR" and code[e.dst].memory:
            reuse[e.src][e.reason] = e.dst + e.distance * len(code)
    groups = windows(p, graph, allowed)
    seen = {tuple(base)}
    for gap in (1, 0, 2, 4, 8):
        for reverse in (False, True):
            order = base.copy()
            for ws in groups:
                for w in ws:
                    pending = set(w)
                    counts = Counter(r for i in w for r in reuse[i])
                    last = -gap
                    for slot in w:
                        ready = [
                            i for i in sorted(pending) if pred[i].isdisjoint(pending)
                        ]

                        def priority(i):
                            next_write = min(
                                reuse[i].values(), default=2 * len(code) + 1
                            )
                            freed = sum(counts[r] == 1 for r in reuse[i])
                            memory = bool(code[i].memory)
                            return (
                                memory != (slot - last >= gap),
                                -freed,
                                -next_write if reverse and reuse[i] else next_write,
                                resource(code[i]) == "scalar",
                                i,
                            )

                        i = min(ready, key=priority)
                        if code[i].memory:
                            last = slot
                        counts.subtract(reuse[i].keys())
                        order[slot] = i
                        pending.remove(i)
            if tuple(order) not in seen:
                seen.add(tuple(order))
                yield "release_" + str(gap) + ("_reverse" if reverse else ""), order


def frontiers(domain, loops, order):
    """Adjacent drains protecting distinct sets of late VA readers.

    A WAR is only a nomination. Retiming still requires the full CFG proof.
    A path cut may lie between a reader and its later overwrite, but never
    move a wait or its payload across a cut.
    """
    from ..depctr import DRAIN
    from ..bursts import _shared

    code = domain.p.code
    if code[0].dep_mode != 2:
        return
    active, cuts = _shared(loops)
    cuts.update(domain.graph["blocks"])
    for scope in domain.scopes:
        cuts.update((scope[0], scope[-1] + 1))
    active.intersection_update(domain.allowed)
    readers = {
        e.src for e in domain.graph["edges"]
        if e.kind == "WAR" and code[e.dst].memory and code[e.src].op.startswith("v_")
    }
    previous = None
    run = []
    for i, j in enumerate(order):
        if i not in active or i in cuts:
            previous = None
            run = []
        if i not in active:
            continue
        if code[j].op == "s_waitcnt_depctr":
            if code[j].text == DRAIN and run:
                if previous is not None:
                    yield previous, run
                previous = i
            else:
                previous = None
            run = []
        elif j in readers:
            run.append(i)


def layouts(domain, loops, parent, limit=4):
    """Gather readers and their required ancestors before the next overwrite."""
    from .depctr import register_payload

    if limit <= 0 or not domain.accepts(parent):
        return
    regions = {ids[0]: (ids, hard) for ids, _, hard, _ in domain.regions}
    edits = []
    for anchor, targets in frontiers(domain, loops, parent):
        start = anchor + 1
        if start not in regions:
            continue
        ids, hard = regions[start]
        seq = parent[start : min(ids[-1], targets[-1]) + 1]
        # Propagate ineligible ancestors forward. One blocked reader must
        # not suppress an independent reader in the same interval.
        blocked = 0
        for j in seq:
            if not register_payload(domain.p.code[j]) or hard.need[j - start] & blocked:
                blocked |= 1 << (j - start)
        needed = sum(1 << (parent[i] - start) for i in targets if i <= ids[-1]) & ~blocked
        if not needed:
            continue
        # The parent is topological. One reverse pass closes all ancestors.
        for j in reversed(seq):
            if needed >> (j - start) & 1:
                needed |= hard.need[j - start]
        head = [j for j in seq if needed >> (j - start) & 1]
        if len(head) < len(seq):
            edits.append((start, head + [j for j in seq if not needed >> (j - start) & 1]))
    seen = {tuple(parent)}
    for subset in (edits, edits[::2], edits[1::2], *([x] for x in edits)):
        seq = parent.copy()
        for start, block in subset:
            seq[start : start + len(block)] = block
        if tuple(seq) not in seen and domain.accepts(seq):
            seen.add(tuple(seq))
            yield seq
            if len(seen) > limit:
                break
