"""Operator-independent, budgeted online scheduling over verified baselines.

Each symbol denotes an independent workload. The evaluator must report comparable
higher-is-better rates across symbols and lower-is-better periods within a symbol.
Only receipts from this run may influence allocation and convergence.
"""

from dataclasses import dataclass
from math import isfinite
from statistics import median
from typing import Callable, Iterable
from time import monotonic

from .core import require
from .micro.feedback import absolute_priority, allocate, finalists, panel_size, quality
from .micro.screening import trusted


def leaders(by, rnd, start, count):
    """Rank confirmed round rates without a bonus for noise or relative gain."""
    if not count or not start or rnd < start:
        return set()
    eligible = [s for s in by if len(by[s]) >= rnd]
    return set(sorted(
        eligible,
        key=lambda s: median(x["rate"] for x in by[s][rnd-start:rnd]),
        reverse=True,
    )[:count])


def race(by, rnd, start, protected=()):
    """Freeze eligibility from previous rounds only, independent of visit order.

    Retain at least half the field per elimination. Include an optimistic
    estimate for variable or still improving designs. Final panels still
    cover every design, including those with no extra search allocation.
    """
    from math import ceil, sqrt

    eligible = [s for s, history in by.items() if len(history) >= rnd]
    if not start or rnd < start:
        return set(eligible)

    def potential(s):
        recent = by[s][max(0, rnd - start):rnd]
        rates = [r["rate"] for r in recent]
        center = median(rates)
        spread = median(abs(v - center) for v in rates)
        return center * (1 + max(0, recent[-1]["gain"])) + spread

    keep = max(ceil(sqrt(len(by))), (len(eligible) + 1) // 2)
    return set(sorted(
        eligible, key=lambda s: (s in protected, potential(s)), reverse=True
    )[:keep])


def tail_progress(series, planned, patience, epsilon):
    """Require paired promotion and sustained throughput over completed tranches."""
    recent = series[-patience:]
    if not any(row.get("advance") and row["increment"] >= epsilon
               for rec in recent for row in rec["rows"]):
        return False
    # The first extension can establish its own baseline for very short plans.
    # A single lucky block or a noisy incumbent cannot keep renewing a tranche.
    extra = len(series) - planned
    if extra < patience or extra % patience:
        return True
    previous = [median(x["rate"] for x in series[end-patience:end])
                for end in range(planned, len(series), patience) if end >= patience]
    if not previous:
        return True
    current = median(x["rate"] for x in recent)
    return current > max(previous) * (1 + epsilon)


def plateau(series, patience, epsilon, tolerance):
    """Retire a protected leader only on sustained, measured near-saturation.

    A model floor is advisory and can be wrong. Require two windows with
    no paired improvement, plus low spread and low measured headroom in
    every recent window. An optimistic model or missing data keeps racing.
    """
    if len(series) < 2 * patience:
        return False
    recent = series[-2 * patience:]
    if any(r["gain"] >= epsilon or any(x.get("advance") for x in r["rows"])
           for r in recent):
        return False
    # Keep the scope attached to the actual advance. A proxy or an absent
    # receipt may guide proposals, but cannot retire a protected leader.
    advance = next(((r, x) for r in reversed(series) for x in reversed(r["rows"])
                    if x.get("advance")), None)
    if advance is None:
        return False
    source, parent = advance
    if not trusted(parent) or any(
        r.get("stats", {}).get("model_scope", {}).get("shared_simd_proxy") is not False
        for r in (source, *recent)
    ):
        return False
    target = parent.get("model_assessment", {}).get("model_floor")
    if not target or not isfinite(target) or target <= 0:
        return False
    for r in recent[-patience:]:
        if r.get("incumbent") != parent["id"] or not r.get("incumbent_confirm"):
            return False
        samples = [x.get("p50") for x in r["incumbent_confirm"]]
        if any(not v or not isfinite(v) or v <= 0 for v in samples):
            return False
        center = median(samples)
        spread = median(abs(x - center) for x in samples)
        if not target <= center or (center + spread) / target - 1 > tolerance:
            return False
    return True


def budget_elapsed(cfg, job):
    """Only charge completed feedback work under the feedback policy."""
    total = job["elapsed"]
    if cfg.get("time_scope") != "feedback":
        return total
    start = job.get("feedback_start", total)
    require(0 <= start <= total, "invalid feedback clock")
    return total - start


def schedule(cfg, keys, records, elapsed):
    hist = {s: [] for s in keys}
    by = {s: [] for s in keys}
    fast = cfg["max_fast"]
    seeds = cfg.get("periodic_seeds", 0)
    pending = dict.fromkeys(keys)
    for rec in records:
        hist[rec["symbol"]].extend(rec["rows"])
        if seeds and rec["round"] == 0:
            del pending[rec["symbol"]]
        else:
            by[rec["symbol"]].append(rec)
        fast -= rec["stats"]["fast"]
    remaining = cfg["max_gpu"] - sum(map(len, hist.values()))
    if seeds and pending:
        # Equal initial access. These receipts enter lineage and total cost,
        # but do not count towards race, convergence or tranche depth.
        s = next(iter(pending))
        if min(remaining, fast) < len(pending):
            return None, "budget"
        quota = min(seeds, min(remaining, fast) // len(pending))
        effort = min(fast // len(pending), cfg.get("first_round_fast") or fast)
        return (s, [], 0, min(quota, effort), effort), None
    steps = cfg["batches"]
    # One new layer is sufficient per call: only previously measured
    # designs may continue. The caller checkpoints each actual measurement.
    end = len(steps)
    if cfg.get("adaptive_tail"):
        end = max(end, 1 + max(map(len, by.values())))
    if cfg.get("max_rounds"):
        end = min(end, cfg["max_rounds"] - int(bool(seeds)))
    for rnd in range(end):
        cap = steps[min(rnd, len(steps) - 1)]
        active = {}
        start = 0 if cfg.get("equal_budget") else cfg.get("race_after", 0)
        # Guarantee depth only inside the predeclared tranches. Adaptive
        # extensions always require new paired progress, including for leaders.
        count = cfg.get("protected_leaders", 0) if rnd < len(steps) else 0
        protected = leaders(by, rnd, start, count)
        eligible = race(by, rnd, start, protected)
        for s, series in by.items():
            if s not in eligible:
                continue
            if len(series) > rnd:
                continue
            if rnd and (
                not series[-1]["rows"]
                or s not in protected
                and len(series) >= cfg["patience"]
                and max(x["gain"] for x in series[-cfg["patience"] :])
                < cfg["search_epsilon"]
            ):
                continue
            if (s in protected and cfg.get("plateau_tolerance")
                    and plateau(series, cfg["patience"], cfg["search_epsilon"],
                                cfg["plateau_tolerance"])):
                continue
            if rnd >= len(steps):
                # Only repeat the last tranche on evidence of sustained
                # paired progress. A noisy best screen alone cannot extend it.
                if not tail_progress(series, len(steps), cfg["patience"], cfg["search_epsilon"]):
                    continue
            last = series[-1] if series else {}
            active[s] = dict(
                rate=last.get("rate", 0), gain=last.get("gain", 0), trials=len(hist[s])
            )
        if not active:
            continue
        if (rnd or seeds) and elapsed >= cfg["max_seconds"]:
            return None, "time"
        if min(fast, remaining) <= 0:
            return None, "budget"
        # Recompute after every design, leaving fair room for the others.
        quotas = allocate(
            active,
            min(
                fast,
                remaining,
                cap * len(active)
                if not rnd or cfg.get("equal_budget", False)
                else max(len(active), round(0.75 * cap * len(active))),
            ),
            cap,
        )
        s = max(active, key=lambda k: quotas[k])
        if rnd and len(active) > 1 and remaining < len(active):
            s = max(active, key=lambda k: (active[k]["rate"], active[k]["gain"]))
            quotas[s] = 1
        fast_limit = fast // len(active) or 1
        if not rnd and cfg.get("first_round_fast"):
            fast_limit = min(fast_limit, cfg["first_round_fast"])
        elif rnd and cfg.get("round_fast_cap"):
            fast_limit = min(fast_limit, cfg["round_fast_cap"])
        return (s, hist[s], rnd + int(bool(seeds)), quotas[s], fast_limit), None
    return None, "converged" if any(
        len(v) < min(len(cfg["batches"]), end) for v in by.values()
    ) else "rounds"


def optimize(cfg, keys, records, elapsed, run_round, checkpoint):
    """Run feedback rounds, persisting a complete round before it becomes history.

    The client owns storage, device leases and any speculative CPU preparation.
    Only the task issued here may consume device budget. The elapsed callback
    returns the charged search time, including any completed pre-restart work.
    """
    while True:
        task, stop = schedule(cfg, keys, records, elapsed())
        if task is None:
            return stop
        execute_task(task, records, run_round, checkpoint)


def execute_task(task, records, run_round, checkpoint):
    """Apply common admission and checkpoint rules to a scheduled task."""
    symbol, _, rnd, n, fast = task
    start = monotonic()
    result = run_round(task)
    require(result["symbol"] == symbol and result["round"] == rnd,
            "measured a different online task")
    require(len(result["rows"]) <= n and 0 <= result["stats"]["fast"] <= fast,
            "online round over budget")
    result["sequence"] = len(records)
    checkpoint(f"round-{len(records):05}.json", result, start)
    records.append(result)


@dataclass(frozen=True)
class Evaluator:
    """Operator adapter. Build may run concurrently, verification and sampling cannot.

    build(rows) yields one completion per input in order, filling plain_sha256.
    validate(row) must fail closed on any missing binary or correctness evidence.
    measure returns one list of paired, lower-is-better p50 samples per input.
    rate maps a period to comparable throughput. admissible checks the measured
    operating point before using a candidate as a provisional feedback parent.
    """

    build: Callable[[list], Iterable]
    validate: Callable[[dict], None]
    measure: Callable[[list, int, int, int], list]
    rate: Callable[[dict, float], float]
    admissible: Callable[[list, list], bool]


def cycles(batch):
    return median(x["p50"] for x in batch)


def advances(rows, incumbent, epsilon, admissible):
    """Provisional parent, compared on the exact same confirmation blocks."""
    checked = [
        (
            x,
            median(
                a["p50"] / b["p50"]
                for a, b in zip(incumbent, x["confirm"], strict=True)
            )
            - 1,
        )
        for x in rows
        if x["confirmed"]
    ]
    leader = max(
        ((x, d) for x, d in checked if x["gain"] > 0 and d > epsilon
         and admissible(incumbent, x["confirm"])),
        key=lambda pair: pair[1],
        default=(None, None),
    )[0]
    for x, d in checked:
        yield x, d, x is leader


def rechecks(candidates, samples, cfg, rnd):
    """Avoid censoring descendants on two short blocks. Final panels stay separate."""
    first = int(bool(cfg.get("periodic_seeds")))
    if rnd < first or (rnd > first and cfg.get("recheck_after_first", False)):
        return list(range(1, len(candidates)))
    screen = sorted(range(1, len(candidates)), key=lambda j: cycles(samples[j]))
    # Reserve confirmation for high variance trials and repeat the incumbent.
    keep = screen[: max(cfg["top"], (len(screen) + 3) // 4)]
    if screen:
        noisy = max(
            screen,
            key=lambda j: (
                max(x["p50"] for x in samples[j]) / min(x["p50"] for x in samples[j])
            ),
        )
        if noisy not in keep:
            keep.append(noisy)
    for j, x in enumerate(candidates[1:], 1):
        if x["origin"] == "reference" and j not in keep:
            keep.append(j)
    return keep


def evaluate(space, history, n, rnd, fast, evaluator: Evaluator, seed, prepared=None):
    cfg = space.cfg
    start = monotonic()
    if prepared is None:
        new, stats = space.generate(history, rnd, n, seed, fast)
        effort = 0
    else:
        require((not rnd and not history) or (rnd and (history or cfg.get("periodic_seeds")) and cfg.get("round_prefetch_workers")),
                "prefetch outside enabled sweep")
        new, stats, effort = prepared
    require(len(new) <= n and 0 <= stats["fast"] <= fast, "proposal over budget")
    parent = space.base
    known = {x["plain_sha256"] for x in [parent, *history]}
    unique = []
    for x, _ in zip(
        new, evaluator.build(new), strict=True
    ):
        if x["plain_sha256"] not in known:
            known.add(x["plain_sha256"])
            evaluator.validate(x)
            unique.append(x)
    stats["binary_duplicates"] = len(new) - len(unique)
    measured = {x["id"] for x in unique}
    if "periodic" in stats:
        stats["periodic"]["measured"] = [x["id"] for x in unique]
    for group in stats.get("cuts", []) + stats.get("positions", []):
        for trial in group["attempts"]:
            if trial["status"] == "selected":
                trial["status"] = (
                    "measured" if trial["id"] in measured else "binary_duplicate"
                )
    candidates = [parent, *unique]
    samples = evaluator.measure(candidates, seed, cfg["screen"], 2)
    incumbent = next((x for x in reversed(history) if x.get("advance")), parent)
    keep = rechecks(candidates, samples, cfg, rnd)
    confirm_rows = [parent, incumbent] + [candidates[j] for j in keep]
    # Freeze the full block count before measuring. An even number pairs
    # each launch permutation with its reverse, including the last one.
    extra = evaluator.measure(confirm_rows, seed + 17003, cfg["confirm"],
                              cfg.get("confirmation_blocks", 3))
    second = dict(zip(keep, extra[2:]))
    for j, x in enumerate(candidates[1:], 1):
        c = cycles(second.get(j, samples[j]))
        ref = cycles(extra[0] if j in keep else samples[0])
        x.update(
            screen=samples[j],
            confirm=second.get(j),
            confirmed=j in keep,
            cycles=c,
            gain=ref / c - 1,
            ratios=[
                a["p50"] / b["p50"]
                for a, b in zip(
                    extra[0] if j in keep else samples[0],
                    second.get(j, samples[j]),
                    strict=True,
                )
            ],
            rate=evaluator.rate(x, c),
            round=rnd,
            cost=(monotonic() - start + effort) / max(1, len(unique)),
        )
    for x, increment, advance in advances(unique, extra[1], cfg["parent_epsilon"], evaluator.admissible):
        x.update(increment=increment, advance=advance)
    best = min([cycles(extra[0]), cycles(extra[1]), *map(cycles, extra[2:])])
    gain = min(cycles(extra[0]), cycles(extra[1])) / best - 1
    return dict(
        symbol=space.symbol,
        round=rnd,
        stats=stats,
        rows=unique,
        base=parent,
        asm_screen=samples[0],
        asm_confirm=extra[0],
        incumbent=incumbent["id"],
        incumbent_confirm=extra[1],
        gain=gain,
        rate=evaluator.rate(parent, best),
        quality=quality(history + unique),
        elapsed=monotonic() - start,
    )


def nominees(hist, cfg):
    measured = [x for x in hist if x["confirmed"]]
    if "strategy" not in cfg:
        return sorted(measured, key=lambda x: x["cycles"])[: cfg["top"]]
    reference = [x for x in measured if x["origin"] == "reference"]
    pool = [x for x in measured if x not in reference]
    ranked = finalists(pool, cfg["top"])
    if not cfg.get("panel_diversity") or len(pool) <= cfg["top"]:
        return reference + ranked
    # An unusually slow paired baseline can distort gain across rounds.
    # Independent panels decide between relative, absolute and incumbent leaders.
    latest = next((x for x in reversed(pool) if x.get("advance")), None)
    picks = [ranked[0], min(pool, key=absolute_priority), latest, *ranked]
    distinct = {x["id"]: x for x in picks if x is not None}
    return reference + list(distinct.values())[:cfg["top"]]


def freeze_panel(cfg, pilot):
    if "strategy" not in cfg:
        return cfg
    require(
        len(pilot) == 2 and all(len(v) == cfg["pilot_blocks"] for v in pilot),
        "incomplete pilot",
    )
    ratios = [a["p50"] / b["p50"] for a, b in zip(*pilot, strict=True)]
    blocks = panel_size(ratios, cfg["blocks"], cfg["max_blocks"], cfg["resolution"])
    return dict(cfg, blocks=blocks, policy=dict(cfg["policy"], confirm_pairs=blocks))
