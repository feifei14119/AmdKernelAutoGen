"""Measurement reservations. Directions compete on evidence, never on kernel IDs."""

from collections import Counter
from random import Random
from ..core import require
from .feedback import choose, relative

DEFAULT_SHARES = dict(model=35, sweep=25, sync=15, local=15, explore=10)


def quotas(n, shares):
    require(
        isinstance(shares, dict)
        and set(shares) == set(DEFAULT_SHARES)
        and all(type(v) == int and v >= 0 for v in shares.values())
        and sum(shares.values()) == 100,
        "invalid measurement shares",
    )
    # Stable largest remainders; independent of JSON object order.
    names = ["sweep", "sync", "local", "explore", "model"]
    q = {k: n * shares[k] // 100 for k in names}
    for k in sorted(names, key=lambda k: -(n * shares[k] % 100))[: n - sum(q.values())]:
        q[k] += 1
    return q


def reserve(pool, n, seed, weight, hist, shares, report):
    q = quotas(n, shares)
    if weight < 0.2:
        q["explore"] += q["model"] // 2
        q["model"] -= q["model"] // 2
    report["targets"] = q
    rng = Random(seed)
    left = {r["id"]: r for r in pool}
    picked = []

    def take(r, k):
        if left.pop(r["id"], None) is not None:
            picked.append(dict(r, origin=k))

    def cut(r):
        return r.get("action", {}).get("cut_group")

    best = {}
    for r in sorted(hist, key=relative, reverse=True):
        if cut(r):
            best.setdefault(cut(r), r)
    cuts = [r for r in pool if cut(r)]
    # Input order alternates widths across cohorts. Cover distinct groups
    # before repeating a group. Reserve a separate lane for sync/chain moves.
    counts = Counter(cut(r) for r in hist if cut(r))
    for lane in ["sweep", "sync", "local"]:

        def rank(r):
            a = r["action"]
            key = cut(r)
            if lane == "local":
                old = best[key]
                return (
                    -relative(old),
                    counts[key],
                    abs(a["width"] - old["action"]["width"]),
                )
            return (
                counts[key],
                a["copies"] == 1,
                a["inside"],
                a["size"] == 1,
                not a["fence"] if lane == "sync" else a["mode"] == "plain",
            )

        options = [
            r
            for r in cuts
            if r["id"] in left
            and (
                lane == "sweep"
                or (
                    lane == "sync"
                    and (r["action"]["fence"] or r["action"]["mode"] != "plain")
                )
                or (lane == "local" and cut(r) in best)
            )
        ]
        for j in range(q[lane]):
            if not options:
                break
            r = min(options, key=rank)
            options.remove(r)
            counts[cut(r)] += 1
            take(r, lane)
        if lane == "local":
            spare = q[lane] - sum(r["origin"] == lane for r in picked)
            parents = {
                r["id"] for r in sorted(hist, key=relative, reverse=True)[: max(1, n)]
            }
            for r in [x for x in left.values() if x["parent"] in parents][:spare]:
                take(r, lane)
    ranked = sorted(
        [r for r in left.values() if r.get("prediction")], key=lambda r: r["prediction"]
    )
    for r in ranked[: q["model"]]:
        take(r, "model")
    for r in rng.sample(list(left.values()), min(len(left), q["explore"])):
        take(r, "explore")
    if len(picked) < n and left:
        picked.extend(choose(list(left.values()), n - len(picked), seed, weight, hist))
    report["nominated"] = dict(Counter(x["origin"] for x in picked))
    return picked
