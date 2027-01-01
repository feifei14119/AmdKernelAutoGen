"""Bounded heuristic proposals. Only the caller's proof can admit a permutation."""

from collections import Counter
from random import Random
from functools import lru_cache
from gpu_sim.fast import Model, State, steady
from gpu_sim.isa import decode
from ..core import require, digest
from ..ready import beam_paths, ready, random_order
from ..reorder import edit
from .scheduling import predecessors, windows


def proposal_model(space):
    """Use the bound occupancy for every proposal and its independent replay."""
    from copy import deepcopy
    waves = getattr(space, "launch_waves", 4)
    # Freeze a profile snapshot so a change in any calibration invalidates
    # the opcode cache, including in-place edits in diagnostic workflows.
    previous = getattr(space, "_proposal_model", None)
    if previous is not None and previous.waves == waves and previous.p == space.model:
        return previous
    model = Model(deepcopy(space.model), waves=waves, cache="DRAM",
                  allow_shared_simd_proxy=True)
    space._proposal_model = model
    return model


def critical(need, ops, *, early=False):
    cost = [op.latency for op in ops]
    for i in reversed(range(0 if early else len(ops))):
        for j in range(i):
            if need[i] >> j & 1:
                cost[j] = max(cost[j], ops[j].latency + cost[i])
    seq = []
    mask = 0
    for _ in need:
        j = max(ready(need, mask), key=cost.__getitem__)
        mask |= 1 << j
        seq.append(j)
    return tuple(seq)


def choices(need, ops, width, rng, stats):
    yield "critical", critical(need, ops)
    yield "random", random_order(need, rng)
    for seq, _ in beam_paths(need, ops, State(), width, rng, {}, stats):
        yield "fast_beam", seq
        # Adjacent swap cannot violate a transitive path with an intermediate node.
        indices = [i for i in range(len(seq) - 1) if not need[seq[i + 1]] >> seq[i] & 1]
        rng.shuffle(indices)
        for i in indices[:2]:
            yield "local", seq[:i] + (seq[i + 1], seq[i]) + seq[i + 2 :]


@lru_cache(maxsize=8192, typed=True)
def _decode(text, taken, mode):
    # Immutable ISA only. A model may change its clock or resource mapping.
    return decode(text, taken=taken, dep_mode=mode)


def compile_paths(p, loops, model):
    require(not model.p.get("operating_point"), "diagnostic profile cannot rank schedules")
    paths = []
    for loop in loops:
        ids = loop["positions"]
        ops = {}
        for i, j in zip(ids, ids[1:] + ids[:1]):
            x = p.code[i]
            taken = x.op == "s_branch" or (x.op.startswith("s_cbranch") and j != i + 1)
            ops[i] = model.compile(_decode(x.text, taken, x.dep_mode))
        paths.append((ids, ops, loop["period"]))
    return paths


@lru_cache(maxsize=128)
def _period(seq, steps):
    """Share identical dynamic paths, including compiled model and control effects."""
    result = steady(seq, steps)
    return result["period"], result["converged"]


def score(paths, order, full):
    scores = []
    for ids, ops, period in paths:
        seq = [ops[order[j]] for j in ids]
        if full:
            value, stable = _period(tuple(seq), period)
            scores.append(dict(period=value, converged=stable))
        else:
            s = State()
            for inst in seq:
                s.step(inst)
            scores.append(dict(period=max(s.clock, s.tail) / period, converged=True))
    return max(x["period"] for x in scores), all(x["converged"] for x in scores)


def advice(paths, order):
    """Report fast-model limitations separately from numerical stability."""
    value, ok = score(paths, order, True)
    return dict(period=value, converged=ok, advisory_rank=ok, promotion=False,
                coverage="heuristic", model="reduced_scoreboard")


def search(p, graph, allowed, loops, model, seed, *, budget=256, width=6, keep=32, extras=()):
    require(loops and budget >= keep > 0 and width > 0, "invalid tiered budget")
    paths = compile_paths(p, loops, model)
    rng = Random(seed)
    stats = Counter()
    pool = {}

    def add(name, actions):
        if len(pool) >= budget:
            return
        order, fixes = edit(len(p.code), actions, "L2", [])
        require(not fixes, "fixed counters required")
        key = tuple(order)
        if key in pool:
            return
        fast, _ = score(paths, order, False)
        pool[key] = dict(family=name, actions=actions, fast=fast, id=digest(order))

    add("parent", [])
    groups = []
    for ws in windows(p, graph, allowed):
        need = predecessors(p, graph, ws)
        ops = [model.compile(decode(p.code[i].text, dep_mode=p.code[i].dep_mode)) for i in ws[0]]
        groups.append((ws, need, ops))

    def moves(ws, seq):
        return [dict(op="schedule_region", region=w, order=[w[j] for j in seq]) for w in ws]

    def joint(policy):
        actions = []
        for ws, need, ops in groups:
            seq = (
                random_order(need, rng)
                if policy == "random"
                else critical(need, ops, early=policy == "early")
            )
            actions.extend(moves(ws, seq))
        add(policy, actions)

    joint("critical")
    joint("early")
    joint("random")
    # Preserve a seeded, unscored control even if later proposals score better.
    for row in pool.values():
        if row["family"] == "random":
            row["family"] = "random_control"
    for family, actions in extras:
        if len(pool) >= budget // 4:
            break
        add(family, actions)
    from ..fair import round_robin

    def proposals(ws, need, ops):
        for family, seq in choices(need, ops, width, rng, stats):
            yield family, moves(ws, seq)

    for family, actions in round_robin(proposals(*g) for g in groups):
        if len(pool) >= budget:
            break
        add(family, actions)
    for _ in range(budget * 2):
        if len(pool) >= budget or not groups:
            break
        joint("random")

    # Reserve a representative of each strategy before filling on score.
    def diverse(rows, field):
        seen = set()
        first = []
        rest = []
        for r in sorted(rows, key=lambda x: (not x.get("converged", True), x[field], x["id"])):
            (rest if r["family"] in seen else first).append(r)
            seen.add(r["family"])
        return first + rest

    baseline = next(iter(pool.values()))
    short = [baseline] + [r for r in diverse(pool.values(), "fast") if r is not baseline][
        : keep - 1
    ]
    chosen = {r["id"] for r in short}
    for key, r in pool.items():
        if r["id"] in chosen:
            r["steady"], r["converged"] = score(paths, key, True)
    stats.update(fast=len(pool), steady=len(short))
    return [baseline] + diverse(short[1:], "steady"), dict(stats)
