"""Evidence for *possible* critical stall chains within one decoded wave.

The graph projects caller-supplied dependencies onto observed instruction
instances. Its weights are decoder stall ticks, not instruction latency.
"""
from collections import defaultdict
from statistics import median

from .decoder import require


def critical_path(stalls, parents):
    """Longest accumulated stall and node slack in a topologically ordered DAG."""
    require(len(stalls) == len(parents), "incomplete dependence graph")
    finish = []
    for i, incoming in enumerate(parents):
        require(type(stalls[i]) is int and stalls[i] >= 0, "invalid ATT stall")
        require(all(type(j) is int and 0 <= j < i for j in incoming), "noncausal edge")
        finish.append(stalls[i] + max((finish[j] for j in incoming), default=0))
    span = max(finish, default=0)
    latest = [span] * len(stalls)
    for i in reversed(range(len(stalls))):
        for j in parents[i]:
            latest[j] = min(latest[j], latest[i] - stalls[i])
    return span, [b - a for a, b in zip(finish, latest)]


def _translate(events, ids):
    previous_issue = -1
    previous_position = None
    segment = 0
    for event in events:
        require(type(event["issue"]) is int and previous_issue <= event["issue"]
                and event["issue"] >= 0, "invalid ATT issue order")
        previous_issue = event["issue"]
        position = event["id"] if ids is not None else event["pc"]
        require(type(position) is int and position >= 0 and (ids is None or position < len(ids)),
                "unbound trace event")
        # A non-increasing address starts a new observed segment. Nested loops
        # or indirect branches can make this different from a logical lap.
        if previous_position is not None and position <= previous_position:
            segment += 1
        previous_position = position
        yield event, ids[position] if ids is not None else position, segment


def _graph(nodes, incoming, inferred):
    links = [set() for _ in nodes]
    recent = {}
    by_segment = {}
    for index, (_, key, segment) in enumerate(nodes):
        if key is None:
            continue
        for src, kind, distance in incoming.get(key, ()):
            if distance is None:
                prior = recent.get(src)
            else:
                prior = by_segment.get((src, segment - distance))
            if prior is not None:
                links[index].add((prior, kind))
        recent[key] = index
        by_segment[key, segment] = index
    for src, dst, kind in inferred:
        require(0 <= src < dst < len(nodes), "invalid inferred edge")
        links[dst].add((src, kind))
    return links


def _fold(nodes, links, external, slack, local):
    # Alternative explanations share each observed stall. Neither multiple
    # edges to one producer nor frequent traversal creates extra stall ticks.
    groups = defaultdict(list)
    for i, (event, dst, _) in enumerate(nodes):
        if not event["stall"] or dst is None:
            continue
        alternatives = sorted(links[i]) + [(None, "outside_window")] * external[i]
        if not alternatives:
            alternatives = [(None, "unknown")]
        for j, kind in alternatives:
            src = nodes[j][1] if j is not None else None
            weight = event["stall"] / len(alternatives)
            groups[src, dst, kind].append((weight, slack[i], local[i], event["stall"]))
    for key, samples in groups.items():
        total = sum(t for t, *_ in samples)

        def metric(column):
            mean = sum(row[0] * row[column] for row in samples) / total
            fraction = sum(row[0] for row in samples if not row[column]) / total
            return mean, fraction

        yield key, (total, *metric(1), *metric(2), total / sum(row[3] for row in samples))


def analyze(decoded, ids=None, window=None, edges=(), *, profile=None, details=False):
    """Resolve mapped IDs or raw PCs per wave, then aggregate alternative causes."""
    require(profile in (None, "gfx11"), "unknown counter profile")
    require(decoded["unit"] == "ATT ticks", "invalid time unit")
    if ids is not None:
        require(all(i is None or type(i) is int and i >= 0 for i in ids), "invalid mapping")
    if window is not None:
        require(len(window) == 2 and 0 <= window[0] < window[1]
                and (ids is None or window[1] <= len(ids)), "invalid ATT window")
    incoming = defaultdict(set)
    for edge in edges:
        src, dst, kind = edge["producer"], edge["consumer"], edge["kind"]
        if src is None or dst is None:
            continue
        distance = edge.get("distance")
        require(type(src) is int and type(dst) is int and min(src, dst) >= 0
                and isinstance(kind, str) and kind and
                (distance is None or type(distance) is int and distance >= 0), "invalid dependency")
        incoming[dst].add((src, kind, distance))

    waves = []
    aggregate = defaultdict(list)
    for wave in decoded["waves"]:
        complete = list(_translate(wave["events"], ids))
        field = "id" if ids is not None else "pc"
        selected = [i for i, (event, _, _) in enumerate(complete)
                    if window is None or window[0] <= event[field] < window[1]]
        nodes = [complete[i] for i in selected]
        if not nodes:
            continue
        inferred = ()
        if profile == "gfx11":
            from .counters import counter_edges
            inferred = counter_edges(complete)
        # Project before cropping. A producer outside the observation window
        # remains a possible cause but must not be proposed as a local edit.
        full = _graph(complete, incoming, inferred)
        index = {i: j for j, i in enumerate(selected)}
        links = [{(index[j], kind) for j, kind in full[i] if j in index} for i in selected]
        external = [len(full[i]) - len(local) for i, local in zip(selected, links)]
        stalls = [e["stall"] for e, _, _ in nodes]
        parents = [{j for j, _ in group} for group in links]
        span, slack = critical_path(stalls, parents)
        # Retain all graph constraints. Only charge a node to the local
        # objective if both endpoints can be identified inside this window.
        local_cost = [stall if nodes[i][1] is not None and any(
            nodes[j][1] is not None for j in parents[i]) else 0 for i, stall in enumerate(stalls)]
        local_span, local_slack = critical_path(local_cost, parents)
        info = dict(wave=wave["wave"], nodes=len(nodes), edges=sum(map(len, links)),
                    chain_ticks=span, local_chain_ticks=local_span, stall_ticks=sum(stalls),
                    unmapped_ticks=sum(e["stall"] for e, key, _ in nodes if key is None))
        if details:
            info["events"] = [
                dict(index=i, id=k, pc=e["pc"], segment=s, issue=e["issue"], stall=e["stall"],
                     slack=slack[i], local_slack=local_slack[i], external=external[i],
                     parents=[list(p) for p in sorted(links[i])])
                for i, (e, k, s) in enumerate(nodes)
            ]
        waves.append(info)
        for key, value in _fold(nodes, links, external, slack, local_slack):
            aggregate[key].append(value)
    causes = []
    for (src, dst, kind), samples in aggregate.items():
        ticks, slack, critical, local, important, fractions = zip(*samples)
        confidence = sum(fractions) / len(waves) if src is not None else 0
        causes.append(dict(producer=src, consumer=dst, kind=kind, ticks=median(ticks),
                           slack=median(slack), critical_fraction=sum(critical) / len(samples),
                           local_slack=median(local), local_critical_fraction=(
                               sum(important) / len(samples) if src is not None else 0),
                           support=len(samples), confidence=confidence))
    return dict(schema="att-stall-chain/2", unit="ATT ticks", scope="per-wave stall DAG", profile=profile,
                coordinates="mapped" if ids is not None else "pc", waves=waves,
                causes=sorted(causes, key=lambda x: -x["ticks"] * x["confidence"]),
                rejected=decoded.get("rejected", {}))
