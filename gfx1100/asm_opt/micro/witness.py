"""Try narrower waits only with a fresh causal WAR proof on the entire CFG."""

from bisect import bisect_left

from ..analysis import cfg
from ..causal_war import independent
from ..bursts import check_hints, expanded_order
from ..core import require
from ..depctr import DRAIN, validate
from ..frontend import _expand_program
from .generations import vector

ONE = DRAIN.replace("(0)", "(1)")


def _slots(p, allowed):
    """Select request prefixes, never touch clause interiors or path entries."""
    from gpu_sim.isa import decode

    _, cuts = cfg(p)
    excluded = set(cuts)
    for i, x in enumerate(p.code):
        if x.op == "s_clause":
            excluded.update(range(i, i + decode(x.text).width + 1))
    readers = set()
    for x in p.code:
        if vector(x):
            readers.update(x.reads)
    active = False
    result = []
    for i, x in enumerate(p.code):
        if i in excluded or i not in allowed:
            active = False
        if x.text == DRAIN:
            active = False
        elif vector(x):
            active = True
        elif (
            active
            and x.memory in ("global:R", "ds:R")
            and readers.intersection(x.writes)
        ):
            if i in allowed and i not in excluded:
                result.append(i)
                active = False
    return result


def replay(p, allowed, edits, guards):
    """Only old full waits and explicitly new partial waits can change."""
    from ..depctr import war_proof

    validate(p, mandatory=True)
    require(
        edits
        and all(
            type(i) is int
            and 0 <= i < len(p.code)
            and i in allowed
            and p.code[i].text == DRAIN
            for i in edits
        ),
        "bad witness wait",
    )
    require(
        sorted(set(edits)) == edits
        and all(type(i) is int for i in guards)
        and sorted(set(guards)) == guards
        and set(guards) <= set(_slots(p, allowed)),
        "bad witness insert",
    )
    fixes = {i: ONE for i in edits}
    fixes.update({i: ONE + "\n    " + p.code[i].text for i in guards})
    # This Mode 2-only path needs the concrete WAR evidence. Run the full
    # proof once on the fresh expansion, without discarding its result.
    q = _expand_program(p.render(list(range(len(p.code))), fixes, flat=True))
    proof = war_proof(q)
    lines = [ONE if i in edits else x.text for i, x in enumerate(p.code)]
    for i in reversed(guards):
        lines.insert(i, ONE)

    def lift(i):
        return i + bisect_left(guards, i)

    require(
        [x.text for x in q.code] == lines
        and {name: lift(i) for name, i in p.labels.items()} == q.labels
        and {lift(i) for i in p.boundaries} == q.boundaries,
        "witness program drift",
    )
    require(proof, "no causal use")
    return q, dict(changed=edits, inserted=guards, readers=proof)


def _reachable_uses(succ, effects):
    """Union of later request operands up to the next retained full wait."""
    from collections import deque

    pred = [[] for _ in effects]
    for i, children in succ.items():
        for j in children:
            pred[j].append(i)
    uses = [use for _, use, _, _ in effects]
    todo = deque(i for i, bits in enumerate(uses) if bits)
    while todo:
        j = todo.popleft()
        for i in pred[j]:
            if effects[i][2] and uses[j] & ~uses[i]:
                uses[i] |= uses[j]
                todo.append(i)
    return uses


def _cover(choices):
    """One guard per unsatisfied path obligation, then drop redundant ones."""
    selected = 0
    used = []
    for options in sorted(choices, key=lambda mask: (mask.bit_count(), mask)):
        if not selected & options:
            i = options.bit_length() - 1
            selected |= 1 << i
            used.append(i)
    for i in reversed(used):
        if not any(mask & selected == 1 << i for mask in choices):
            selected ^= 1 << i
    return {i for i in used if selected & (1 << i)}


