"""Budgeted, deterministic online search. Measurements are lower-is-better periods."""

from collections import Counter
from itertools import combinations, groupby
from math import sqrt, log
from random import Random
from statistics import mean

from ..core import require
from ..isa import resource


def quality(rows, k=4):
    """Measure ranking separately from calibration. Ties never count as wins."""
    pairs = [(x["prediction"], x["cycles"]) for x in rows if x.get("prediction")]
    if not pairs:
        return dict(n=0, weight=0.25)
    counts = Counter(
        (a > c) - (a < c) if b > d else (a < c) - (a > c)
        for (a, b), (c, d) in combinations(pairs, 2)
        if b != d
    )
    total = sum(counts.values())
    distinct = counts[1] + counts[-1]
    tie = counts[0] / total if total else 1
    accuracy = counts[1] / distinct if distinct else None
    # Do not trust a small or tied calibration panel.
    weight = 0.25
    if len(pairs) >= 8:
        weight = (
            0.05
            if tie > 0.6 or accuracy is None or accuracy < 0.5
            else 0.6
            if accuracy >= 0.75
            else 0.25
        )
    ranked = sorted(range(len(pairs)), key=lambda i: pairs[i][0])[:k]
    actual = sorted(range(len(pairs)), key=lambda i: pairs[i][1])[:k]
    return dict(
        n=len(pairs),
        weight=weight,
        tie=tie,
        pair_accuracy=accuracy,
        concordance=(counts[1] - counts[-1]) / max(1, total),
        mape=mean(abs(a / b - 1) for a, b in pairs),
        recall=len(set(actual) & set(ranked)) / len(actual),
        regret=1 - pairs[actual[0]][1] / min(pairs[i][1] for i in ranked),
    )


def signature(program, positions):
    """Runs, transitions, long gaps, distances to use and sync locations."""
    ops = [program.code[i] for i in sorted(positions)]
    kinds = [resource(x) or x.op.split("_")[0] for x in ops]
    f = set()
    last, writes = {}, {}
    for j, (kind, x) in enumerate(zip(kinds, ops)):
        if j:
            f.add(("pair", kinds[j - 1], kind))
        if kind in last:
            f.add(("gap", kind, (j - last[kind]).bit_length()))
        last[kind] = j
        if x.op in ("s_waitcnt", "s_barrier", "s_clause"):
            f.add((x.text, j))
        for r in x.reads:
            if r in writes:
                f.add(("use", kind, (j - writes[r]).bit_length()))
        writes.update(dict.fromkeys(x.writes, j))
    for kind, run in groupby(kinds):
        f.add(("run", kind, len(list(run))))
    return f


