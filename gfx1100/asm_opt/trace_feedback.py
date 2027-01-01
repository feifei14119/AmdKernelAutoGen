"""Trace-derived search hints. All time quantities are raw ATT ticks."""
from collections import Counter, defaultdict
from ttrace_tools import bindings as bindings, observations as observations
from .core import require


def stall_chains(program, decoded, ids, window):
    """Project the *measured* CFG onto stable IDs. Never borrow base operands."""
    from ttrace_tools import analyze
    from .analysis import cfg, register_edges
    require(len(ids) == len(program.code), "incomplete parent projection")
    edges = (dict(producer=ids[e.src], consumer=ids[e.dst], kind=e.kind, distance=e.distance)
             for e in register_edges(program.code, cfg(program)[0]))
    return analyze(decoded, ids=ids, window=window, edges=edges, profile="gfx11")


def chain_weights(evidence, *, critical_only=False):
    """Relative evidence mass, never a conversion from ATT ticks to cycles."""
    result = Counter()
    for cause in evidence.get("chains", {}).get("causes", ()):
        src, dst = cause["producer"], cause["consumer"]
        if (src is None or dst is None or src == dst or not cause["confidence"]
                or cause["kind"] in ("unknown", "outside_window")):
            continue
        ticks = cause["ticks"]
        if ticks > 0:
            # Restrict local scoring to mapped evidence. A long unresolved
            # wait elsewhere must not erase all known producer evidence.
            fraction = cause.get("local_critical_fraction", cause["critical_fraction"])
            slack = cause.get("local_slack", cause["slack"])
            impact = fraction
            if not critical_only:
                impact += (1 - fraction) * ticks / (ticks + slack)
            weight = ticks * cause["confidence"] * impact
            if weight > 0:
                result[src, dst, cause["kind"]] += weight
    return result


def hypotheses(domain, evidence, simulated, limit):
    """Prioritize recurring wave stalls. A possible owner is not a cause."""
    from .isa import resource
    graph = defaultdict(set)
    fanout = Counter()
    for edge in domain.graph["edges"]:
        if edge.kind == "RAW":
            graph[edge.dst].add((edge.src, "raw"))
            fanout[edge.src] += 1
    owners = defaultdict(set)
    for event in simulated:
        owners[event["consumer"]].add((event["producer"], "model_" + event["kind"]))
    critical = chain_weights(evidence, critical_only=True)
    influence = chain_weights(evidence)
    unresolved = {c["consumer"] for c in evidence.get("chains", {}).get("causes", ())
                  if c["producer"] is None}
    incoming = defaultdict(set)
    for src, dst, kind in influence:
        incoming[dst].add((src, kind))
    ranked = []
    regions = {ids[0]: ids for ids, *_ in domain.regions}
    for site in evidence["sites"]:
        dst = site["id"]
        # Use the local region only. A fixed stall may still have movable
        # producers. The preceding unlike issue is a gap hypothesis, not
        # evidence that a shared execution unit was idle.
        causes = graph[dst] | owners[dst]
        # Never substitute a guessed static owner when dynamic evidence
        # leaves a site entirely unresolved. Context edits remain eligible
        # through the independent position and control search lanes.
        if dst in unresolved and not incoming[dst]:
            continue
        if incoming[dst]:
            mapped = {src for src, _ in incoming[dst]}
            causes = {(src, why) for src, why in causes if src not in mapped} | incoming[dst]
        area = regions.get(domain.owner.get(dst), ())
        if area:
            unit = resource(domain.p.code[dst])
            prior = next((i for i in reversed(area) if i < dst and
                          resource(domain.p.code[i]) == unit), None)
            if unit and prior is not None and prior + 1 < dst:
                causes.add((prior, "issue_gap"))
        if not causes:
            causes.add((dst, "site"))
        for src, reason in sorted(causes):
            width = max((len(regions[domain.owner[i]]) for i in (src, dst)
                         if i in domain.owner), default=0)
            if width < 2:
                continue
            priority = (site["ticks"] * site["confidence"] * (1 + fanout[dst]) ** .5
                        * (1 - 1 / width) / len(causes) ** .5)
            mass = influence[src, dst, reason]
            ranked.append(dict(producer=src, consumer=dst, kind=reason,
                               stall=site["ticks"], priority=priority + mass,
                               critical_ticks=critical[src, dst, reason], chain_weight=mass))
    return sorted(ranked, key=lambda x: -x["priority"])[:limit]


