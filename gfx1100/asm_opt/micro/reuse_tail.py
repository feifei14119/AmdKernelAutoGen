"""Step-local scheduling by next physical reuse on a concrete Mode 2 parent.

Keep the entire non-vector projection and all physical colors. Move only
independent arithmetic beyond eligible requests. No ordinary wait crossing,
no guard edits, and no assumed retirement credit for a partial guard.
"""

from collections import defaultdict

from ..analysis import cfg
from ..core import digest, require
from ..depctr import _effects
from ..frontend import parse
from ..reorder import versions
from . import braid, edge_lead, frontier, lead_cut, loan, va_window
from . import generations as g
from .witness import ONE


def _parts(p, loops, allowed, scopes):
    for s in va_window._parts(p, loops, allowed, scopes):
        a = s.start
        for i in s:
            if p.code[i].op == "s_waitcnt":
                if a < i:
                    yield range(a, i)
                a = i + 1
        if a < s.stop:
            yield range(a, s.stop)


def _plan(p, segments, edges, targets):
    code = p.code
    effects = _effects(code, range(len(code)))
    future = frontier.future_accesses(p)
    extra = defaultdict(set)
    for e in edges:
        if not e.distance:
            extra[e.dst].add(e.src)
    order = list(range(len(code)))
    for s in segments:
        need = [i for i in s if i in targets]
        if not need:
            continue
        ops = [i for i in s if g.vector(code[i]) and i < need[-1]]
        if not ops:
            continue
        guards = [i for i in s if va_window.guard(code[i])]
        pred = frontier.predecessors(code, s)
        for i in s:
            pred[i].update(extra[i])
        due = {}
        # Complete each old reader before the last release preceding
        # its first collision. This includes conflicts on successor paths.
        for i in ops:
            pending = effects[i][0]
            hit = next(
                (j for j in range(i + 1, s.stop) if effects[j][1] & pending), None
            )
            if hit is None and pending & future[s.stop - 1]:
                hit = s.stop
            due[i] = (
                s.stop
                if hit is None
                else max((j for j in guards if i < j < hit), default=hit)
            )
        for i in reversed(s):
            for j in pred[i]:
                if j in due:
                    due[j] = min(due[j], due.get(i, i))
        # Reserve a later reader for a D1 successor. It is only a proposal.
        # Causal-WAR replay will check independence, ordering and saturation.
        for i in guards:
            if code[i].text != ONE or i not in due.values():
                continue
            reserve = [
                j
                for j in ops
                if j < i < due[j] and not any(due.get(a, i) > i for a in pred[j])
            ]
            if reserve:
                due[min(reserve, key=lambda j: (due[j], -j))] = i
        # Postpone only across a requested load. Bind each movable
        # predecessor to the same or an earlier gap than its successor.
        move = {}
        for j in ops:
            goal = max((t for t in need if j < t < due[j]), default=None)
            if goal is not None:
                move[j] = goal
        for i in reversed(s):
            for j in pred[i]:
                if j in move and move[j] > move.get(i, i):
                    earlier = [t for t in need if j < t <= move.get(i, i)]
                    if earlier:
                        move[j] = earlier[-1]
                    else:
                        del move[j]
        groups = defaultdict(list)
        for j, t in move.items():
            groups[t].append(j)
        out = []
        for i in s:
            if i not in move:
                out.append(i)
            out.extend(groups[i])
        order[s.start : s.stop] = out
    return order


def _context(p, loops, model, kw):
    try:
        _, old, lat = edge_lead._check(p, loops, kw, model)
    except lead_cut._Stop as ex:
        raise ValueError("unsupported reuse model") from ex
    parts = list(_parts(p, loops, kw["allowed"], kw["scopes"]))
    require(
        all(len(s) <= 512 for s in parts)
        and sum(len(s) ** 2 for s in parts) <= 2000000,
        "reuse window budget",
    )
    return parts, old, lat


