"""Whole-path ready-list proposals, carrying an explicit fast state across regions."""

from gpu_sim.fast import State
from ..space import bits


def schedule(domain, ids, ops, parent, policy, preserve, frozen):
    # Carry all outstanding services into the first region. Timing is a
    # ranking hint only. No simulated completion removes a hard predecessor.
    state = State()
    for i in ids:
        state.step(ops[parent[i]])
    order = list(parent)
    priority = {j: i for i, j in enumerate(parent)}
    windows = {w[0]: (w, hard) for w, _, hard, _ in domain.regions}
    cursor = 0
    while cursor < len(ids):
        pos = ids[cursor]
        if pos not in windows or pos in frozen:
            state.step(ops[parent[pos]])
            cursor += 1
            continue
        span, view = windows[pos]
        if ids[cursor : cursor + len(span)] != span or view.forced:
            state.step(ops[parent[pos]])
            cursor += 1
            continue
        cursor += len(span)
        extra = [0] * len(span)
        previous = {}
        for k in span:
            j = parent[k]
            op = domain.p.code[j]
            # Stable per-counter request sequences or one stable combined
            # sequence. For unrelated ALUs, keep the hard graph only.
            if op.memory:
                key = op.counter if not preserve else None
                if key in previous:
                    extra[j - pos] |= 1 << (previous[key] - pos)
                previous[key] = j
        ready, mask = view.initial, 0
        remaining = {}
        for k in reversed(span):
            item = ops[k]
            remaining[k] = max(item.service, item.issue) + max(
                (remaining[pos + j] for j in bits(view.succ[k - pos])), default=0
            )
        counts = {}
        total = {}
        for k in span:
            port = ops[k].port
            total[port] = total.get(port, 0) + 1
        for k in span:
            options = []
            for j in bits(ready):
                if extra[j] & ~mask:
                    continue
                i = pos + j
                item = ops[i]
                branch = state.fork()
                t = branch.step(item)
                fraction = counts.get(item.port, 0) / total[item.port]
                score = {
                    "critical": (-remaining[i], -item.service),
                    "issue": (-item.service, -remaining[i]),
                    "lead": (-item.latency, -item.service),
                    "balance": (fraction, -item.service),
                    "mix": (
                        -item.service if not counts.get(item.port) else fraction,
                        -remaining[i],
                    ),
                }[policy]
                options.append(((t, bool(item.wait), score, priority[i]), j, branch))
            if not options:
                return None
            _, j, state = min(options)
            order[k] = i = pos + j
            port = ops[i].port
            counts[port] = counts.get(port, 0) + 1
            mask, ready = view.advance(mask, ready, j)
    return order if domain.accepts(order) else None


def proposals(domain, paths, parent, limit=10):
    if not domain.accepts(parent) or not paths:
        return
    # A path may touch just part of a region (e.g. an exit). Keep that
    # projection fixed across all schedules, not only the driving path.
    if any(parent[i] not in ops for ids, ops, _ in paths for i in ids):
        return
    frozen = {
        span[0]
        for span, *_ in domain.regions
        for ids, ops, _ in paths
        if any(i in ops for i in span) and not all(i in ops for i in span)
    }
    seen = {tuple(parent)}
    for policy in ("issue", "balance", "critical", "lead", "mix"):
        for preserve in (True, False):
            for ids, ops, _ in paths:
                if len(seen) > limit:
                    return
                seq = schedule(domain, list(ids), ops, parent, policy, preserve, frozen)
                if seq and tuple(seq) not in seen:
                    seen.add(tuple(seq))
                    yield f"agenda_{policy}_{int(preserve)}", seq
