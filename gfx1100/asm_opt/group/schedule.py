"""Small group DAGs with semantic windows, issue-span estimates and bounded search."""

from ..core import require


def schedules(names, edges, windows, width=32):
    require(len(set(names)) == len(names) and width > 0, "bad group DAG")
    pred = {x: set() for x in names}
    for a, b in edges:
        pred[b].add(a)
    span = {x: windows[x]["span"] for x in names}
    early = {}
    while len(early) < len(names):
        ready = [x for x in names if x not in early and pred[x] <= early.keys()]
        require(ready, "group dependency cycle")
        for x in ready:
            early[x] = max([windows[x]["earliest"]] + [early[y] + span[y] for y in pred[x]])
    late = {}
    for x in reversed(early):
        late[x] = min([windows[x]["latest"]] + [late[y] - span[x] for y in late if x in pred[y]])
    beam = [(0, 0, ())]
    for _ in names:
        pool = []
        for cost, t, path in beam:
            for x in names:
                if x in path or not pred[x] <= set(path):
                    continue
                start = max(t, early[x])
                # Windows are priorities, never legality criteria. Price exposed tails.
                w = windows[x]
                risk = max(0, start + w["ready_after"] - w["deadline"])
                pool.append((cost + risk + max(0, start - late[x]), start + span[x], path + (x,)))
        beam = sorted(pool)[:width]
    return dict(
        earliest=early,
        latest=late,
        orders=[dict(names=path, penalty=cost) for cost, _, path in beam],
    )


def next_batch(pool, history, budget):
    """Prefer local alternatives to the best screening result while retaining diversity."""
    remaining = [v for v in pool if v["id"] not in history]
    if not history:
        return remaining[:budget]
    successful = [v for v in pool if history.get(v["id"], 0) > 0]
    if not successful:
        return remaining[:budget]
    center = max(successful, key=lambda x: history[x["id"]])

    def distance(v):
        return sum(a != b for a, b in zip(v["order"], center["order"], strict=True))

    ranked = sorted(remaining, key=lambda v: (distance(v), v["penalty"]))
    if budget > 1 and len(ranked) > budget:
        return ranked[: budget - 1] + ranked[-1:]
    return ranked[:budget]


def repeated_orders(windows, groups):
    """Apply one permutation to compatible repeated regions or alternating instances.

    Node values are opaque, hashable operation identities. Group names and instruction
    IDs are local to each occurrence. A proposal still needs a whole-program proof.
    """
    orbits = {}
    for w in windows:
        names = tuple(w["nodes"])
        index = {name: i for i, name in enumerate(names)}
        edges = tuple(sorted((index[a], index[b]) for a, b in w["edges"]))
        bounds = tuple(
            tuple(w["windows"][name][field] for field in
                  ("span", "earliest", "latest", "ready_after", "deadline"))
            for name in names
        )
        key = tuple(w["nodes"].values()), edges, bounds
        orbits.setdefault(key, []).append(w)
    require(orbits, "no eligible group window")
    proposals = []
    for orbit in orbits.values():
        first = orbit[0]
        original = tuple(first["nodes"])
        for choice in first["orders"]:
            perm = tuple(original.index(g) for g in choice["names"])
            if perm == tuple(range(len(original))):
                continue
            subsets = (orbit, orbit[::2], orbit[1::2]) if len(orbit) > 1 else (orbit,)
            for subset in subsets:
                actions, chosen = [], []
                exposure = 0
                for w in subset:
                    local = tuple(w["nodes"])
                    names = [local[i] for i in perm]
                    chosen.append((w, names))
                    actions.append(dict(
                        op="schedule_region", region=w["ids"],
                        order=[i for name in names for i in groups[name].ids],
                    ))
                    # Cost of deferring operations with work pending after issue.
                    elapsed = 0
                    for name in names:
                        bounds = w["windows"][name]
                        exposure += elapsed * max(0, bounds["ready_after"] - bounds["span"])
                        elapsed += bounds["span"]
                row = dict(actions=actions, choices=chosen, penalty=choice["penalty"])
                proposals.append(((-len(subset), exposure, row["penalty"]), row))
    return [row for _, row in sorted(proposals, key=lambda item: item[0])]
