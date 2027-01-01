"""Transactional moves on stable instruction IDs and independent checks."""

import functools
import operator
import re

from gpu_sim.depctr import vdst
from .analysis import regions, wait_limits
from .core import require


def edit(n, actions, level, groups):
    order = list(range(n))
    parts, fixes = {}, {}
    lookup = {g.name: list(g.ids) for g in groups}

    def ids(key):
        if isinstance(key, str):
            require(key in lookup, "unknown group")
            return lookup[key]
        return [key] if type(key) == int else key

    def span(items):
        require(items and all(type(i) == int for i in items), "invalid move IDs")
        start = order.index(items[0])
        require(order[start : start + len(items)] == items, "non-contiguous IDs")
        return start

    for a in actions:
        op = a["op"]
        if op in ("move_before", "move_after", "hoist", "sink"):
            src, dst = ids(a["source"]), ids(a["target"])
            pos = span(src)
            del order[pos : pos + len(src)]
            i = span(dst) + (len(dst) if op in ("move_after", "sink") else 0)
            order[i:i] = src
        elif op == "swap":
            l, r = ids(a["source"]), ids(a["target"])
            i, j = span(l), span(r)
            if i > j:
                i, j, l, r = j, i, r, l
            require(i + len(l) <= j, "overlapping swap")
            order[i : j + len(r)] = r + order[i + len(l) : j] + l
        elif op in ("permute", "schedule_region"):
            orig = ids(a["region"])
            i = span(orig)
            require(sorted(orig) == sorted(a["order"]), "permutation mismatch")
            order[i : i + len(orig)] = a["order"]
        elif op == "split_group":
            require(level == "L2", "split requires L2")
            src = list(ids(a["group"]))
            parts[a["group"]] = []
            for k in a["sizes"]:
                require(type(k) == int and 0 < k <= len(src), "invalid split")
                parts[a["group"]].append(src[:k])
                del src[:k]
            require(not src, "incomplete split")
        elif op == "interleave":
            require(level == "L2", "interleave requires L2")
            chunks, dst = parts[a["source"]], ids(a["target"])
            src = functools.reduce(operator.iadd, chunks, [])
            i = span(src)
            del order[i : i + len(src)]
            j = span(dst)
            positions = a["before_indices"]
            require(sorted(positions) == positions, "nonmonotone cuts")
            for k, chunk in reversed(list(zip(positions, chunks, strict=True))):
                require(type(k) == int and 0 <= k <= len(dst), "invalid insertion index")
                order[j + k : j + k] = chunk
        elif op == "recompute_waits":
            require(level == "L2" and type(a["id"]) == int, "wait fix requires L2")
            fixes[a["id"]] = a["text"]
        else:
            raise ValueError("unknown action " + op)
    return order, fixes


def check_wait(p, i, text, allow_waits):
    # A deliberately narrow exact case: straight-line VMEM loads, no other
    # counters, full drain guaranteed. Never relax a required completion.
    require(
        0 <= i < len(p.code)
        and wait_limits(p.code[i]).keys() == {"vm"}
        and re.fullmatch(r"s_waitcnt vmcnt\(\d+\)", text),
        "unsupported wait",
    )
    n = int(text.split("(")[1][:-1])
    require(0 <= n <= 63, "vmcnt range")
    old = wait_limits(p.code[i])["vm"]
    if n > old:
        require(
            allow_waits and n == 1 and i in dict(wait_candidates(p)), "cannot relax mandatory wait"
        )
        return
    require(all(x.op.startswith("global_load_") for x in p.code[:i]), "ambiguous wait prefix")
    require(n == 0, "only full VM drain is certified")


def versions(code, order):
    last, uses = {}, {}
    for i in order:
        for r in code[i].reads:
            uses[i, r] = last.get(r)
        for r in code[i].writes:
            last[r] = i
    return uses, last


def independent_reads(code):
    return all(not x.memory or (not x.fixed and x.memory in ("ds:R", "global:R")) for x in code)