def _prove(p, loops, kw, parts, old, lat, order):
    code = p.code
    ids = list(range(len(code)))
    require(
        isinstance(order, list)
        and all(type(i) is int for i in order)
        and sorted(order) == ids,
        "bad reuse order",
    )
    pos = {j: i for i, j in enumerate(order)}
    require(
        all(
            e.src in pos
            and e.dst in pos
            and (
                e.distance > 0
                or e.distance == 0
                and e.src < e.dst
                and pos[e.src] < pos[e.dst]
            )
            for e in kw["extra"]
        ),
        "reuse operator edge",
    )
    for scope in kw["scopes"]:
        require({order[i] for i in scope} == set(scope), "reuse scope drift")
    require(
        [i for i in ids if not g.vector(code[i])]
        == [i for i in order if not g.vector(code[i])],
        "reuse non-vector drift",
    )
    # Stable vector order within each immutable partial-wait region is
    # already the domain of edge_lead. Avoid spending online trials twice.
    require(
        [i for i in ids if g.vector(code[i])] != [i for i in order if g.vector(code[i])]
        or any(pos[i] != i and code[i].text == ONE for i in ids),
        "stable merge",
    )
    pending = {i for i in ids if pos[i] != i}
    edited = set()
    for s in parts:
        if pending.isdisjoint(s):
            continue
        row = order[s.start : s.stop]
        require(
            sorted(row) == list(s)
            and versions(code, s) == versions(code, row)
            and all(
                pos[j] < pos[i]
                for i, prev in frontier.predecessors(code, s).items()
                for j in prev
            ),
            "reuse dependence or boundary",
        )
        pending.difference_update(s)
        edited.update(s)
    require(not pending, "reuse outside window")
    q = parse(p.render(order, flat=True))
    require(
        cfg(q) == cfg(p)
        and p.labels == q.labels
        and p.boundaries == q.boundaries
        and [x.text for x in q.code] == [code[i].text for i in order],
        "reuse control drift",
    )
    braid._queue_proof(p, q, order, edited)
    # Includes concrete all-path mandatory Mode 2 validation.
    loan.verify_async(q, range(256))
    new = {
        (order[i], order[j], k, m): v
        for (i, j, k, m), v in edge_lead.audit(q, loops, kw["scopes"]).items()
    }
    require(old.keys() == new.keys(), "reuse endpoint drift")
    gains = []
    for key, v in sorted(old.items()):
        i, j, cut, kind = key
        bound = lat.get(i, v)
        require(new[key] >= min(v, bound), "reuse shortened gap")
        if (
            i in lat
            and kind == "wait"
            and cut in (1, 2)
            and v < min(bound, new[key])
            and code[i].writes
        ):
            gains.append([i, j, cut, v, new[key], bound])
    require(gains, "no reuse opportunity")
    return q, {"parent": digest(p.source), "order": order, "gains": gains}


def _args(allowed, scopes, extra):
    return {
        "allowed": set(allowed),
        "scopes": tuple(tuple(sorted(s)) for s in scopes),
        "extra": tuple(extra),
    }


def replay(p, loops, model, edit, *, allowed, scopes, extra=()):
    loops = tuple(loops)
    kw = _args(allowed, scopes, extra)
    require(isinstance(edit, dict), "missing reuse edit")
    q, record = _prove(p, loops, kw, *_context(p, loops, model, kw), edit.get("order"))
    require(record == edit and digest(record) == digest(edit), "reuse proof drift")
    return q


def variants(p, loops, model, *, allowed, scopes, extra=()):
    loops = tuple(loops)
    kw = _args(allowed, scopes, extra)
    try:
        parts, old, lat = _context(p, loops, model, kw)
        targets = {
            i
            for (i, j, k, m), v in old.items()
            if k in (1, 2)
            and m == "wait"
            and i in lat
            and v < lat[i]
            and p.code[i].writes
        }
        if not targets:
            return
        order = _plan(p, parts, kw["extra"], targets)
        child, proof = _prove(p, loops, kw, parts, old, lat, order)
    except (ValueError, KeyError, OverflowError):
        return
    yield "deadline", child, proof
