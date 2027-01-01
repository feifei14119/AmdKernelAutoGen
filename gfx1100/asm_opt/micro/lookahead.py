"""Offer a real independent arithmetic successor before a release point.

The result is a full-wait schedule; no time, opcode pair or instruction
count is a safety certificate for changing a guard.
"""

from collections import defaultdict
from ..causal_war import _check, independent
from ..depctr import DRAIN, mask, validate
from . import anchors, bridge, frontier, generations as g


def arrange(p, spans, edges, *, far=False, borrow=True):
    code = p.code
    decoded = _check(p, None)
    future = frontier.future_accesses(p)
    waits = bridge.wait_view(p, fifo=True)
    out = list(range(len(code)))
    pred = defaultdict(set)
    for a, b in edges:
        pred[b].add(a)
    for s in spans:
        part = list(s)
        if not any(i in decoded for i in part):
            continue
        for i, req in frontier.predecessors(code, part).items():
            pred[i].update(req)
        start = 0
        for d in [i for i in part if code[i].text == DRAIN]:
            stop = part.index(d)
            work = [i for i in part[start:stop] if g.vector(code[i])]
            need = future[d]

            def touches(i):
                return (
                    mask(code[i].text.split(",")[0]) | (mask(code[i].text) << 256)
                ) & need

            if not work or work[-1] not in decoded or not touches(work[-1]):
                start = stop + 1
                continue
            u = work[-1]
            candidates = []
            for k in range(start, len(part) if borrow else stop):
                v = part[k]
                if (
                    v not in decoded
                    or touches(v)
                    or not independent(code, u, v, decoded)
                ):
                    continue
                if k < stop:
                    crossed = part[k + 1 : stop]
                    if any(v in pred[i] for i in crossed):
                        continue
                else:
                    crossed = part[stop:k]
                    if pred[v].intersection(crossed):
                        continue
                if any(
                    bridge.fence(code[i]) and bridge.blocked(p, waits, i, v)
                    for i in crossed
                ):
                    continue
                candidates.append(
                    (int(k > stop), -len(crossed) if far else len(crossed), k)
                )
            if candidates:
                k = min(candidates)[-1]
                v = part.pop(k)
                part.insert(part.index(d), v)
            start = part.index(d) + 1
        out[s.start : s.stop] = part
    return out


def variants(p, loops, *, allowed, scopes, extra=(), limit=6):
    if (
        limit <= 0
        or not p.code
        or p.code[0].dep_mode != 2
        or not frontier.sortable(p.code)
    ):
        return
    validate(p, mandatory=True)
    loops, scopes, extra = tuple(loops), tuple(scopes), tuple(extra)
    kwargs = dict(allowed=allowed, scopes=scopes, extra=extra)
    ids = list(range(len(p.code)))

    def parents():
        yield "fixed", p, ids
        for name, q, z in anchors.variants(p, loops, fifo=True, **kwargs):
            if not z.get("guards"):
                yield name, q, z["depctr"]["merged_order"]

    seen = {tuple(ids)}
    for name, q, seq in parents():
        ix = {j: i for i, j in enumerate(seq)}
        edges = [(ix[e.src], ix[e.dst]) for e in extra if not e.distance]
        _, spans = g.ranges(
            q, loops, allowed, [sorted(s) for s in scopes], include_fences=True
        )
        for k, (far, borrow) in enumerate(((False, True), (True, False), (True, True))):
            try:
                proposal = arrange(q, spans, edges, far=far, borrow=borrow)
                order = [seq[j] for j in proposal]
                if order == seq or tuple(order) in seen:
                    continue
                z = dict(
                    depctr=dict(
                        merged_order=order,
                        moves={},
                        limits={},
                        arithmetic=True,
                        fifo=True,
                        anchors=True,
                    )
                )
                child = anchors.replay(p, loops, z, **kwargs)
            except ValueError:
                continue
            seen.add(tuple(order))
            yield f"lookahead_{name}_{k}", child, z
            if len(seen) > limit:
                return