def _plan(p, succ, base, decoded, changed, slots, gather=False):
    """Predict cuts, never permissions. Replay checks the real expanded child.

    Scan each producer only while some downstream memory operand may
    intersect it. Keep the last original cut on each path, and remember an
    optional request prefix only after a consumer of this exact definition.
    """
    from ..causal_war import _bounds

    projected = base.copy()
    for i in changed | slots:
        # A slot is immediately before a non-VALU load. Its count bound
        # does not change between the inserted instruction and that load.
        add, use, _, ordered = base[i]
        projected[i] = add, use, 1, ordered
    bounds, late = _bounds(p.code, succ, projected)
    relevant = _reachable_uses(succ, projected)
    required, keep, choices = set(), set(), set()
    # Control-flow joins may multiply paths. Bound this advisory work
    # independently of the number of subsets of waits in the program.
    budget = len(base) * 96
    for u, (pending, _, _, _) in enumerate(base):
        if not pending or bounds[u] < 0:
            continue
        item = decoded.get(u)
        # Stage 0: no usable definition, 1: seeking its consumer,
        # 2: consumer found, 3: projected guard clears only source WAR.
        stage = release = 0
        if item:
            kind, dest, src = item
            if not dest & late[u]:
                release = (src & ~dest) << 256
                stage = 1
        todo = [(j, stage, None, False, 0) for j in succ[u]]
        visited = set()
        while todo:
            i, phase, last, several, options = state = todo.pop()
            live = pending & relevant[i]
            if phase == 3:
                live &= ~release
            if not live or i in required or state in visited:
                continue
            visited.add(state)
            budget -= 1
            require(budget >= 0, "witness advisory path budget")
            add, use, limit, _ = projected[i]
            if i in changed:
                several = last is not None
                last = i
            if phase == 2 and limit == 1 and bounds[i] < 32:
                if i in slots:
                    options |= 1 << i
                else:
                    phase = 3
                    live &= ~release
            if live & use:
                if options and phase == 2 and not live & use & ~release:
                    choices.add(options)
                    phase = 3
                else:
                    # Every conflict in an otherwise valid parent must
                    # cross a changed D0. Restore it on this path only.
                    require(last is not None, "witness unresolved parent conflict")
                    (keep if several else required).add(last)
                    continue
            if phase == 1:
                other = decoded.get(i)
                if other and other[0] == kind and (
                    other[1] == dest if kind != "word" else other[2] & dest
                ):
                    phase = 2
                elif gather and other and independent(p.code, u, i, decoded):
                    phase = 2
                elif (add | (use >> 256)) & dest:
                    phase = 0
            todo.extend((j, phase, last, several, options if phase == 2 else 0) for j in succ[i])
    # Restore single-cut conflicts first. That can resolve longer paths
    # without sacrificing any of their other waits.
    return required or keep, _cover(choices)


def variants(p, allowed):
    from ..causal_war import _check
    from ..depctr import _effects

    allowed = set(allowed)
    sites = {i for i, x in enumerate(p.code) if x.text == DRAIN and i in allowed}
    if not sites:
        return
    try:
        decoded = _check(p, None)
        if not decoded:
            return
        succ, _ = cfg(p)
        base = _effects(p.code, range(len(p.code)))
        slots = set(_slots(p, allowed))
    except ValueError:
        return
    seen = set()
    for gather in (False, True):
        for label, q, proof in _variants(p, allowed, gather, sites, decoded, succ, base, slots):
            if q.source not in seen:
                seen.add(q.source)
                yield label, q, proof


def _variants(p, allowed, gather, sites, decoded, succ, base, slots):
    # Only planning inputs are shared. Each attempt has independent
    # cuts and every child goes through a fresh concrete replay.
    try:
        changed = sites.copy()
        for _ in range(4):
            keep, guards = _plan(p, succ, base, decoded, changed, slots, gather)
            if not keep:
                try:
                    child, proof = replay(p, allowed, sorted(changed), sorted(guards))
                    break
                except ValueError:
                    # Dropping a request prefix may increase a later
                    # in-flight bound. Retry with the reduced prefix set.
                    if guards == slots:
                        return
                    slots = guards
            else:
                changed -= keep
                if not changed:
                    return
        else:
            return
    except ValueError:
        return
    label = "subset" if changed != sites else "guarded" if guards else "simple"
    yield ("ordered_" if gather else "") + label, child, proof


def order(p, proof):
    return expanded_order(
        list(range(len(p.code))), [dict(start=i) for i in proof["inserted"]]
    )


def check_binary(parent, built, proof):
    """Rebase parent coordinates and match every edited immediate and relocated branch."""
    require(parent["metadata"] == built["metadata"], "witness metadata drift")
    rows = [dict(r, id=i) for i, r in enumerate(parent["pcs"])]
    for i in proof["changed"]:
        require(rows[i]["encoding"].upper() == "BF880F9F", "missing full wait")
        rows[i]["encoding"] = "BF881F9F"
    slots = [dict(start=i) for i in proof["inserted"]]
    require(
        [r["id"] for r in built["pcs"]]
        == expanded_order(list(range(len(rows))), slots),
        "witness binary order",
    )
    check_hints(dict(parent, pcs=rows), built, slots, partial_va=True)
