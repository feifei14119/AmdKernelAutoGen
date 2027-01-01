"""Offline scheduling of a legal, expanded straight-line ISA fragment."""

from collections import Counter
from dataclasses import asdict
from itertools import permutations
from random import Random

from gpu_sim import create_state
from gpu_sim.api import model_id
from gpu_sim.isa import decode
from gpu_sim.profile import load

from .analysis import dependencies as analyze
from .core import Edge, digest, new, read, require, save
from .frontend import parse
from .ready import advance, beam_paths
from .space import Space, bits
from .reorder import independent_reads, verify


def constraints(p, pairs, chains):
    code = p.code
    extra = []

    def chain(ids, kind):
        ids = list(ids)
        require(all(type(j) is int and 0 <= j < len(code) for j in ids), "bad instruction ID")
        extra.extend(
            Edge(i, j, kind, "preserve order", origin="schedule") for i, j in zip(ids, ids[1:])
        )

    for pair in pairs:
        require(len(pair) == 2, "edge needs two IDs")
        chain(pair, "User")
    for ids in chains:
        chain(ids, "Packet")
    chain((x.id for x in code if x.kind == "wmma"), "Matrix")
    split = independent_reads(code)
    if split:
        for space in ("ds:R", "global:R"):
            chain((x.id for x in code if x.memory == space), "Request")
    graph = analyze(p, extra)
    if split:
        graph["edges"] = [e for e in graph["edges"] if e.kind != "Memory"]
    need = [0] * len(code)
    for e in graph["edges"]:
        require(not e.distance and e.src < e.dst, "expected forward constraints")
        need[e.dst] |= 1 << e.src
    anchor = 0
    for x in code:
        if x.fixed:
            need[x.id] = (1 << x.id) - 1
            anchor = 1 << x.id
        else:
            need[x.id] |= anchor
    return graph, need, split


def neighbors(order, rng):
    # Visit nearby moves first, then longer insertions in both directions.
    for gap in range(1, len(order)):
        starts = list(range(len(order) - gap))
        rng.shuffle(starts)
        for i in starts:
            j = i + gap
            row = list(order)
            row[i], row[j] = row[j], row[i]
            yield "swap", tuple(row)
            if gap > 1:
                for a, b in ((i, j), (j, i)):
                    row = list(order)
                    row.insert(b, row.pop(a))
                    yield "insert", tuple(row)


