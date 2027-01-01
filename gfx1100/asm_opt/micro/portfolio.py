"""Budgeted experiments. No device access or operator assumptions."""

from random import Random

from ..core import digest, require
from ..fair import shape


def validate(cfg, parents):
    c = cfg["scheduler"]
    require(
        all(
            type(c[k]) is int and c[k] > 0
            for k in ("beam_width", "max_periods", "elite", "top_k", "patience", "population")
        )
        and all(type(c[k]) is int and c[k] >= 0 for k in ("warmup", "random_paths"))
        and c["warmup"] + 3 <= c["max_periods"] <= 128
        and c["beam_width"] <= 256
        and c["random_paths"] <= 4096
        and 0 <= c["explore"] <= 1
        and cfg["proposal_limit"] <= c["population"]
        and c["top_k"] <= sum(cfg["batches"])
        and sum(cfg["batches"]) <= c["population"] <= 10000
        and cfg["policy"]["max_confirmations"] >= parents * (1 + 7 * c["top_k"]),
        "invalid search or multiple-comparison budget",
    )


def rank(v, seed):
    # An archived opcode string says nothing about the current dependencies.
    return (v["score"], digest([seed, v["id"]]))


def select(pool, hist, budget, cfg, rnd):
    from .search import batch

    if not cfg.get("scheduler"):
        return batch(pool, hist, budget, cfg["seed"] + rnd, cfg["priority"])
    seed = cfg["seed"] + rnd
    choices = [v for v in pool if v["id"] not in hist]
    covered = all(v.get("score_eligible", True) for v in choices)
    choices.sort(key=lambda v: rank(v, seed) if covered else digest([seed, v["id"]]))
    result = {}

    def take(v):
        if len(result) < budget:
            result.setdefault(v["id"], v)

    if not rnd:
        if cfg.get("search_mode"):
            # Cover the shared shortlist controls and detailed leader on hardware.
            for v in pool[:3]:
                if v["id"] not in hist:
                    take(v)
        for f in cfg["priority"]:
            first = next((v for v in choices if v["family"] == f), None)
            if first:
                take(first)
        for f in cfg.get("cover_all", []):
            for v in choices:
                if v["family"] == f:
                    take(v)
    else:
        # Diversity depends on actual movement, never on a reserved name.
        covered_shapes = set()
        for v in choices:
            if len(covered_shapes) >= max(1, budget // 2):
                break
            kind = shape(v.get("order", ()), v.get("fixes"))
            if kind not in covered_shapes:
                covered_shapes.add(kind)
                take(v)
    rest = [v for v in choices if v["id"] not in result]
    for v in Random(seed).sample(rest, min(len(rest), int(budget * cfg["scheduler"]["explore"]))):
        take(v)
    for v in choices:
        take(v)
    return list(result.values())


def mutations(pool, hist, cfg, rnd, domain):
    from .search import move

    rng = Random(cfg["seed"] + rnd)
    leaders = sorted(
        [v for v in pool if hist.get(v["id"], 0) > 0 and not v["fixes"]],
        key=lambda v: -hist[v["id"]],
    )[: cfg["scheduler"]["elite"]]
    for _ in range(cfg["width"]):
        for v in leaders:
            seq = v["order"].copy()
            ws = rng.choice(domain["mixed"]) if domain["mixed"] else []
            if not ws:
                return
            i, j = rng.sample(range(len(ws[0])), 2)
            for w in ws:
                part = [seq[k] for k in w]
                part.insert(j, part.pop(i))
                seq[w[0] : w[-1] + 1] = part
            yield "mutate", [move(range(len(seq)), seq)]


def finalists(pool, hist, k):
    """Select on screening results only, without privileging one instruction mix."""
    candidates = {v["id"] for v in pool}
    keys = [key for key, x in hist.items() if x > 0 and key in candidates]
    require(keys and k > 0, "no distinct binary")
    return sorted(keys, key=lambda key: (-hist[key], str(key)))[:k]


def winner(rows):
    # Keep the primary screening leader for diagnostics if no promotion passed.
    wins = [r for r in rows if r["status"] == "WIN"]
    return (
        max(
            wins,
            key=lambda r: min(r["timings"][k]["interval"][0] for k in ("confirm", "replicate")),
        )
        if wins
        else rows[0]
    )


def rounds(pool, hist, cfg, refine):
    """Yield batches against one growing archive. Caller records measured ratios in hist."""
    stale = 0
    for rnd, budget in enumerate(cfg["batches"]):
        if rnd and cfg["refine"]:
            refine(hist, rnd)
        previous = max(hist.values(), default=0)
        queue = select(pool, hist, budget, cfg, rnd)
        if not queue:
            yield rnd, [], "exhausted"
            return
        yield rnd, queue, None
        require(all(v["id"] in hist for v in queue), "missing screening result")
        stale = stale + 1 if max(hist.values()) <= previous else 0
        if stale >= cfg.get("scheduler", {}).get("patience", len(cfg["batches"]) + 1):
            yield rnd, [], "patience"
            return
    yield len(cfg["batches"]), [], "budget"
