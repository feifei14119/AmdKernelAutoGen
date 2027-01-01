"""Fair composition of lazy streams and feedback lineages.

Family identifiers identify replay recipes and balance coverage only. Their
spelling carries no intrinsic preference, even when estimates are tied.
"""

from .feedback import absolute_priority
from ..fair import round_robin as interleave


def parent_priority(history):
    """Only the current incumbent owns priority in bounded parent streams.

    Find it before filtering for edit legality. Superseded incumbents still
    compete on measured cycles, even when the current one is ineligible.
    """
    incumbent = next((r for r in reversed(history) if r.get("advance")), None)
    return lambda row: (row is not incumbent, absolute_priority(row))


def displaced_incumbent(history):
    """Allow one more exploration round immediately after a measured handoff."""
    promotions = (r for r in reversed(history) if r.get("advance"))
    leader, former = next(promotions, None), next(promotions, None)
    if not former or not leader.get("confirmed") or not former.get("confirmed"):
        return None
    epoch = leader.get("round")
    if (epoch is None or former.get("round") is None or former["round"] >= epoch
            or former["id"] == leader["id"]
            or any(r.get("round", -1) > epoch for r in history)):
        return None
    return former


def rotate(items, round_id):
    offset = round_id % len(items)
    return items[offset:] + items[:offset]


def plain_sources(sources, controls):
    """Do not strip composed parent edits on a cold or evicted Space."""
    visited = set()
    for source in sources:
        family = source["family"]
        if "@" in family or family in controls or source["id"] in visited:
            continue
        visited.add(source["id"])
        yield source


def parent_streams(generate, sources, rejected):
    """Give each distinct parent a turn before a long stream can fill the cap."""
    def lane(seq, source, parent):
        try:
            for tag in generate(seq, source):
                yield tag, seq, parent
        except ValueError as exc:
            rejected.append(str(exc))

    yield from interleave(lane(*args) for args in sources)


def joint_priority(row, selected, prefix, base, previous=()):
    """Share each mechanism's budget across parent schedules before model ranking."""
    def lineage(r):
        return r["action"].get("layout_parent", r["parent"])

    source = lineage(row)
    related = [r for r in selected if r["family"].startswith(prefix)]
    return (
        sum(lineage(r) == source for r in related),
        source == base,
        sum(lineage(r) == source for r in previous),
        sum(r["family"] == row["family"] for r in related),
        row["prediction"] or float("inf"),
    )


def reserve_sibling(history, *, model_diversity=False):
    """Explore an independent residual on promotion, or a sibling on a stall.

    Compare only siblings measured in the same confirmation round as the
    incumbent. An increment is a provisional paired signal, never promotion.
    Do not spend the reserve again if a child was already tried.
    """
    leader = next((r for r in reversed(history) if r.get("advance")), None)
    if not leader or not leader.get("confirmed") or not leader.get("parent"):
        return None
    epoch = leader.get("round")
    if epoch is None:
        return None
    latest = max(r.get("round", -1) for r in history)
    if latest == epoch:
        return complementary_sibling(history, leader) if model_diversity else None
    if latest != epoch + 1:
        return None
    tested = {r.get("parent") for r in history if r.get("round") == epoch + 1}
    if leader["id"] not in tested:
        return None
    alternatives = (
        r for r in history
        if r.get("round") == epoch and r.get("parent") == leader["parent"]
        and r.get("confirmed") and not r.get("advance") and r["id"] not in tested
        and r.get("gain", 0) > 0 and (r.get("increment") or 0) > 0
    )
    return max(alternatives, key=lambda r: r["increment"], default=None)


