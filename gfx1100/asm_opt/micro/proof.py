"""An explicit gfx1100 proof for disjoint instruction permutations inside a basic block."""

import re

from ..analysis import wait_limits
from ..core import require
from ..isa import MATRIX, LDS_READ, resource
from ..group.proof import DS, drain
from ..reorder import versions
from .sync import FENCES, prove_crossing
from .streams import independent, stream_order

SCALAR = {"s_add_u32", "s_addc_u32", "s_sub_u32", "s_cmp_eq_u32", "s_cmp_gt_u32"}
MOVABLE = SCALAR | {"s_cselect_b32", "s_lshl_b32"}
MEM = {DS, "ds_store_b128", "global_load_b128"}
WAIT = "s_waitcnt"
ADDRESS = {"v_lshlrev_b32", "v_mul_lo_u32", "v_xor_b32", "v_add_nc_u32"}
PREFETCH = {"s_mov_b32", "s_lshl_b32", "s_add_u32", "s_addc_u32", "global_load_b128"}


def prove_read_pair(program, graph, earlier, later):
    """Counter proof only. DAG, fence checks and final version replay still apply."""
    a, b = program.code[earlier], program.code[later]
    require(
        resource(a) == resource(b) in ("global:R", "ds:R")
        and a.counter == b.counter
        and not set(a.writes).intersection(b.writes + b.reads)
        and not set(b.writes).intersection(a.reads),
        "unproven request permutation",
    )
    return drain(program, graph, later, set(a.writes + b.writes), b.counter)


def counter_proof(p, graph, fixes):
    """A VM limit may increase only after an unconditional prior drain.

    Count *all* intervening requests. A label/control transfer ends the proof.
    This does not assume that mixed operations complete in issue order.
    """
    evidence = []
    for i, text in sorted(fixes.items()):
        match = re.fullmatch(r"s_waitcnt vmcnt\(([0-9]+)\)", text)
        old = wait_limits(p.code[i])
        require(match and set(old) == {"vm"} and p.code[i].op == WAIT, "only plain VM waits")
        n = int(match[1])
        require(0 <= n <= 63 and n != old["vm"], "bad VM limit")
        previous = None
        if n > old["vm"]:
            start = max(x for x in graph["blocks"] if x <= i)
            for j in range(i - 1, start - 1, -1):
                x = p.code[j]
                if fixes.get(j, x.text) == "s_waitcnt vmcnt(0)":
                    previous = j
                    break
                if x.op not in ({DS, "ds_store_b128"} | MATRIX):
                    break
            require(previous is not None, "VM requests not proven drained")
        evidence.append(dict(id=i, old=old["vm"], new=n, prior_drain=previous))
    return evidence