def schedule(
    instructions,
    dependencies=(),
    *,
    chains=(),
    operation_groups=(),
    relax_soft=None,
    algorithm="hybrid",
    objective="steady_throughput",
    width=12,
    budget=256,
    seed=1100,
    top_k=4,
    iterations=12,
    waves=4,
    groups=1,
    cache="GL2",
    active_wgps=1,
    pc=0,
    addresses=None,
    profile=None,
    tolerance=0.02,
):
    require(algorithm in ("exhaustive", "exact", "beam", "local", "hybrid"), "unknown algorithm")
    steady = objective == "steady_throughput"
    require(steady or objective == "elapsed", "unknown objective")
    require(
        all(type(x) is int and x > 0 for x in (budget, width, top_k, iterations))
        and (not steady or iterations >= 4)
        and type(seed) is int
        and 0 <= tolerance < 1,
        "invalid options",
    )
    require(
        isinstance(instructions, (list, tuple))
        and instructions
        and all(
            isinstance(x, str) and len(x.splitlines()) == 1 and x == x.rstrip("\r\n")
            for x in instructions
        ),
        "expected ISA lines",
    )
    p = parse("\n".join(instructions))
    n = len(instructions)
    require(
        len(p.code) == n and not p.labels and p.boundaries <= {0, n},
        "expected one straight-line fragment",
    )
    code = [decode(x.text, dep_mode=x.dep_mode) for x in p.code]
    require(all(x.unit != "branch" for x in code), "no branch motion")
    graph, need, split = constraints(p, dependencies, chains)
    addresses = {str(k): v for k, v in (addresses or {}).items()}
    require(
        addresses.keys() <= {str(i) for i, x in enumerate(code) if x.width and x.unit != "nop"},
        "bad address ID",
    )
    # Only byte-identical operations without memory effects are symmetry candidates.
    identities = [x.text if not x.fixed and not x.memory else None for x in p.code]
    strict = Space(need, operation_groups, identities=identities)
    require(relax_soft is None or type(relax_soft) is bool, "invalid relaxation")
    relax = relax_soft if relax_soft is not None else algorithm in ("exact", "exhaustive", "hybrid")
    space = Space(
        need, operation_groups, relaxed=strict.soft if relax else (), identities=identities
    )
    device = load() if profile is None else profile
    require(not device.get("operating_point"), "diagnostic profile cannot rank schedules")
    launch = dict(waves=waves, groups=groups, cache=cache, active_wgps=active_wgps, pc=pc)
    root = create_state(
        device,
        detail=False,
        mixed_compute=any(x.unit in ("vector", "matrix", "trans") for x in code),
        **launch,
    )
    base = tuple(range(n))
    rng = Random(seed)
    stats = Counter(expanded=0, beam_dropped=0, duplicates=0, pruned=0)
    rows = {}
    rejected = []
    seen = set()

    def rank(row):
        return row["converged"] is False, row["score"], row["order"]

    def consider(order, origin, state=None):
        if order in seen:
            stats["duplicates"] += 1
            return
        seen.add(order)
        try:
            verify(p, graph, list(order), [], "L2", split_reads=split)
        except ValueError as error:
            rejected.append(dict(order=order, reason=str(error)))
            return
        if state is None:
            state = root.fork()
            for j in order:
                state.step(code[j], addresses=addresses.get(str(j)))
        result = state.finish(iterations=iterations if steady else 1)
        score = result["period" if steady else "elapsed_sclk"]
        rows[order] = dict(
            order=order,
            origin=origin,
            score=score,
            converged=result["converged"] if steady else None,
            coverage=result["coverage"],
            first_sclk=result["first_sclk"],
            warnings=result["warnings"],
            stalls=result["stalls"],
        )

    consider(base, "parent")
    complete = False
    exact = algorithm == "exact"
    equivalent = {}

    def traverse(mask, order, state, available):
        if len(order) == n:
            if order == base:
                return True
            if len(seen) >= budget:
                return False
            consider(order, algorithm, state)
            return True
        if exact and not steady and len(rows) >= top_k:
            limit = sorted(x["score"] for x in rows.values())[top_k - 1]
            if state.lower_bound(x for i, x in enumerate(code) if not mask >> i & 1) > limit * (
                1 + tolerance
            ):
                stats["pruned"] += 1
                return True
        key = state.continuation_key() if exact and not steady else None
        choices = space.choices(available, order[-1] if order else None)
        if choices.bit_count() == 1:
            stats["forced"] += 1
        for j in bits(choices):
            # Reuse identical one-step transitions, never discard a stable-ID order.
            # verify still checks complete paths, including WMMA spacing.
            edge = (mask, key, j)
            if key is not None and edge in equivalent:
                stats["merged"] += 1
                child = equivalent[edge]
            else:
                stats["expanded"] += 1
                child = advance(state, code, j, addresses)
                if key is not None and len(equivalent) < min(4 * budget, 1024):
                    equivalent[edge] = child
            if not traverse(
                mask | 1 << j, order + (j,), child, space.advance(mask, available, j)[1]
            ):
                return False
        return True

    def legal(order):
        if space.legal(order):
            return True
        stats["blocked"] += 1
        return False

    if algorithm in ("exhaustive", "exact"):
        complete = traverse(0, (), root, space.initial)
    if algorithm in ("beam", "hybrid"):
        for policy in (("tail", "issue") if algorithm == "hybrid" else ("tail",)):
            cap = budget if algorithm == "beam" else min(budget, len(seen) + max(1, budget // 5))
            if len(seen) >= cap:
                break
            for order, state in beam_paths(
                strict if policy == "tail" else space,
                code,
                root,
                min(width, cap),
                rng,
                addresses,
                stats,
                policy,
            ):
                consider(order, "beam_" + policy, state)
                if len(seen) >= cap:
                    break
    if algorithm == "hybrid":
        for _ in range(max(1, min(width, budget // 8))):
            if len(seen) >= budget:
                break
            consider(space.sample(rng), "random")
        # Exact within a small contiguous window if the remaining quota allows.
        best = min(rows.values(), key=rank)["order"]
        cap = min(budget, len(seen) + budget // 5)
        for i in range(0, n - 1, 3):
            if len(seen) >= cap:
                break
            for window in permutations(best[i : i + 4]):
                order = best[:i] + window + best[i + 4 :]
                if legal(order):
                    consider(order, "window")
                if len(seen) >= cap:
                    break
            else:
                stats["windows_complete"] += 1
    if algorithm in ("local", "hybrid"):
        visited = set()
        while len(seen) < budget:
            pool = [x for k, x in rows.items() if k not in visited]
            if not pool or len(visited) >= width:
                break
            current = min(pool, key=rank)
            visited.add(current["order"])
            for kind, order in neighbors(current["order"], rng):
                if legal(order):
                    consider(order, kind)
                if len(seen) >= budget or (
                    order in rows and rows[order]["score"] < current["score"]
                ):
                    break
    ranked = sorted(rows.values(), key=rank)
    best = ranked[0]["score"]
    tied = [i for i, x in enumerate(ranked) if x["converged"] is not False and x["score"] <= best * (1 + tolerance)]
    reps = []
    families = set()
    for i in tied:
        family = ranked[i]["origin"]
        if family not in families:
            reps.append(i)
            families.add(family)
    reps.extend(i for i in range(min(top_k, len(rows))) if i not in reps)
    unstable = sum(x["converged"] is False for x in ranked)
    return dict(
        schema="asm_opt.schedule/1",
        model=model_id(),
        profile=digest(device),
        status="experimental",
        promotion=False,
        objective=objective,
        unit="sclk/iteration" if steady else "sclk",
        launch=launch,
        algorithm=algorithm,
        seed=seed,
        budget=budget,
        width=width,
        iterations=iterations if steady else 1,
        scope=dict(
            edges=[asdict(e) for e in graph["edges"]],
            predecessors=space.need,
            operation_groups=operation_groups,
            constraints=space.stats,
            candidates=space.count(),
            preserved_candidates=strict.count(),
            split_reads=split,
            fixed=[x.id for x in p.code if x.fixed],
            matrix_order=True,
        ),
        complete=complete,
        model_optimal=complete and not unstable and (relax or not strict.soft),
        stop="complete" if complete else "budget" if len(seen) >= budget else "frontier_limit",
        stats=dict(stats, evaluated=len(rows), unstable=unstable),
        rejected=rejected,
        parent=rows[base],
        ranked=ranked,
        top_k=list(range(min(top_k, len(rows)))),
        tolerance=tolerance,
        near_ties=tied,
        representatives=reps[:top_k],
    )


def run(source, output, replay=False):
    request = read(source / "input.json" if replay else source)
    result = schedule(**request)
    result["input_sha256"] = digest(request)
    if replay:
        require(digest(read(source / "report.json")) == digest(result), "schedule replay drift")
    out = new(output)
    save(out / "input.json", request)
    save(out / "report.json", result)
    for i in sorted(set(result["representatives"] + result["top_k"])):
        row = result["ranked"][i]
        text = "; ISA fragment only, requires original context\n" + "".join(
            request["instructions"][j] + "\n" for j in row["order"]
        )
        path = f"rank-{i+1}.s"
        if replay:
            require((source / path).read_text() == text, "fragment replay drift")
        (out / path).write_text(text)
    return {k: result[k] for k in ("stats", "stop", "model_optimal", "unit")} | dict(
        best=result["ranked"][0]["score"]
    )