def complementary_sibling(history, leader):
    """Reserve another model-error regime among competitive measured siblings.

    For measured near-ties, explore the opposite side of the model error.
    The sibling must have gained more against the previous incumbent than
    it lost to the promoted schedule in the same set of paired blocks.
    The timing gap must also be smaller than either forecast error, so
    neither forecast resolves the pair. No absolute timing cutoff is used.
    """
    from .screening import trusted

    if not trusted(leader) or not (leader.get("increment") or 0) > 0:
        return None
    leader_error = leader["prediction"] - leader["cycles"]

    def eligible(row):
        if (row.get("round") != leader["round"] or row.get("parent") != leader["parent"]
                or not row.get("confirmed") or row.get("advance")
                or not row.get("gain", 0) > 0 or not trusted(row)):
            return False
        delta = row.get("increment") or 0
        error = row["prediction"] - row["cycles"]
        gap = abs(row["cycles"] - leader["cycles"])
        return (delta > leader["increment"] - delta and error * leader_error < 0
                and gap < min(abs(error), abs(leader_error)))

    return max(filter(eligible, history), key=lambda r: r["increment"], default=None)


def exploration_peer(leader, rivals, *, handoff=False):
    """Choose one secondary lane, without changing promotion or measurement.

    Compare the fastest eligible rival with peers using their common baseline
    from the same blocks. A gap within one median absolute deviation is a
    scheduling heuristic only, not a confidence bound or acceptance test.
    """
    from statistics import median
    from ..actions.continuation import coordinates

    fastest = min(rivals, key=absolute_priority)
    if "_feedback" in fastest:
        # A refreshed result no longer shares the original paired blocks.
        return fastest
    ref = fastest.get("ratios") or []
    if fastest.get("round") is None or len(ref) < 2 or not leader.get("order"):
        return fastest

    def positions(row):
        # Composed edits can share their initial order but move different PCs.
        order = row["order"]
        if row.get("proof"):
            try:
                order = coordinates(order, row["proof"]).source
            except ValueError:
                # This action has no known PC projection. Never use a guessed one.
                return None
        return {key: i for i, key in enumerate(order) if key is not None}

    base = positions(leader)
    if not base:
        return fastest

    def distance(row):
        if not row.get("order"):
            return None
        other = positions(row)
        if not other or base.keys() != other.keys():
            return None
        return sum(abs(index - other[key]) for key, index in base.items())

    best = fastest
    spread = distance(fastest)
    if spread is None:
        return fastest
    for row in rivals:
        samples = row.get("ratios") or []
        if (row is fastest or "_feedback" in row or row.get("round") != fastest["round"]
                or len(samples) != len(ref)):
            continue
        deltas = [a - b for a, b in zip(ref, samples, strict=True)]
        center = median(deltas)
        if abs(center) > median(abs(d - center) for d in deltas):
            continue
        gap = distance(row)
        if gap is not None and gap > spread:
            best, spread = row, gap
    # The incumbent and its closest sibling can consume both continuation
    # lanes even when their paired times are indistinguishable. On a handoff
    # only, allow an improving but independently derived branch to use the
    # secondary lane. No promotion, larger quota or guessed PC projection.
    def paired(row):
        group = leader.get("confirm")
        samples = row.get("confirm")
        return (row.get("confirmed") and "_feedback" not in row
                and row.get("round") == leader.get("round")
                and group and samples and len(group) == len(samples) == len(ref)
                and all(all(k in a and a[k] == b.get(k) for k in ("seed", "offset"))
                        for a, b in zip(group, samples, strict=True)))

    if (handoff and leader.get("advance") and leader.get("confirmed")
            and "_feedback" not in leader and leader.get("parent") is not None
            and best.get("parent") == leader["parent"] and paired(best)):
        gaps = [a["p50"] - b["p50"]
                for a, b in zip(leader["confirm"], best["confirm"], strict=True)]
        middle = median(gaps)
        if abs(middle) <= median(abs(x - middle) for x in gaps):
            choices = []
            for row in rivals:
                if (row.get("parent") is None or row["parent"] == leader["parent"]
                        or not (row.get("increment") or 0) > 0 or not row.get("gain", 0) > 0
                        or not paired(row)):
                    continue
                gap = distance(row)
                if gap is not None and gap > spread:
                    choices.append((row["increment"], gap, row))
            if choices:
                return max(choices, key=lambda item: item[:2])[2]
    return best
