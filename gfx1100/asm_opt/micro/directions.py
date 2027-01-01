"""Operator-independent transformations over stable instruction IDs.

Generate only within a caller's scheduling domain. No model or proposal,
including an external suggestion, is a substitute for final certification.
"""

from collections import defaultdict
from itertools import groupby
from random import Random

from ..isa import resource
from ..core import Advisor, require
from .sync import FENCES


def external(domain, order, advisor: Advisor | None, limit):
    if advisor is None:
        return
    # Only permutations cross the boundary. No source, counters or binary patches.
    ctx = dict(
        order=list(order),
        instructions=[x.text for x in domain.p.code],
        regions=[list(r[0]) for r in domain.regions],
        limit=limit,
    )
    for j, row in enumerate(advisor.propose(ctx)):
        if j >= limit:
            return
        seq = row["order"]
        require(
            all(type(i) == int for i in seq)
            and sorted(seq) == domain.ids
            and domain.accepts(seq),
            "advisor outside domain",
        )
        yield "advisor", list(seq), dict(hypothesis=str(row["hypothesis"])[:512])


def constraints(paths, order):
    from gpu_sim.fast.diagnostics import explain

    for ids, ops, period in paths:
        origin = [order[i] for i in ids]
        result = explain([ops[i] for i in origin], period)
        if result["converged"]:
            for e in result["events"]:
                for c in e["causes"]:
                    yield dict(
                        consumer=origin[e["index"]],
                        producer=origin[c["producer"]],
                        stall=e["stall"],
                        kind=c["kind"],
                        lag=c["lag"],
                    )


def units(domain, order):
    """Connected RAW packets, memory bursts, address slices and consumers."""
    code = domain.p.code
    pred = defaultdict(set)
    for e in domain.graph["edges"]:
        if not e.distance and e.kind == "RAW":
            pred[e.dst].add(e.src)
    for ids, *_ in domain.regions:
        seq = order[ids[0] : ids[-1] + 1]
        local = set(seq)
        for kind, run in groupby(seq, key=lambda i: resource(code[i])):
            packet = list(run)
            if kind in ("scalar", "vector"):
                active = []
                for i in packet:
                    if active and not pred[i].intersection(active):
                        if len(active) > 1:
                            yield kind + "_chain", active, ids
                        active = []
                    active.append(i)
                if len(active) > 1:
                    yield kind + "_chain", active, ids
            if kind and code[packet[0]].memory and len(packet) > 1:
                yield "memory_group", packet, ids
        for i in seq:
            x = code[i]
            if x.memory:
                yield "prefetch" if x.memory.endswith(":R") else "store", [i], ids
                address = set()
                stack = [i]
                while stack:
                    for v in pred[stack.pop()] & local:
                        if v not in address and resource(code[v]) in (
                            "scalar",
                            "vector",
                        ):
                            address.add(v)
                            stack.append(v)
                if address:
                    work = [j for j in seq if j in address]
                    yield "address_chain", work, ids
                    yield "address_request", work + [i], ids
            elif x.op in FENCES:
                yield "sync_position", [i], ids
            else:
                sources = pred[i] & local
                if sources:
                    yield (
                        "producer_consumer",
                        [v for v in seq if v in sources] + [i],
                        ids,
                    )


