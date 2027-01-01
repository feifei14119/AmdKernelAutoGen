"""Deterministic search, bounded proposals and archive of unknown cases."""

from collections import defaultdict
from dataclasses import asdict
from itertools import islice

from .fair import round_robin, shape
from .core import digest, require
from .models import local_prediction
from gpu_sim.profile import load
from .micro.hardware import simulate
from .micro.profile import Profile
from .reorder import edit, verify, wait_candidates
from .scheduler import candidates, spacing_candidates


def search(p, graph, groups, plugin, model, config, advisor=None):
    profile = Profile(device=load())
    level = config["level"]
    width = config["width"]
    budget = config["budget"]
    require(1 <= width <= 64 and 0 < budget <= 10000, "invalid search budget")
    archive, rejected, buckets = {}, [], defaultdict(list)

    def advised():
        if advisor:
            context = {
                "level": level,
                "regions": graph["regions"],
                "groups": groups,
                "budget": budget,
            }
            for item in islice(advisor.propose(context), min(budget, 32)):
                if (
                    isinstance(item, dict)
                    and item.get("hypothesis")
                    and item.get("evidence")
                    and item.get("falsify")
                ):
                    yield "advisor", item.get("actions")
                else:
                    rejected.append(
                        {"family": "advisor", "reason": "missing hypothesis/evidence/falsify"}
                    )

    def waits():
        if level == "L2" and config.get("allow_waits"):
            for i, drain in wait_candidates(p):
                yield (
                    "redundant_vm_wait",
                    [
                        {
                            "op": "recompute_waits",
                            "id": i,
                            "text": "s_waitcnt vmcnt(1)",
                            "proof_drain": drain,
                        }
                    ],
                )

    def sources():
        yield candidates(p, graph, groups, level, width, config.get("region"))
        if hasattr(plugin, "strategies"):
            yield plugin.strategies(p, level)
        if level == "L2":
            yield waits()
            yield spacing_candidates(p, graph, config.get("region"))
        yield advised()

    count = 0
    limit = config.get("proposal_limit", max(256, budget * 20))
    require(limit > 0, "invalid proposal limit")
    for family, actions in islice(round_robin(sources()), limit):
        count += 1
        try:
            require(
                isinstance(family, str) and isinstance(actions, list) and 0 < len(actions) <= 100,
                "invalid proposal",
            )
            order, fixes = edit(len(p.code), actions, level, groups)
            verify(p, graph, order, groups, level, fixes, config.get("allow_waits", False))
            source = p.render(order, fixes)
            require(source != p.source, "unchanged")
            key = digest(source.encode())
            if key in archive:
                archive[key]["families"].append(family)
                continue
            changed = [i for i, j in enumerate(order) if i != j]
            region = next((r for r in graph["regions"] if changed and changed[0] in r), [])
            if config.get("region") is not None:
                require(
                    region and region[0] == config["region"] and set(changed) <= set(region),
                    "outside requested region",
                )
            window = [p.code[order[i]] for i in region]
            pred = local_prediction(model, window)
            projection = (
                simulate(window, profile, loop=False)
                if window and not fixes and set(changed) <= set(region)
                else dict(coverage="unsupported", unknown=["not a single region"])
            )
            archive[key] = {
                "actions": actions,
                "order": order,
                "fixes": fixes,
                "families": [family],
                "prediction": asdict(pred),
                "gpu_sim": projection,
                "source_sha256": key,
            }
            buckets[
                family, "window" if region else "unsupported", region[0] if region else -1
            ].append(key)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as err:
            rejected.append({"family": family, "actions": actions, "reason": str(err)})
    # Keep producer labels in coverage reports only. Even splitting a producer
    # into several aliases must leave the nomination set unchanged.
    lanes = defaultdict(list)
    for (_, _, region), keys in buckets.items():
        for key in keys:
            row = archive[key]
            lanes[region, shape(row["order"], row["fixes"])].append(key)
    for bucket in lanes.values():
        covered = all(archive[key]["gpu_sim"]["coverage"] == "supported"
                      and archive[key]["gpu_sim"].get("advisory_rank") for key in bucket)
        bucket.sort(
            key=lambda key: (
                archive[key]["gpu_sim"]["priority"] if covered else 0,
                digest([config["seed"], archive[key]["order"], archive[key]["fixes"]]),
            )
        )
    regions = defaultdict(list)
    for region, geometry in sorted(lanes, key=lambda lane: digest([config["seed"], lane])):
        regions[region].append(lanes[region, geometry])
    selected = list(islice(round_robin(round_robin(v) for v in regions.values()), budget))
    return {
        "archive": archive,
        "selected": selected,
        "rejected": rejected,
        "attempted": count,
        "stopped": "proposal_limit" if count == limit else "exhausted",
        "coverage": [
            {
                "family": f,
                "model": m,
                "region": r,
                "legal": len(v),
                "selected": len(set(v) & set(selected)),
            }
            for (f, m, r), v in buckets.items()
        ],
        "uncovered_regions": [
            r[0]
            for r in graph["regions"]
            if not any(k in selected for (_, _, i), v in buckets.items() if r[0] == i for k in v)
        ],
    }
