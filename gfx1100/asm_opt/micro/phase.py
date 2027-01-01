"""Move resource streams across homologous regions with variable lead and spread."""

from collections import defaultdict
from itertools import groupby
from ..isa import resource


def shifts(domain, parent, limit=64):
    """Vary centroid and width of interleaving, preserving each stream's order."""
    if limit <= 0:
        return
    groups = defaultdict(list)
    code = domain.p.code
    for ids, _, _, _ in domain.regions:
        for movable, run in groupby(ids, lambda i: bool(resource(code[parent[i]]))):
            if not movable:
                continue
            slots = list(run)
            seq = [parent[i] for i in slots]
            kinds = tuple(resource(code[i]) for i in seq)
            if len(set(kinds)) < 2:
                continue
            # Equivalent initial topology is not required for safety. Every
            # site must pass the hard domain, then full certification.
            for kind in dict.fromkeys(kinds):
                anchors = [i for i in seq if resource(code[i]) == kind]
                fill = [i for i in seq if resource(code[i]) != kind]
                if len(anchors) >= 2:
                    groups[kind, kinds].append((slots, anchors, fill))
    seen = {tuple(parent)}
    by_size = sorted(groups.values(), key=lambda g: -len(g) * len(g[0][0]))
    for center, spread in [
        (4, 2),
        (4, 4),
        (4, 8),
        (2, 4),
        (6, 4),
        (3, 2),
        (5, 2),
        (3, 4),
        (5, 4),
        (2, 2),
        (6, 2),
        (4, 0),
        (1, 2),
        (7, 2),
    ]:
        for cohort in by_size:
            order = parent.copy()
            for slots, anchors, fill in cohort:
                gaps = defaultdict(list)
                for k, i in enumerate(fill):
                    step = (2 * k + 1 - len(fill)) * spread / (2 * len(fill))
                    gap = round((center + step) * len(anchors) / 8)
                    gaps[max(0, min(gap, len(anchors)))].append(i)
                seq = gaps[0].copy()
                for k, i in enumerate(anchors, 1):
                    seq.append(i)
                    seq.extend(gaps[k])
                order[slots[0] : slots[-1] + 1] = seq
            if tuple(order) in seen or not domain.accepts(order):
                continue
            seen.add(tuple(order))
            yield f"phase_{center}_{spread}", order
            if len(seen) > limit:
                return