def moves(domain, order, hints, limit):
    """Try both directions and fill observed gaps with independent work."""
    from .isa import resource
    pos = {v: i for i, v in enumerate(order)}
    regions = {ids[0]: ids for ids, *_ in domain.regions}
    seen = set()
    if limit <= 0 or not domain.accepts(order):
        return
    if not hints:
        return
    # Stable partition a bounded dependence slice, preserving relative
    # order inside both sets. Full legality still belongs to the domain.
    parents, children = defaultdict(set), defaultdict(set)
    for edge in domain.graph["edges"]:
        if edge.kind == "RAW":
            parents[edge.dst].add(edge.src)
            children[edge.src].add(edge.dst)
    attempts = max(16, limit * 12)
    for radius in range(1, max(map(len, regions.values()), default=0)):
        for hint in hints:
            src, dst = hint["producer"], hint["consumer"]
            attempts -= 1
            if attempts < 0:
                return
            if radius.bit_count() == 1:
                width = 2 * radius + 1
                for root, links, lead in ((src, parents, True), (dst, children, False)):
                    region = regions.get(domain.owner.get(root))
                    if not region:
                        continue
                    lo = max(region[0], pos[root] - (width if lead else 0))
                    hi = min(region[-1] + 1, pos[root] + (1 if lead else width + 1))
                    block = order[lo:hi]
                    packet = {root}
                    for key in (reversed(block) if lead else block):
                        if key in packet:
                            packet.update(i for i in links[key] if lo <= pos[i] < hi)
                    if len(packet) < 2 or len(packet) == len(block):
                        continue
                    shifted = sorted(block, key=lambda i: (i in packet) != lead)
                    if shifted == block:
                        continue
                    trial = order[:lo] + shifted + order[hi:]
                    token = tuple(trial)
                    if token in seen or not domain.accepts(trial):
                        continue
                    seen.add(token)
                    yield trial, dict(mechanism="trace_move", moved=root,
                                      delta=trial.index(root) - pos[root],
                                      packet=[i for i in block if i in packet],
                                      window=[lo, hi], observation=hint)
                    if len(seen) >= limit:
                        return
            # Increase observed producer-to-consumer separation first. For
            # inferred queue owners this means moving the request, never
            # retiming a wait without its separate counter proof.
            edits = [(src, -radius), (dst, radius), (src, radius), (dst, -radius)]
            after = pos[dst] + radius
            if after < len(order) and resource(domain.p.code[order[after]]) != resource(domain.p.code[dst]):
                edits.insert(2 if hint.get("critical_ticks") else 0, (order[after], -radius))
            for key, distance in edits:
                start = pos[key]
                target = start + distance
                if target not in regions.get(domain.owner.get(key), ()):
                    continue
                trial = order.copy()
                trial.insert(target, trial.pop(start))
                token = tuple(trial)
                if token in seen or not domain.accepts(trial):
                    continue
                seen.add(token)
                yield trial, dict(mechanism="trace_move", moved=key, delta=distance,
                                  observation=hint)
                if len(seen) >= limit:
                    return


def project(original, child, row):
    """Exact proof permutation first; local anchors are advisory only.

    Where edits insert or delete instructions, require matching branch
    skeletons and a unique unchanged encoding in corresponding blocks.
    Ambiguous block-local sites carry no transferred evidence.
    """
    from .micro.depctr import binary_order
    proof = row.get("proof", {})
    while "prefix_proof" in proof:
        proof = proof["prefix_proof"]
    order, _ = binary_order(row["order"], proof)
    ids = bindings(original, child, order)
    if None not in ids:
        return ids

    def blocks(code):
        branches, keys = [], []
        for op in code:
            name = op["asm"].split()[0]
            branch = name.startswith(("s_branch", "s_cbranch"))
            keys.append(None if branch else (len(branches), op["encoding"]))
            if branch:
                branches.append(name)
        return branches, keys

    before, a = blocks(original)
    after, b = blocks(child)
    if before != after:
        return ids
    ac, bc = Counter(a), Counter(b)
    anchor = {k: i for i, k in enumerate(a) if k and ac[k] == bc[k] == 1}
    return [anchor.get(k) for k in b]


def coordinated(domain, order, hints, width):
    """Accumulate disjoint gap increases; never move another accepted endpoint."""
    pos = {key: i for i, key in enumerate(order)}
    trial, occupied, edits = order.copy(), set(), []
    for hint in hints:
        src, dst = hint["producer"], hint["consumer"]
        if pos[src] >= pos[dst] or pos[src] in occupied or pos[dst] in occupied:
            continue
        for key, delta in ((src, -width), (dst, width)):
            start = pos[key]
            target = start + delta
            if not 0 <= target < len(order) or key not in domain.owner:
                continue
            if domain.owner[key] != domain.owner.get(order[target]):
                continue
            span = range(min(start, target), max(start, target) + 1)
            if not occupied.isdisjoint(span):
                continue
            candidate = trial.copy()
            candidate.insert(target, candidate.pop(start))
            if not domain.accepts(candidate):
                continue
            trial = candidate
            occupied.update(span)
            occupied.update((pos[src], pos[dst]))
            edits.append(dict(moved=key, delta=delta, observation=hint))
            break
    if len(edits) > 1:
        return trial, dict(mechanism="trace_move", **edits[0], trace_edits=edits)