def certify(p, graph, order, fixes, allowed, wait_level=0, scopes=(), *, refill_paths=None):
    code = p.code
    base = list(range(len(code)))
    require(
        all(type(i) == int for i in order) and sorted(order) == base, "instruction conservation"
    )
    if refill_paths is not None:
        from ..depctr import DRAIN
        from .refill import transparent, validate_order
        require(wait_level >= 2 and scopes and not fixes, "unscoped refill")
        _, guards = validate_order(p, order, refill_paths, repair=True)
    elif p.code[0].dep_mode == 2:
        from ..depctr import validate
        validate(p, order)
    pos = {i: j for j, i in enumerate(order)}
    changed = {i for i in base if pos[i] != i}
    require((changed or fixes) and (changed | fixes.keys()) <= allowed, "outside certified scope")
    require(
        not fixes or (not changed and wait_level >= 2), "counter changes require isolated proof"
    )
    scope_of = {}
    for k, scope in enumerate(scopes):
        require(
            scope
            and list(scope) == list(range(scope[0], scope[-1] + 1))
            and not scope_of.keys() & set(scope),
            "invalid synchronization scope",
        )
        scope_of.update(dict.fromkeys(scope, k))
    require(
        all(scope_of.get(i) == scope_of.get(pos[i]) for i in changed),
        "instruction crossed a scheduling scope",
    )
    if refill_paths is not None:
        origins = {scope_of[i] for i in changed if i in scope_of and code[i].text == DRAIN}
        require(all(i in allowed and scope_of.get(i) in origins for i in guards),
                "guard outside edited scope")
    crossings = []
    counters = counter_proof(p, graph, fixes)
    # Matrix results may feed C exactly. No D may supply any A/B, including
    # a different static WMMA on a back edge. Unknown forms stay opaque.
    matrices = [x for x in code if x.kind == "wmma"]
    dest = set().union(*(set(x.writes) for x in matrices))
    for x in matrices:
        require(
            x.op in MATRIX
            and not x.fixed
            and len(x.writes) == 8
            and set(x.writes) <= set(x.reads)
            and len(x.reads) == 25
            and not (set(x.reads) - set(x.writes)) & dest,
            "WMMA A/B or C hazard",
        )
    require(versions(code, order) == versions(code, base), "register version changed")
    for e in graph["edges"]:
        if not e.distance and pos[e.src] >= pos[e.dst]:
            require(
                e.kind == "Memory"
                and e.origin == "isa"
                and e.reason == "preserve request order"
                and (
                    code[e.src].op in LDS_READ and code[e.dst].op in LDS_READ
                    or e.src in scope_of and scope_of.get(e.dst) == scope_of[e.src]
                    and (
                        resource(code[e.src]) == resource(code[e.dst]) == "global:R"
                        or independent(code[e.src], code[e.dst])
                    )
                ),
                f"{e.kind} {e.src}->{e.dst}: {e.reason}",
            )
    inversions = 0
    drains = []
    peaks = []
    for a, b in zip(graph["blocks"], graph["blocks"][1:]):
        orig = base[a:b]
        require(set(order[a:b]) == set(orig), "control predicate changed")
        if not changed.intersection(orig):
            continue
        affected = set()
        for i in orig:
            for j in range(i + 1, b):
                if pos[i] < pos[j]:
                    continue
                inversions += 1
                x, y = code[i], code[j]
                ops = {x.op, y.op}
                if refill_paths is not None and transparent(y, x):
                    require(i in scope_of and scope_of.get(j) == scope_of[i]
                            and {i,j} <= allowed, "refill scope")
                    crossings.append(dict(fence=j, instruction=i, kind=y.op, direction="sink"))
                    continue
                if scopes and ops & FENCES:
                    require(
                        wait_level >= 1
                        and {i, j} <= allowed
                        and i in scope_of
                        and scope_of[i] == scope_of.get(j),
                        "outside synchronization scope",
                    )
                    fence, inst = (x, y) if x.op in FENCES else (y, x)
                    crossings.append(prove_crossing(p, graph, fence, inst))
                    continue
                if scopes and i in scope_of and scope_of.get(j) == scope_of[i]:
                    # Check each reversed pair. Across streams also replay
                    # the complete counter projections below.
                    left, right = resource(x), resource(y)
                    require({i, j} <= allowed and left and right, "opaque or fixed boundary")
                    require(
                        not (
                            set(x.writes) & set(y.writes + y.reads) or set(y.writes) & set(x.reads)
                        ),
                        "physical overlap",
                    )
                    if x.memory and y.memory:
                        if independent(x, y):
                            continue
                        require(left == right in ("ds:R", "global:R"), "memory request sequence")
                        if left == "global:R":
                            # Prove each reversal separately. No later drain may hide
                            # an earlier use or partial wait for a different pair.
                            stops = prove_read_pair(p, graph, i, j)
                            drains.append(dict(ids=[i, j], waits=stops, counter="vm"))
                        else:
                            affected.update((i, j))
                    continue
                # Only sink independent integer address ops and literal zeroes
                # behind prefetch. Never move the prefetch requests past each other.
                init = (
                    x.op in ADDRESS or re.fullmatch(r"v_mov_b32 v[0-9]+, 0", x.text)
                ) and y.op in PREFETCH
                shift = x.op == "s_lshl_b32" and y.op in MATRIX
                require(
                    {i, j} <= allowed and (init or shift or ops <= MEM | MOVABLE | {WAIT} | MATRIX),
                    "opaque or fixed boundary",
                )
                require(
                    not any(
                        t.fixed and t.op not in SCALAR | {WAIT, "ds_store_b128", "s_lshl_b32"}
                        for t in (x, y)
                    ),
                    "unsupported operand modifiers",
                )
                require(
                    not (set(x.writes) & set(y.writes + y.reads) or set(y.writes) & set(x.reads)),
                    "physical overlap",
                )
                if init:
                    continue
                if WAIT in ops:
                    # Only hoist independent WMMA across a plain VM wait.
                    # Do not move requests, relax counters or sink consumers.
                    vm = (
                        x.op == WAIT
                        and y.op in MATRIX
                        and re.fullmatch(r"s_waitcnt vmcnt\([0-9]+\)", x.text)
                    )
                    require(
                        wait_level >= 1
                        and len(ops) == 2
                        and ops <= (SCALAR | {WAIT} | MATRIX)
                        and (vm or any(wait_limits(t) == {"lgkm": 0} for t in (x, y))),
                        "wait obligation",
                    )
                    # Moving a consumer before a full drain must not expose any outstanding value.
                    w, t = (x, y) if x.op == WAIT else (y, x)
                    for pending in graph["waits"][w.id]["possible"] if w.id < t.id else ():
                        u = code[pending]
                        require(
                            u.counter not in wait_limits(w)
                            or not set(u.writes) & set(t.reads + t.writes),
                            "pending wait consumer",
                        )
                elif x.memory and y.memory:
                    require(ops == {DS}, "memory request sequence")
                    affected.update((i, j))
                elif len(ops & MOVABLE) > 0:
                    require(not (x.op in MOVABLE and y.op in MOVABLE), "scalar status")
                else:
                    require(ops & MATRIX, "unsupported inversion")
        if affected:
            regs = {r for i in affected for r in code[i].writes}
            require(len(regs) == sum(len(code[i].writes) for i in affected), "DS overlap")
            # Affected requests remain within the same contiguous memory cohort.
            require(max(pos[i] for i in affected) < b, "DS crossed block")
            drains.append(dict(ids=sorted(affected), waits=drain(p, graph, max(affected), regs)))

        # Projection onto VGPRs commutes with live-set difference and union.
        # Keep the actual spellings (including v0 vs v00) and count once.
        outgoing = {
            r for j in graph["successors"][b - 1] for r in graph["live"][j]
            if r.startswith("v") and r[1:].isdigit()
        }

        def peak(ids):
            live = outgoing.copy()
            largest = 0
            for i in reversed(ids):
                live.difference_update(code[i].writes)
                live.update(r for r in code[i].reads if r.startswith("v") and r[1:].isdigit())
                largest = max(largest, len(live))
            return largest

        peaks.append(dict(block=a, before=peak(orig), after=peak(order[a:b])))
    result = dict(inversions=inversions, drains=drains, counters=counters, vgpr_live=peaks)
    projections = []
    for scope in scopes:
        projected = stream_order(code, scope, order[scope[0] : scope[-1] + 1])
        if projected is not None:
            projections.append(projected)
    if projections:
        result["streams"] = projections
    if refill_paths is not None:
        result["guards"] = guards
    if crossings:
        result["crossings"] = crossings
    return result
