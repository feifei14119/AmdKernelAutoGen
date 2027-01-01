"""Scoped moves around gfx1100 synchronization. No loop or path speculation."""

import re
from collections import defaultdict

from ..analysis import wait_limits
from ..core import require
from ..isa import resource
from .streams import stream

BARRIER = "s_barrier"
WAIT = "s_waitcnt"
FENCES = {WAIT, BARRIER}


def can_cross(fence, inst):
    # Only register payload crosses a barrier. Disjoint requests can
    # cross a wait for the other counter but never their own wait.
    if fence.op == BARRIER:
        if fence.text != BARRIER:
            return False
    elif fence.op == WAIT:
        if not re.fullmatch(r"s_waitcnt (vm|lgkm)cnt\([0-9]+\)", fence.text):
            return False
        limits = wait_limits(fence)
        if len(limits) != 1 or not set(limits) <= {"vm", "lgkm"}:
            return False
        if inst.memory:
            counter = stream(inst)
            return (
                counter is not None
                and counter not in limits
                and all(n <= 63 for n in limits.values())
            )
    else:
        return False
    return resource(inst) in {"vector", "scalar", "matrix"}


def prove_crossing(p, graph, fence, inst):
    require(can_cross(fence, inst), "unsupported synchronization crossing")
    # Use the union of all outstanding requests, including back edges.
    # In particular a partial wait never proves an operand is ready.
    if inst.id > fence.id:
        if inst.memory:
            require(not graph["waits"][fence.id].get("opaque"), "untracked request")
        for j in graph["waits"][fence.id]["possible"]:
            req = p.code[j]
            if inst.memory:
                # Requests on the other counter cannot be completed by this
                # wait. Their own request+wait order is replayed separately.
                if req.counter not in graph["waits"][fence.id]["limits"]:
                    continue
                require(not set(req.reads).intersection(inst.writes), "pending request source")
            require(
                not set(req.writes).intersection(inst.reads + inst.writes),
                "pending wait consumer",
            )
    return dict(
        instruction=inst.id,
        fence=fence.id,
        kind=fence.op,
        direction="hoist" if inst.id > fence.id else "sink",
    )


def proposals(p, graph, scopes, allowed, max_width):
    """Rotate one independent run across an adjacent fence or wait/barrier pair."""
    groups = defaultdict(list)
    code = p.code
    blocks = set(graph["blocks"])
    for scope in scopes:
        active = set(scope).intersection(allowed)
        for i in scope:
            if i not in active or code[i].op not in FENCES:
                continue
            for end in (i + 1, i + 2):
                if end == i + 2 and (
                    i + 1 not in active or code[i].op != WAIT or code[i + 1].op != BARRIER
                ):
                    continue
                fences = code[i:end]
                for direction in (-1, 1):
                    start = i - 1 if direction < 0 else end
                    j = start
                    while (
                        j in active and abs(j - start) < max_width and code[j].op == code[start].op
                    ):
                        if not all(can_cross(f, code[j]) for f in fences):
                            break
                        left, right = min(i, j), max(end, j + 1)
                        if any(b in blocks for b in range(left + 1, right)):
                            break
                        width = abs(j - start) + 1
                        kind = "cross_barrier" if fences[-1].op == BARRIER else "cross_wait"
                        region = list(range(left, right))
                        pivot = i if direction < 0 else end
                        order = list(range(pivot, right)) + list(range(left, pivot))
                        key = (
                            kind,
                            tuple(f.text for f in fences),
                            direction,
                            code[j].op,
                            width,
                        )
                        groups[key].append(dict(op="schedule_region", region=region, order=order))
                        j += direction
    # Do not combine overlapping instances of an otherwise identical pattern.
    for key, actions in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][-1])):
        chosen = []
        used = set()
        for action in actions:
            if not used.intersection(action["region"]):
                chosen.append(action)
                used.update(action["region"])
        yield key[0], chosen