def directions(domain, order, seed, limit, events=(), radius=4, preferred=()):
    """Match packets by opcode, internal RAW topology and anchor type.
    Relocate along resource gaps, jointly first, then independently.
    """
    if limit <= 0:
        return
    rng = Random(seed)
    code = domain.p.code
    pos = {v: i for i, v in enumerate(order)}
    buckets = defaultdict(list)
    focus = defaultdict(float)
    for event in events:
        for key in ("producer", "consumer"):
            i = event[key]
            focus[i] = max(focus[i], event["stall"])
    units0 = list(units(domain, order))
    for i in focus:
        if i in domain.owner:
            ids = next(ids for ids, *_ in domain.regions if ids[0] == domain.owner[i])
            units0.append(("issue_pressure", [i], ids))
    rng.shuffle(units0)
    for name, packet, ids in units0:
        members = set(packet)
        shape = tuple(
            (
                code[v].op,
                tuple(
                    j
                    for j, u in enumerate(packet[:k])
                    if set(code[u].writes).intersection(code[v].reads)
                ),
            )
            for k, v in enumerate(packet)
        )
        for direction in (-1, 1):
            end = pos[packet[0 if direction < 0 else -1]]
            count = defaultdict(int)
            for target in range(
                end + direction, ids[0] - 1 if direction < 0 else ids[-1] + 1, direction
            ):
                anchor = order[target]
                tag = resource(code[anchor]) or code[anchor].op
                count[tag] += 1
                if count[tag] > radius:
                    continue
                a, b = sorted([pos[packet[-1 if direction < 0 else 0]], target])
                span = order[a : b + 1]
                rest = [i for i in span if i not in members]
                replacement = packet + rest if direction < 0 else rest + packet
                key = (name, shape, tag, direction * count[tag])
                buckets[key].append((a, b, replacement, packet, anchor))
    keys = list(buckets)
    rng.shuffle(keys)

    def priority(key):
        name, shape, tag, offset = key
        favored = any((name, tag, offset) == tuple(p) for p in preferred)
        pressure = max(
            (focus.get(v, 0) for entry in buckets[key] for v in entry[3]), default=0
        )
        return favored, len(buckets[key]) > 1, pressure

    keys.sort(key=priority, reverse=True)
    # Interleave mechanisms. A long run of one resource must not starve other families.
    queues = defaultdict(list)
    for key in keys:
        queues[key[0]].append(key)
    seen = set()
    repairs = 0
    while queues:
        for name in list(queues):
            key = queues[name].pop(0)
            if not queues[name]:
                del queues[name]
            spans = sorted(buckets[key])
            disjoint = []
            for s in spans:
                if not disjoint or disjoint[-1][1] < s[0]:
                    disjoint.append(s)
            rng.shuffle(spans)
            groups = ([disjoint] if len(disjoint) > 1 else []) + [
                [s] for s in spans[:2]
            ]
            for group in groups:
                seq = order.copy()
                for a, b, replacement, _, _ in group:
                    seq[a : b + 1] = replacement
                if tuple(seq) in seen or seq == order:
                    continue
                corrected = False
                if not domain.accepts(seq):
                    # Joint transforms must never silently lose an instance.
                    if len(group) > 1 or repairs >= limit:
                        continue
                    repairs += 1
                    # A legal DAG extension can still combine two mutually
                    # exclusive forms of counter motion. Skip only that edit.
                    seq = repair(domain, seq, optional=True)
                    if seq is None or seq == order or tuple(seq) in seen:
                        continue
                    corrected = True
                seen.add(tuple(seq))
                action = dict(
                    mechanism=name,
                    repaired=corrected,
                    anchor=key[2],
                    distance=key[3],
                    packets=[s[3] for s in group],
                    targets=[s[4] for s in group],
                    instances=len(group),
                    pressure=max(focus.get(i, 0) for s in group for i in s[3]),
                )
                yield ("repeat_" if len(group) > 1 else "") + name, seq, action
                if len(seen) >= limit:
                    return


def repair(domain, desired, *, optional=False):
    """Restore readiness and atomic links in priority order without inserting opcodes.

    A wait, alias or register hazard remains a hard constraint. This is a
    different proposal and must be certified from scratch before use.
    """
    from ..space import bits

    require(
        sorted(desired) == domain.ids
        and all(
            j == i or i in domain.owner and domain.owner[i] == domain.owner.get(j)
            for i, j in enumerate(desired)
        ),
        "repair crosses boundary",
    )
    out = desired.copy()
    for ids, _, view, _ in domain.regions:
        base = ids[0]
        seq = [desired[i] - base for i in ids]
        if view.legal(seq):
            continue
        rank = {j: i for i, j in enumerate(seq)}
        last = None
        mask, available = 0, view.initial
        for i in ids:
            last = min(bits(view.choices(available, last)), key=rank.__getitem__)
            out[i] = last + base
            mask, available = view.advance(mask, available, last)
    if domain.accepts(out):
        return out
    require(optional, "repair failed")
    return None
