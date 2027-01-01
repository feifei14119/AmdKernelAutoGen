"""Bounded multi-start proposal search. All emitted actions still require an ISA proof."""

from collections import Counter
from random import Random
from time import process_time
from math import exp
from gpu_sim.isa import decode
from gpu_sim.fast import State, resource_floor
from ..core import digest, require
from ..ready import random_order
from ..reorder import edit
from .enumerate_window import enumerate_window
from .neighborhood import mutate, combine, legal
from .scheduling import windows, predecessors
from .tiered import score, compile_paths, choices


def explore(p, graph, allowed, loops, model, seed, limits, extras=(), *, domain=None):
    require(loops, "loop required")
    deadline = process_time() + limits.cpu_seconds if limits.cpu_seconds else None
    paths = compile_paths(p, loops, model)
    rng = Random(seed)
    seen = set()
    archive = {}
    stats = Counter()
    reports = []
    groups = []
    active = sorted(set(i for ids, _, _ in paths for i in ids))
    units = {i: decode(p.code[i].text, dep_mode=p.code[i].dep_mode).unit for i in active}

    pressure = Counter()
    if domain is not None:
        domain.views.clear()
        for ids, ops, _ in paths:
            state = State()
            for _ in range(2):
                for i in ids:
                    before = state.stall
                    state.step(ops[i])
                    pressure[i] += state.stall - before
        for e in graph["edges"]:
            if e.kind == "RAW" and e.dst in pressure:
                pressure[e.src] += pressure[e.dst]

    def expired():
        return deadline is not None and process_time() >= deadline

    def full():
        return len(seen) >= limits.fast or expired()

    def add(family, actions):
        order, fix = edit(len(p.code), actions, "L2", [])
        require(not fix, "fixed waits only")
        if domain is not None and not domain.accepts(order, limits.relaxation == "strict"):
            stats["blocked"] += 1
            return None
        # Deduplicate by complete permutation, never by an estimated cycle count.
        key = digest(order)
        if key in seen:
            stats["duplicate"] += 1
            return None
        seen.add(key)
        fast, _ = score(paths, order, False)
        stats[family] += 1
        changed = [i for i in active if i != order[i]]
        # Distinguish issue-unit runs, displacement scale and request placement.
        runs = []
        for i in active:
            u = units[order[i]]
            if not runs or u != runs[-1][0]:
                runs.append([u, 1])
            else:
                runs[-1][1] += 1
        signature = (family, len(changed).bit_length(), tuple((u, n.bit_length()) for u, n in runs))
        row = dict(family=family, fast=fast, id=key, actions=actions)
        old = archive.get(signature)
        if not old or fast < old["fast"]:
            archive[signature] = row
        if len(archive) > max(1024, limits.steady * 4):
            compact = select(archive.values(), "fast", max(512, limits.steady * 2))
            retain = {r["id"] for r in compact}
            for sig in list(archive):
                if archive[sig]["id"] not in retain:
                    del archive[sig]
        return fast

    def select(rows, field, k):
        ordered = sorted(rows, key=lambda r: (not r.get("converged", True), r[field], r["id"]))
        families = set()
        diverse = []
        other = []
        for r in ordered:
            if r["family"] not in families:
                diverse.append(r)
            else:
                other.append(r)
            families.add(r["family"])
        # Alternate structural controls and best remaining scores.
        result = []
        for i in range(max(len(diverse), len(other))):
            if i < len(diverse):
                result.append(diverse[i])
            if i < len(other):
                result.append(other[i])
            if len(result) >= k:
                break
        return result[:k]

    parent = add("parent", [])
    base = next(iter(archive.values()))
    extras = list(extras)
    for name, actions in extras:
        if full() or len(seen) >= limits.fast // 4:
            break
        add(name, actions)

    if domain is not None:
        for family, actions in domain.inversions(strict=limits.relaxation != "free"):
            if full() or len(seen) >= limits.fast // 2:
                break
            add(family, actions)

    def sample(mode):
        return add("dag_" + mode, domain.samples(rng, pressure, mode))

    if domain is not None:
        for mode in (
            ("ordered", "targeted", "free")
            if limits.relaxation == "adaptive"
            else ("ordered",) if limits.relaxation == "strict" else ("free",)
        ):
            for _ in range(max(1, limits.fast // 40)):
                if full() or not domain.regions:
                    break
                sample(mode)

    def moves(ws, seq):
        return [
            dict(op="schedule_region", region=w, order=[w[j] for j in seq])
            for w in ws
            if any(i != j for i, j in enumerate(seq))
        ]

    starts = []
    for ws in windows(p, graph, allowed):
        if full():
            break
        w = ws[0]
        ops = [model.compile(decode(p.code[i].text, dep_mode=p.code[i].dep_mode)) for i in w]
        need = predecessors(p, graph, ws)
        relaxed = predecessors(
            p, graph, ws, free_matrix=limits.free_matrix, free_reads=limits.free_reads
        )
        group = (ws, need, relaxed)
        groups.append(group)
        seeds = [(parent, tuple(range(len(w))))]
        if limits.window:
            initial = State()
            for ids, table, _ in paths:
                if w[0] in ids:
                    for j in ids[: ids.index(w[0])]:
                        initial.step(table[j])
                    break
            result = enumerate_window(need, ops, limits.window, initial=initial, deadline=deadline)
            reps = result.pop("representatives")
            reports.append(dict(start=w[0], size=len(w), **result))
            for _, seq in reps:
                if full():
                    break
                cost = add("window", moves(ws, seq))
                if cost is not None:
                    seeds.append((cost, seq))
        for family, seq in choices(need, ops, limits.width, rng, stats):
            if full():
                break
            cost = add(family, moves(ws, seq))
            if cost is not None:
                seeds.append((cost, seq))
        starts.append([seq for _, seq in sorted(seeds)[: limits.restarts]])

    def actions_for(state):
        return [a for (ws, _, _), seq in zip(groups, state, strict=True) for a in moves(ws, seq)]

    crosses = [(name, a) for name, a in extras if name.startswith("cross_")]

    def with_sync(actions):
        _, sync = rng.choice(crosses)
        # Preserve the whole homologous crossing, dropping overlapping windows.
        return combine(sync, actions)

    # Restart from independent window minima and alternative representatives.
    # A rejected mutation never changes the current parent.
    for i in range(limits.restarts):
        if not groups or full():
            break
        state = [s[i % len(s)] for s in starts]
        actions = actions_for(state)
        current = add("coordinate", actions)
        if current is None:
            current = score(paths, edit(len(p.code), actions, "L2", [])[0], False)[0]
        for j in range(limits.local):
            if full():
                break
            g = rng.randrange(len(groups))
            ws, need, relaxed = groups[g]
            trial = state.copy()
            op, seq = mutate(state[g], rng)
            if not legal(relaxed, seq):
                continue
            trial[g] = seq
            acts = actions_for(trial)
            if crosses and rng.random() < 0.2:
                add("combine_sync", with_sync(acts))
                continue
            value = add("walk_" + op, acts)
            if value is None:
                continue
            temp = max(1e-9, current * 0.02 * (1 - j / limits.local))
            if value <= current or rng.random() < exp((current - value) / temp):
                state, current = trial, value
                stats["accepted_walk"] += 1

    last_size = -1
    for i in range(limits.fast * 2):
        if i % 128 == 0:
            if len(seen) == last_size:
                stats["stagnant"] += 1
                break
            last_size = len(seen)
        if full():
            break
        if domain is not None and (not groups or i % 5 == 0):
            if not domain.regions:
                break
            sample("ordered" if limits.relaxation == "strict" else "free")
            continue
        if not groups:
            break
        state = [random_order(relaxed if i % 3 == 0 else need, rng) for _, need, relaxed in groups]
        acts = actions_for(state)
        if crosses and i % 5 == 0:
            add("joint_sync", with_sync(acts))
        else:
            add("free" if i % 3 == 0 else "joint", acts)

    score_stop = "cpu" if expired() else "limit" if full() else "frontier"
    rows = [base]
    for r in select(archive.values(), "fast", limits.steady):
        if r != base and len(rows) < limits.steady and not expired():
            rows.append(r)
    scored = []
    for r in rows:
        if scored and expired():
            break
        order, _ = edit(len(p.code), r["actions"], "L2", [])
        r["steady"], r["converged"] = score(paths, order, True)
        scored.append(r)
    return [base] + select(scored[1:], "steady", limits.steady), dict(
        fast=len(seen),
        steady=len(scored),
        structures=len(archive),
        constraints=domain.stats if domain is not None else [],
        targeted=sorted(domain.views) if domain is not None else [],
        structural_hints=limits.structural_hints,
        relaxation=limits.relaxation,
        floors=[resource_floor([ops[i] for i in ids], period) for ids, ops, period in paths],
        families=dict(stats),
        stop="cpu" if expired() else score_stop,
        windows=reports,
    )


def refine(rows, evaluate, budget):
    """Replay structural controls before a tight delivery cap, keeping parent and coverage."""
    require(rows and rows[0]["family"] == "parent" and budget >= 0, "bad refinement")
    if not budget:
        return rows, dict(attempts=0)
    require(len({r["id"] for r in rows}) == len(rows), "duplicate refinement input")
    good = []
    rejected = []
    for r in rows[:budget]:
        try:
            value, ok = evaluate(r)
        except ValueError as e:
            rejected.append(dict(id=r["id"], reason=str(e)))
            continue
        if ok:
            good.append((value, r["id"], r))
    # Allocate alternate slots to a high-fidelity leader and a control.
    # This ranking never authorizes a permutation or eliminates the tail.
    leaders = sorted(good, key=lambda x: x[:2])
    result = [rows[0]]
    used = {rows[0]["id"]}
    queues = [iter([r for _, _, r in leaders]), iter(rows)]
    while len(result) < len(rows):
        for q in queues:
            r = next((x for x in q if x["id"] not in used), None)
            if r is not None:
                result.append(r)
                used.add(r["id"])
    return result, dict(
        attempts=min(len(rows), budget),
        converged=len(good),
        rejected=rejected,
        leaders=[dict(id=k, period=v) for v, k, _ in leaders[:8]],
    )
