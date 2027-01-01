"""Deterministic strategy portfolio with feedback and optional proposal-only Advisor."""

from collections import defaultdict
from dataclasses import replace
from itertools import islice
from ..fair import round_robin, shape
from . import scheduling, sync
from .hardware import evaluate, simulate

from ..core import digest, require
from ..reorder import edit
from ..scheduler import schedules
from ..isa import resource
from .proof import DS, certify


def move(region, order):
    return dict(op="schedule_region", region=list(region), order=list(order))


def interleaves(reads, math, chunk, cuts):
    require(
        len(reads) == chunk * len(cuts)
        and sorted(cuts) == list(cuts)
        and 0 <= cuts[0] <= cuts[-1] <= len(math),
        "bad cut points",
    )
    out = list(math)
    for j in reversed(range(len(cuts))):
        out[cuts[j] : cuts[j]] = reads[j * chunk : (j + 1) * chunk]
    return out


def proposals(p, graph, domain, config, advisor=None):
    # Strategy providers identify homologous windows. Emit ordinary DSL actions
    # against parent instruction IDs, never accept rendered assembly.
    def region(windows, kind):
        r = windows[0]
        anchors = [i for i in r if resource(p.code[i]) == kind]
        fill = [i for i in r if resource(p.code[i]) != kind]

        def repeat(order):
            index = [r.index(i) for i in order]
            return [move(w, [w[j] for j in index]) for w in windows]

        if fill and anchors:
            for chunk in config["chunks"]:
                if len(fill) % chunk:
                    continue
                n = len(fill) // chunk
                if n > len(anchors):
                    cuts = [i * len(anchors) // n for i in range(n)]
                    yield "split_" + str(chunk), repeat(interleaves(fill, anchors, chunk, cuts))
                for stride in range(1, len(anchors) + 1):
                    cuts = [stride * j for j in range(n)]
                    if cuts[-1] > len(anchors):
                        break
                    if n < 2:
                        break
                    family = "split_" + str(chunk)
                    # A caller may name a cut family explicitly. All other cuts
                    # share the same strategy; none has a built-in preference.
                    suffix = "".join(map(str, cuts)) if max(cuts) < 10 else "-".join(map(str, cuts))
                    named = family + "_" + suffix
                    if any(
                        named in config.get(k, ()) for k in ("families", "priority", "cover_all")
                    ):
                        family = named
                    yield family, repeat(interleaves(fill, anchors, chunk, cuts))
            for i in range(1, min(len(anchors), config["width"]) + 1):
                yield "early_compute", repeat(anchors[:i] + fill + anchors[i:])
        if len(anchors) >= 2:
            for i in range(min(len(anchors) - 1, config["width"])):
                order = r.copy()
                a, b = map(r.index, anchors[i : i + 2])
                order[a], order[b] = order[b], order[a]
                yield "swap", repeat(order)

    def beam(windows):
        r = windows[0]
        for family, order in schedules(p, graph, [], r, "L2", config["width"]):
            if order != r:
                loc = [r.index(i) for i in order]
                yield "beam_" + family, [move(w, [w[j] for j in loc]) for w in windows]

    def sources():
        if config["wait_level"] >= 1 and domain.get("sync_scopes"):
            yield sync.proposals(
                p, graph, domain["sync_scopes"], domain["allowed"], config["width"]
            )
        for windows in domain["regions"]:
            yield beam(windows)
            for kind in dict.fromkeys(resource(p.code[i]) for i in windows[0]):
                if kind:
                    yield region(windows, kind)
        yield auxiliary(p, domain, config, advisor)

    yield from round_robin(sources())


def auxiliary(p, domain, config, advisor):
    for windows in domain["fill"]:
        for offset in (0, 1, len(windows[0]) // 2):
            yield "scalar_fill", [move(w, w[:offset] + w[-1:] + w[offset:-1]) for w in windows]
    if config["wait_level"] >= 1:
        for windows in domain["wait"]:
            for n in range(1, min((len(w) for w in windows), default=0)):
                yield (
                    "wait_position",
                    [move(w, w[: -n - 1] + w[-1:] + w[-n - 1 : -1]) for w in windows if len(w) > n],
                )
    if config["wait_level"] >= 2:
        for pair in domain["vm"]:
            first, second = pair
            actions = [dict(op="recompute_waits", id=first, text="s_waitcnt vmcnt(0)")]
            yield "vm_drain", actions
            yield (
                "vm_redundant",
                actions + [dict(op="recompute_waits", id=second, text=p.code[first].text)],
            )
    yield from domain.get("extra", [])
    if advisor is not None:
        for a in islice(
            advisor.propose(dict(regions=domain["regions"], level="L2")), config["width"]
        ):
            yield (
                "advisor",
                (
                    a.get("actions")
                    if isinstance(a, dict)
                    and all(a.get(k) for k in ("hypothesis", "evidence", "falsify"))
                    else None
                ),
            )


def explore(p, graph, domain, profile, config, validate, advisor=None, proposed=None, guard=None):
    archive = {}
    rejected = []
    seen = set()
    limit = config["proposal_limit"]
    base = list(range(len(p.code)))
    allowed = set(domain["allowed"])
    regimes = config["families"]
    dynamic = config.get("scheduler")
    source = proposals(p, graph, domain, config, advisor) if proposed is None else proposed
    if dynamic and proposed is None:
        source = round_robin((source, scheduling.proposals(p, graph, domain, profile, config)))
    stream = (
        (fam, actions)
        for fam, actions in source
        if not regimes or fam in regimes or proposed is not None
    )
    stopped = "exhausted"
    for n, (fam, actions) in enumerate(stream):
        if n >= limit:
            stopped = "proposal_limit"
            break
        try:
            require(
                isinstance(actions, list)
                and 0 < len(actions) <= 100
                and all(isinstance(a, dict) for a in actions),
                "invalid actions",
            )
            order, fixes = edit(len(base), actions, "L2", [])
            key = digest([order, fixes])[:20]
            if key in archive:
                archive[key]["aliases"].append(fam)
                continue
            if order == base and not fixes:
                continue
            if key in seen:
                continue
            seen.add(key)
            if guard is not None:
                require(not fixes and guard(order), "outside scheduling domain")
            if "generic_groups" in domain:
                from ..reorder import verify

                verify(p, graph, order, domain["generic_groups"], "L2", fixes)
                proof = dict(generic=True)
            else:
                proof = certify(
                    p,
                    graph,
                    order,
                    fixes,
                    allowed,
                    config["wait_level"],
                    domain.get("sync_scopes", ()),
                )
            proof["semantics"] = validate(order, fixes)
            local = []
            for a, b in zip(graph["blocks"], graph["blocks"][1:]):
                if order[a:b] != base[a:b] or fixes.keys() & set(base[a:b]):
                    local.append(
                        profile.score(
                            [
                                replace(p.code[i], text=fixes[i]) if i in fixes else p.code[i]
                                for i in order[a:b]
                            ]
                        )
                    )
            projection = {}
            if dynamic:
                projection = evaluate(p, domain, order, fixes, profile, dynamic)
                if not projection["paths"]:
                    projection["paths"] = [
                        simulate(
                            [
                                replace(p.code[i], text=fixes.get(i, p.code[i].text))
                                for i in order[a:b]
                            ],
                            profile,
                            loop=False,
                            addresses=domain.get("addresses"),
                        )
                        for a, b in zip(graph["blocks"], graph["blocks"][1:])
                        if order[a:b] != base[a:b] or fixes.keys() & set(base[a:b])
                    ]
                    projection["priority"] = sum(x["priority"] for x in projection["paths"])
            interleaved = guard is not None and any(
                scheduling.interleaved_windows(p, [order[i] for i in loop["positions"]])
                for loop in domain.get("loops", [])
            )
            for ws in domain.get("regions", []):
                for w in ws:
                    pattern = "".join(
                        (
                            "D"
                            if p.code[order[i]].op == DS
                            else "M" if resource(p.code[order[i]]) == "matrix" else "?"
                        )
                        for i in w
                    )
                    if "MD" in pattern and "DM" in pattern:
                        interleaved = True
            # Unsupported timing is not a zero-cost candidate. Keep projections
            # for inspection and use the same neutral priority for unproven paths.
            if dynamic:
                reliable = (
                    bool(domain.get("loops"))
                    and bool(projection["paths"])
                    and all(
                        path["coverage"] == "supported"
                        and path["advisory_rank"]
                        and path["converged"]
                        and not path["unknown"]
                        for path in projection["paths"]
                    )
                )
            else:
                reliable = False  # Historical ATT rows are diagnostics only.
            source = p.render(order, fixes)
            archive[key] = dict(
                id=key,
                family=fam,
                aliases=[],
                actions=actions,
                order=order,
                fixes={str(k): v for k, v in fixes.items()},
                source_sha256=digest(source.encode()),
                proof=proof,
                model=local,
                interleaved=interleaved,
                projection=projection,
                score_eligible=reliable,
                score=projection["priority"] if reliable else 0,
            )
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as err:
            rejected.append(dict(family=fam, reason=str(err), actions=actions))
    return dict(legal=list(archive.values()), rejected=rejected, stop=stopped)


def batch(pool, history, budget, seed, priority):
    """Round 0 covers families; next rounds sample elites' nearest neighbors and new families."""
    buckets = defaultdict(list)
    def group(v):
        if v["family"] in priority:
            return (0, priority.index(v["family"]))
        return (1, shape(v["order"], v["fixes"]))
    for v in pool:
        if v["id"] not in history:
            buckets[group(v)].append(v)
    tie = lambda v: digest([seed, v["id"]])
    covered = all(v.get("score_eligible", True) for rows in buckets.values() for v in rows)
    rank = lambda v: (v["score"] if covered else 0, tie(v))
    families = sorted(buckets, key=lambda f: (f[0], f[1] if not f[0] else digest([seed, f])))
    picks = []

    def take(row):
        if row not in picks and len(picks) < budget:
            picks.append(row)

    elite = sorted(
        (v for v in pool if history.get(v["id"], 0) > 0), key=lambda v: -history[v["id"]]
    )
    if elite and families:
        rest = [v for rows in buckets.values() for v in rows]
        for leader in elite[:2]:

            def distance(v):
                return sum(a != b for a, b in zip(v["order"], leader["order"], strict=True)) + int(
                    v["fixes"] != leader["fixes"]
                )

            take(min(rest, key=lambda v: (distance(v), rank(v))))
        tried = {group(v) for v in pool if v["id"] in history}
        families.sort(key=lambda f: f in tried)
    # Every structural bucket retains an unmodelled representative even with negative priors.
    for f in families:
        take(min(buckets[f], key=rank))
    for f in families:
        take(min(buckets[f], key=tie))
    for v in sorted((v for rows in buckets.values() for v in rows), key=rank):
        take(v)
    return picks


def refine(pool, history, width):
    # Compose independent successful edits and make one adjacent mutation
    # of the elite. Each proposal starts at the same immutable parent.
    top = sorted(
        (v for v in pool if history.get(v["id"], 0) > 0 and not v["fixes"]),
        key=lambda v: -history[v["id"]],
    )
    for leader in top[:2]:
        used = {i for i, j in enumerate(leader["order"]) if i != j}
        made = 0
        for peer in top:
            if all(i == j or i not in used for i, j in enumerate(peer["order"])):
                # Disjoint permutations commute even when their regions overlap.
                perm = [leader["order"][i] for i in peer["order"]]
                yield "combine", leader["actions"] + [move(leader["order"], perm)]
                made += 1
                if made >= width:
                    break
        for i in sorted(used)[:width]:
            if i + 1 < len(leader["order"]):
                a, b = leader["order"][i : i + 2]
                yield "neighbor", leader["actions"] + [dict(op="swap", source=a, target=b)]
