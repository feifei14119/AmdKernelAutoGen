"""Dynamic request lifetimes around a cyclic path. Distances are issue slots, not time."""

from collections import defaultdict
from ..isa import resource
from ..core import require


def lifetimes(p, loops, order):
    """Unroll one extra period. Keep every occurrence and path distinct."""
    for path, loop in enumerate(loops):
        seq = [order[i] for i in loop["positions"]]
        n = len(seq)
        require(n > 0, "empty period")
        pending = {}
        for at, i in enumerate(seq * 2):
            x = p.code[i]
            for reg in x.reads:
                if reg in pending:
                    pending[reg]["uses"].append((at, i))
            for reg in x.writes:
                if reg in pending:
                    item = pending.pop(reg)
                    start = item["start"]
                    reads = item.pop("uses")
                    if reads:
                        first, user = reads[0]
                        last, release = reads[-1]
                        yield dict(
                            **item,
                            path=path,
                            reg=reg,
                            first=user,
                            last=release,
                            lead=first - start,
                            live=last - start,
                            slack=at - last,
                            wraps=first >= n,
                            reuse=i,
                            reuse_wraps=at >= n,
                        )
                if (
                    at < n
                    and x.memory
                    and resource(x)
                    and x.memory.endswith(":R")
                    and reg.startswith("v")
                ):
                    pending[reg] = dict(start=at, producer=i, uses=[])


def schedule(domain, loops, parent, limit=16):
    """Retarget prefetch distance and last use on both sides of cycle cuts.

    Only modify orders inside fixed regions. No speculation across branches,
    no new requests, and no assumption about partial memory-counter ordering.
    """
    if limit <= 0 or not domain.accepts(parent):
        return
    windows = defaultdict(list)
    for life in lifetimes(domain.p, loops, parent):
        windows[life["producer"]].append(life)
    if not windows:
        return
    # A short last-use-to-rewrite gap creates pressure in the next period.
    # Move ready final readers first, then advance the following definitions.
    seen = {tuple(parent)}
    for cross in (True, False):
        chosen = {
            k: v
            for k, v in windows.items()
            if not cross or any(x["reuse_wraps"] or x["wraps"] for x in v)
        }
        if not chosen:
            continue
        for distance in (1, 2, 4, 8, len(parent)):
            for direction in ("prefetch", "release", "both", "delay"):
                order = parent.copy()
                early = set(chosen) if direction in ("prefetch", "both") else set()
                if direction in ("release", "both"):
                    early.update(x["last"] for v in chosen.values() for x in v)
                late = set(chosen) if direction == "delay" else set()
                for ids, _, hard, _ in domain.regions:
                    start = ids[0]
                    seq = order[start : start + len(ids)]
                    if not (early | late).intersection(seq):
                        continue
                    # Adjacent transpositions preserve each stream internally.
                    for _ in range(min(distance, len(seq))):
                        changed = False
                        for j in (
                            range(len(seq) - 2, -1, -1) if late else range(len(seq) - 1)
                        ):
                            a, b = seq[j : j + 2]
                            if not (
                                (b in early and a not in early)
                                or (a in late and b not in late)
                            ):
                                continue
                            if hard.need[b - start] & (1 << (a - start)):
                                continue
                            seq[j], seq[j + 1] = b, a
                            changed = True
                        if not changed:
                            break
                    order[start : start + len(seq)] = seq
                if tuple(order) in seen or not domain.accepts(order):
                    continue
                seen.add(tuple(order))
                metrics = list(lifetimes(domain.p, loops, order))
                if not metrics:
                    continue
                yield (
                    f"cyclic_{direction}_{distance}_{int(cross)}",
                    order,
                    dict(
                        mechanism="cyclic",
                        direction=direction,
                        distance=distance,
                        cyclic_only=cross,
                        wrapped_uses=sum(x["wraps"] for x in metrics),
                        min_release_gap=min(x["slack"] for x in metrics),
                        min_load_lead=min(x["lead"] for x in metrics),
                        live_register_slots=sum(x["live"] for x in metrics),
                    ),
                )
                if len(seen) > limit:
                    return