def choose(pool, budget, seed, weight, history):
    """Combine family coverage, model, random audit, ties and farthest-first."""
    require(budget > 0 and 0 <= weight <= 1, "invalid selection")
    rng = Random(seed)
    choices = list(pool)
    rng.shuffle(choices)
    left = {r["id"]: r for r in choices}
    chosen = []

    def take(r, why):
        if len(chosen) < budget and left.pop(r["id"], None) is not None:
            chosen.append(dict(r, origin=why))

    for r in choices[: max(1, budget // 8)]:
        take(r, "random")
    ranked = sorted(
        (x for x in choices if x.get("prediction")), key=lambda x: x["prediction"]
    )
    for r in ranked[: round(weight * budget)]:
        take(r, "model")
    allocated = Counter()

    # Budget mechanisms, not individual parameter strings. Recompute the
    # exploration term after each allocation within the batch.
    def arm(row):
        name = row.get("action", {}).get("mechanism", row["family"])
        return next(
            (
                k
                for k in (
                    "dag_pair",
                    "vmem_clause",
                    "interleave",
                    "hoist",
                    "cross",
                    "walk",
                )
                if name.startswith(k + "_")
            ),
            name,
        )

    queues = {}
    past = {}
    for x in history:
        past.setdefault(arm(x), []).append(x)
    for x in left.values():
        queues.setdefault(arm(x), []).append(x)
    for values in queues.values():
        values.sort(
            key=lambda x: (
                bool(x.get("priority")),
                x.get("action", {}).get("pressure", 0),
            )
        )
    for _ in range(max(1, budget // 4)):
        if not queues:
            break

        def priority(k):
            trials = past.get(k, [])
            n = len(trials) + allocated[k]
            if not n:
                return float("inf")
            return (
                mean(relative(x) / max(x["cost"], 0.001) for x in trials)
                if trials
                else 0
            ) + sqrt(2 * log(len(history) + budget + 1) / n)

        k = max(queues, key=priority)
        allocated[k] += 1
        take(queues[k].pop(), "family")
        if not queues[k]:
            del queues[k]
    counts = Counter(x.get("prediction") for x in choices)
    for r in [
        x
        for x in left.values()
        if not x.get("prediction") or counts[x["prediction"]] > 1
    ][: budget // 8]:
        take(r, "uncertain")
    distances = dict.fromkeys(left, 1.0)
    cursor = 0
    while left and len(chosen) < budget:
        for prev in chosen[cursor:]:
            a = prev["features"]
            for key, x in left.items():
                b = x["features"]
                distances[key] = min(
                    distances[key], 1 - len(a & b) / max(1, len(a | b))
                )
        cursor = len(chosen)
        take(max(left.values(), key=lambda x: distances[x["id"]]), "diversity")
    return chosen


def neighbors(domain, elites, rng, attempts):
    """Change one certified region or recombine active regions, then reprove globally."""
    if not elites or not domain.regions:
        return
    for step in range(attempts):
        parent = rng.choice(elites)
        seq = parent["order"].copy()
        ids = rng.choice(domain.regions)[0]
        if step % 7 == 0 and len(elites) > 1:
            peer = rng.choice([x for x in elites if x["id"] != parent["id"]])
            seq[ids[0] : ids[-1] + 1] = [peer["order"][j] for j in ids]
            kind = "combine"
        else:
            width = min(len(ids) - 1, (3, 16, len(ids))[step % 3])
            i = rng.choice(ids)
            j = i + rng.randint(1, width) * rng.choice((-1, 1))
            if j < ids[0] or j > ids[-1]:
                continue
            if step % 5 == 0:
                seq[i], seq[j] = seq[j], seq[i]
                kind = "swap"
            else:
                seq.insert(j, seq.pop(i))
                kind = "insert"
        if seq != parent["order"] and domain.accepts(seq):
            yield kind, seq, parent["id"]


def allocate(groups, remaining, cap):
    """Minimum exploration plus normalized performance, uncertainty and recent gain."""
    require(remaining >= 0 and cap > 0, "bad budget")
    result = dict.fromkeys(groups, 0)
    if not groups:
        return result
    best = max(g["rate"] for g in groups.values()) or 1

    def priority(key):
        g = groups[key]
        return (
            0.2
            + (g["rate"] / best) ** 4
            + 3 * max(0, g["gain"])
            + 1 / sqrt(1 + g["trials"])
        ) / (1 + result[key])

    for _ in range(min(remaining, cap * len(groups))):
        eligible = (k for k in groups if result[k] < cap)
        key = max(eligible, key=lambda k: (not result[k], priority(k)))
        result[key] += 1
    return result


def paired(baseline, trial, policy):
    from ..comparison import compare

    result = compare(list(zip(baseline, trial, strict=True)), policy)
    return result | dict(sample_unit="independent_block")


def ranking_view(states, history, comparable):
    """Bind absolute ranking to previously completed paired controls only."""
    from statistics import median

    anchor = states[-1]["incumbent_confirm"]
    if not anchor or "point" not in anchor[0] or not comparable(anchor, anchor):
        return history
    latest = {}
    incumbent = states[0]["base"]["id"]
    for state in states:
        require(state["incumbent"] == incumbent, "feedback parent drift")
        latest[incumbent] = state
        incumbent = next((x["id"] for x in reversed(state["rows"]) if x.get("advance")), incumbent)

    # Require drift on a repeated candidate. A different incumbent, noisy
    # screen or an isolated unstable confirmation is insufficient evidence.
    def drifted(row):
        last = latest.get(row["id"])
        original = row.get("confirm")
        if not last or not original or "point" not in original[0]:
            return False
        repeat = last["incumbent_confirm"]
        return (last["round"] > row["round"] and comparable(original, original)
                and comparable(repeat, anchor) and not comparable(original, repeat))

    if not any(map(drifted, history)):
        return history

    def project(row):
        samples = row.get("confirm") or row.get("screen")
        if not samples or "point" not in samples[0] or comparable(samples, anchor):
            return row
        # An incomparable observation cannot win an absolute-cycle slot.
        # Keep its original paired evidence and all exploration eligibility.
        view = {}
        last = latest.get(row["id"])
        if last is not None and last["round"] > row["round"]:
            group = last["incumbent_confirm"]
            if comparable(group, anchor):
                view["cycles"] = median(s["p50"] for s in group)
                baseline = last["asm_confirm"]
                if comparable(baseline, group):
                    require(all((a["seed"], a["offset"]) == (b["seed"], b["offset"])
                                for a, b in zip(baseline, group, strict=True)),
                            "unpaired feedback blocks")
                    view["ratios"] = [a["p50"] / b["p50"]
                                      for a, b in zip(baseline, group, strict=True)]
        return dict(row, _feedback=view)

    return [project(row) for row in history]


def absolute_priority(row):
    """Order current evidence first, retaining unmatched rows for exploration."""
    view = row.get("_feedback")
    if view is None:
        return False, row["cycles"]
    if "cycles" in view:
        return False, view["cycles"]
    return True, -relative(row)


def relative(row):
    """Contemporaneous gain, discounted for within-batch instability."""
    from statistics import median

    ratios = row.get("_feedback", {}).get("ratios") or row.get("ratios") or [row["gain"] + 1]
    center = median(ratios)
    mad = median(abs(x - center) for x in ratios)
    return (center - 1 - mad / sqrt(len(ratios))) * (1 if row["confirmed"] else 0.5)


def elites(rows, limit):
    """Retain a measured leader, distinct mechanisms and an exploratory parent."""
    ranked = sorted(rows, key=relative, reverse=True)
    tested = [x for x in ranked if x["confirmed"]]
    result = {r["id"]: r for r in (tested or ranked)[:1]}
    for ix, group in enumerate((ranked, tested, ranked)):
        for r in group:
            if len(result) >= limit:
                break
            if (
                ix == 0
                and len(result) < limit - 1
                and any(x["family"] == r["family"] for x in result.values())
            ):
                continue
            result[r["id"]] = r
    # Retain a distinct, under-sampled branch, even across a short valley.
    if limit >= 3 and len(ranked) > limit:
        novel = [x for x in ranked if x["id"] not in result and not x["confirmed"]]
        if novel:
            other = max(
                novel,
                key=lambda x: (
                    not any(y["family"] == x["family"] for y in result.values()),
                    relative(x),
                ),
            )
            return list(result.values())[: limit - 1] + [other]
    return list(result.values())[:limit]


def finalists(rows, limit):
    return sorted((r for r in rows if r["confirmed"]), key=relative, reverse=True)[
        :limit
    ]


def directions_prior(rows, limit=12):
    """Portable hints contain no instruction IDs, symbol, shape or timings."""
    result = []
    for row in finalists(rows, len(rows)):
        a = row.get("action", {})
        if relative(row) > 0 and "anchor" in a:
            key = [a["mechanism"], a["anchor"], a["distance"]]
            if key not in result:
                result.append(key)
                if len(result) >= limit:
                    break
    return result


def panel_size(pilot, minimum, maximum, resolution):
    """Freeze an even sample count before either final panel, using independent A/A."""
    from statistics import median

    require(
        0 < resolution < 1
        and 16 <= minimum <= maximum <= 512
        and not minimum % 2
        and not maximum % 2,
        "bad panel policy",
    )
    if not pilot:
        return minimum
    center = median(pilot)
    noise = median(abs(x - center) for x in pilot)
    # Robust planning heuristic only. Actual sign intervals use exact ranks.
    return min(maximum, max(minimum, 2 * int(1 + (3 * noise / resolution) ** 2 / 2)))


def refinement_seed(seed, parent):
    """Use different reproducible itineraries for different current-run parents."""
    from ..core import digest

    return int(digest(["refinement/1", seed, parent])[:16], 16)


def descendants(history, pool, count, seed, *, diversify=False, model_diversity=False, covered=()):
    """Mix a measured parent's highest-ranked and structurally different edits.

    Caller supplies only direct, certified derivations. Structural tie breaks
    deliberately vary among parents even when two instruction graphs coincide.
    No identity names, instruction kinds or numeric latency assumptions enter
    the policy. Never consume the exploration budget when there is no progress.
    """

    if count <= 0:
        return []
    winner = next(
        (r for r in reversed(history) if r.get("confirmed") and r.get("advance")),
        None,
    )
    if winner is None:
        return []
    if diversify and count >= 3:
        # A measured challenger can enable a different edit even when its
        # parent lost. Keep at least two thirds for the paired incumbent.
        options = list(pool)
        present = {r.get("parent") for r in options}
        incumbents = [r for r in options if r.get("parent") == winner["id"]]
        if incumbents:
            rivals = [r for r in history if r.get("confirmed") and r["id"] in present
                      and r["id"] != winner["id"] and r.get("cycles", 0) > 0]
            if rivals:
                from .lineages import displaced_incumbent, reserve_sibling, exploration_peer
                sibling = reserve_sibling(history, model_diversity=model_diversity)
                parent = (sibling if any(r is sibling for r in rivals)
                          else exploration_peer(winner, sorted(rivals, key=lambda r: r["id"])))
                quota = count // 3
                # Spend at most one existing peer slot on the displaced
                # incumbent. Other selection lanes may already cover it.
                former = displaced_incumbent(history)
                peers = []
                if (former and former["id"] not in covered and former is not parent
                        and any(r is former for r in rivals)
                        and (quota > 1 or parent["id"] in covered or parent is not sibling)):
                    peers = descendants([former], options, 1, seed)
                peers += descendants([dict(parent, advance=True)], options, quota - len(peers), seed)
                return descendants([winner], incumbents, count - len(peers), seed) + peers
        pool = options
    rows = [r for r in pool if r.get("parent") == winner["id"]]
    if not rows:
        return []
    rng = Random(refinement_seed(seed, winner["id"]))
    # Sort before sampling to be independent of prefetch order.
    rows.sort(key=lambda r: r["id"])
    rng.shuffle(rows)
    chosen = []
    known = set()
    while rows and len(chosen) < count:
        if len(chosen) % 2:
            pick = max(rows, key=lambda r: (len(r["features"] - known), r.get("trace_weight", 0)))
        else:
            pick = min(rows, key=lambda r: (r.get("prediction") or float("inf"), -r.get("trace_weight", 0)))
        rows.remove(pick)
        known.update(pick["features"])
        chosen.append(pick)
    return chosen


def trace_competition(pool, quota):
    """Allow higher-ranked model trials to displace reserved trace trials."""
    if not quota:
        return []
    def traced(row):
        return row.get("action", {}).get("mechanism") == "trace_move"

    direct = [r for r in pool if traced(r)]
    if not direct:
        return []
    ordinary = [r for r in pool if not traced(r) and r.get("prediction")]
    ordinary.sort(key=lambda r: r["prediction"])
    # Only open as many slots as actual trace challengers. Leave the
    # remaining budget to the existing diversity and refinement lanes.
    contenders = direct + ordinary[:min(len(direct), quota)]
    return sorted(contenders, key=lambda r: (
        r.get("prediction") or float("inf"),
        # Within a tie, prefer an actual parent-relative gain over a
        # context-only displacement. Never discount the raw model time.
        -r.get("action", {}).get("counterfactual", {}).get("gain", 0),
        -r.get("trace_weight", 0),
        -r.get("action", {}).get("observation", {}).get("priority", 0),
    ))[:min(len(direct), quota)]


def trace_misses(history):
    """Count measured, unsuccessful trace rounds since the last trace win."""
    rounds = {}
    for row in history:
        if row.get("action", {}).get("mechanism") == "trace_move" and "round" in row:
            rnd = row["round"]
            rounds[rnd] = rounds.get(rnd, False) or bool(row.get("advance"))
    misses = 0
    for rnd in sorted(rounds):
        misses = 0 if rounds[rnd] else misses + 1
    return misses