def proposals(domain, feedback, limit, epoch):
    """Keep the first local move available even for small continuation budgets."""
    order, hints = feedback["order"], feedback["hints"]
    if limit <= 0:
        return
    local = moves(domain, order, hints, limit)
    first = next(local, None)
    if first:
        yield first
        limit -= 1
    if limit and feedback.get("direct") and len(hints) > 1:
        largest = max((len(region[0]) for region in domain.regions), default=1)
        # Cycle through geometric radii; a sparse wide neighborhood can
        # still fall back to individual moves within the same budget.
        width = 1 << (epoch % max(1, (largest - 1).bit_length()))
        edit = coordinated(domain, order, hints, width)
        if edit:
            yield edit
            limit -= 1
    from itertools import islice
    yield from islice(local, limit)


def parent_constraints(space, row):
    """Replay queue ownership on the measured program, mapped to source IDs."""
    from .actions.continuation import coordinates
    from .micro.directions import constraints
    from .micro.tiered import compile_paths, proposal_model
    proof = row.get("proof", {})
    if "control" not in proof and not proof.get("guards"):
        yield from constraints(space.paths, row["order"])
        return
    child, rebuilt = space.prove(row)
    if row["family"] not in space.controls:
        return  # No certified dynamic path for inserted events.
    loops = space.controls[row["family"]][2]
    frame = coordinates(row["order"], rebuilt).source
    require(len(frame) == len(child.code), "trace parent coordinates drift")
    paths = compile_paths(child, loops, proposal_model(space))
    for event in constraints(paths, list(range(len(frame)))):
        src, dst = frame[event["producer"]], frame[event["consumer"]]
        if src is not None and dst is not None:
            yield dict(event, producer=src, consumer=dst)


def verified_projection(original, child, row):
    """Use the full certified lineage, excluding inserted or rewritten PCs."""
    from .actions.continuation import coordinates
    frame = coordinates(row["order"], row.get("proof", {})).source
    require(len(frame) == len(child), "trace PC count drift")
    return [i if i is not None and original[i]["encoding"] == pc["encoding"] else None
            for i, pc in zip(frame, child, strict=True)]


def local_context(row, evidence):
    """Record the physical predecessor of each observed stall on this parent."""
    from .actions.continuation import coordinates
    if row["id"] != evidence["parent"]:
        return {}
    sites = evidence.get("observation", {}).get("sites", ())
    if not sites:
        return {}
    frame = coordinates(row["order"], row.get("proof", {})).source
    previous = {key: frame[i-1] for i, key in enumerate(frame) if i and key is not None}
    weights = Counter({site["id"]: site["ticks"] * site["confidence"] for site in sites
                       if site["confidence"] > 0})
    # Include a producer even when it has no stall of its own. Continued
    # control transformations can then consider both sides of the chain.
    for (src, dst, _), weight in chain_weights(evidence["observation"]).items():
        weights[src] += weight
        weights[dst] += weight
    return {key: (previous[key], value) for key, value in weights.items() if key in previous}


def changed_context(hot, order, proof):
    """Fraction of observed stall weight with a different immediate predecessor."""
    from .actions.continuation import coordinates
    if not hot:
        return 0.
    try:
        frame = coordinates(order, proof).source if proof else order
    except ValueError:
        return 0.  # No ranking signal for a transform without a known frame.
    total = sum(weight for _, weight in hot.values())
    changed = sum(hot[key][1] for i, key in enumerate(frame)
                  if i and key in hot and frame[i-1] != hot[key][0])
    return changed / total if total else 0.


def counterfactual(parent, candidate, *, proxy):
    """Compare the same model's steady estimates for a local edit and its parent.

    Both programs have already spent their fast replay budget in spec(). The
    resulting whole-window delta includes queue and loop effects. It is not an
    estimate of the number of raw trace ticks recoverable at the edited site.
    """
    from .micro.screening import trusted
    if (proxy or parent["id"] != candidate["parent"]
            or not trusted(parent) or not trusted(candidate)):
        return None
    baseline, trial = parent["model_assessment"], candidate["model_assessment"]
    if not baseline.get("model") or baseline["model"] != trial.get("model"):
        return None
    return dict(model=baseline["model"], parent=parent["id"], unit="SCLK/window",
                before=parent["prediction"], after=candidate["prediction"],
                gain=parent["prediction"] - candidate["prediction"], advisory=True)