def verify(p, graph, order, groups, level, fixes=None, allow_waits=False, *, split_reads=False):
    code = p.code
    base = list(range(len(code)))
    require(
        level in ("L1", "L2") and all(type(i) == int for i in order) and sorted(order) == base,
        "instruction conservation",
    )
    if code[0].dep_mode == 2:
        from .depctr import validate
        validate(p, order)
    for i, text in (fixes or {}).items():
        require(level == "L2" and isinstance(text, str), "forbidden wait")
        require(len(fixes) == 1 and order == base, "wait changes must be isolated")
        check_wait(p, i, text, allow_waits)
    pos = {i: j for j, i in enumerate(order)}
    allowed = set()
    for region in regions(p):
        require(set(order[region[0] : region[-1] + 1]) == set(region), "control/sync boundary")
        allowed.update(region)
    require(all(i == order[i] for i in base if i not in allowed), "fixed instruction moved")
    for g in groups:
        if level == "L1" or not g.splittable:
            start = pos[g.ids[0]]
            require(
                order[start : start + len(g.ids)] == list(g.ids), "split atomic group " + g.name
            )
    for e in graph["edges"]:
        if not e.distance and pos[e.src] >= pos[e.dst]:
            raise ValueError(f"{e.kind} {e.src}->{e.dst}: {e.reason}")
    require(versions(code, base) == versions(code, order), "register data version changed")
    require(not split_reads or independent_reads(code), "unproven memory separation")
    for space in (("ds:R", "global:R") if split_reads else (None,)):

        def requests(ids):
            return [i for i in ids if code[i].memory and (not space or code[i].memory == space)]

        require(requests(order) == requests(base), "async sequence changed")
    # No motion across waits, control or stores. Preserve issue order of all
    # matrix operations and all source/destination hazard separations.
    wmma = [i for i in base if code[i].kind == "wmma"]
    require(sorted(wmma, key=pos.get) == wmma, "matrix order")
    looped = any(j <= i for i, out in graph["successors"].items() for j in out)
    if order == base:
        return True
    changed = [i for i in base if pos[i] != i]
    first, last = changed[0], changed[-1]
    for i in wmma:
        x = code[i]
        if looped:
            require(pos[i] == i, "matrix motion across an unproven loop hazard")
            require(
                not any(
                    e.distance
                    and i in (e.src, e.dst)
                    and (pos[e.src] != e.src or pos[e.dst] != e.dst)
                    for e in graph["edges"]
                ),
                "loop-carried matrix hazard",
            )
        for j in base:
            y = code[j]
            if i == j or y.kind == "wmma":
                continue
            if j <= i or (pos[i] == i and pos[j] == j and (j <= first or i >= last)):
                continue
            if set(x.reads + x.writes).intersection(y.writes) or set(x.writes).intersection(
                y.reads
            ):
                # Changes before an input definition cannot shorten a WMMA
                # late-read hazard. For subsequent conflicts preserve the exact
                # separating sequence until an explicit full depctr drain.
                if not looped and any(
                    z.op == "s_waitcnt_depctr" and vdst(z.text) == 0
                    for z in code[i + 1 : j]
                ):
                    continue
                # Preserve the count and classes of the separating instructions.
                require(
                    pos[j] - pos[i] == j - i
                    and all(
                        code[order[k]].op == code[k - pos[i] + i].op
                        for k in range(pos[i] + 1, pos[j])
                    ),
                    f"WMMA operand hazard {i}/{j}",
                )
    return True


def wait_candidates(p):
    """Only weaken a VM wait if a later full drain precedes every use.

    This proof applies to a single straight-line island of ordinary global
    reads and independent ALU. The caller must explicitly opt in. Barriers,
    labels, unknown instructions and other memory requests stop the proof.
    """
    pending = set()
    certain = True
    for x in p.code:
        if x.id in p.boundaries and x.id:
            certain = False
        if x.op.startswith("global_load_") and not x.fixed:
            pending.update(x.writes)
        elif wait_limits(x) == {"vm": 0}:
            if certain and pending and x.id not in p.boundaries:
                for y in p.code[x.id + 1 :]:
                    if y.id in p.boundaries:
                        break
                    if wait_limits(y) == {"vm": 0}:
                        yield x.id, y.id
                        break
                    if (
                        y.fixed
                        or y.memory
                        or y.kind not in ("s", "v")
                        or pending.intersection(y.reads + y.writes)
                    ):
                        break
            pending.clear()
            certain = True
        elif x.fixed or x.memory:
            certain = False
