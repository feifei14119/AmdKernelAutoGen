"""Selection quality on a fixed pool. Never break score ties using measured time."""

from math import comb, isfinite
from statistics import mean
from .core import read, require, ROOT


def expected(values, k):
    """Expectation of minimum under sampling without replacement."""
    v = sorted(values)
    n = len(v)
    k = min(n, k)
    return sum(x * comb(n - i - 1, k - 1) for i, x in enumerate(v[: n - k + 1])) / comb(n, k)


def quality(observed, scores, ks=(1, 3, 5, 10)):
    require(
        len(observed) == len(scores) > 0 and all(isfinite(v) and v > 0 for v in observed + scores),
        "invalid pool",
    )
    best = min(observed)
    loss = [v / best - 1 for v in observed]
    order = sorted(range(len(scores)), key=scores.__getitem__)
    out = {}
    for k in ks:
        require(k > 0, "invalid k")
        threshold = scores[order[min(k, len(scores)) - 1]]
        fixed = min((loss[i] for i in order if scores[i] < threshold), default=max(loss))
        tied = [min(fixed, loss[i]) for i in order if scores[i] == threshold]
        draws = k - sum(s < threshold for s in scores)
        out[str(k)] = dict(
            stable_order=min(loss[i] for i in order[:k]),
            random_tie=expected(tied, draws),
            random_pool=expected(loss, k),
            hit2_probability=1 - expected([int(v > 0.02 + 1e-12) for v in tied], draws),
        )
    ranks = {}
    for threshold in (0.02, 0.05, 0.10):
        counts = dict(correct=0, tied=0, inverted=0)
        for i, a in enumerate(observed):
            for j, b in enumerate(observed):
                if b > a * (1 + threshold):
                    d = scores[j] - scores[i]
                    counts["correct" if d > 0 else "tied" if d == 0 else "inverted"] += 1
        ranks[str(threshold)] = counts
    return dict(size=len(scores), distinct=len(set(scores)), top=out, pairs=ranks)


def baseline():
    data = read(ROOT / "doc/schedule-audit.json")["measured"]
    panels = []
    for panel in data["panels"]:
        rows = sorted(panel["rows"], key=lambda x: x["name"])
        require(all(x["stable"] and x["converged"] for x in rows), "invalid regression")
        obs = [x["observed"] for x in rows]
        panels.append(quality(obs, [x["predicted"] for x in rows]))
    return dict(
        groups=len(panels),
        all_tied=sum(p["distinct"] == 1 for p in panels),
        top={
            k: {key: mean(p["top"][k][key] for p in panels) for key in v}
            for k, v in panels[0]["top"].items()
        },
    )


if __name__ == "__main__":
    import json

    print(json.dumps(baseline(), indent=2))
