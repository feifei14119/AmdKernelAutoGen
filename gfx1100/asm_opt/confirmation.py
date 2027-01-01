"""Independent, balanced confirmation for a frozen panel of verified candidates.

A clock supplies one p50 sample at a time. Its adapter chooses which timing
envelope exception, if any, permits retrying an entire independent block.
The working-point protocol owns validity checks for secondary measurements.
"""

import gzip
from contextlib import ExitStack
from random import Random

from .core import require
from .micro.feedback import paired
from .online import cycles, nominees, freeze_panel


def measure(clock, rows, seed, reps, blocks, folder=None, *, invalid_window=()):
    # Independently randomize data, launch order and ring offset. Reverse each
    # shuffled permutation in alternating blocks to balance the paired order.
    rng = Random(seed)
    data = Random(seed ^ 0x4728)
    addr = Random(seed ^ 0x9861)
    samples = [[] for r in rows]
    order = list(range(len(rows)))
    seeds = [data.randrange(1, 2**30) | 1 for _ in range(blocks)]
    prepare = getattr(clock, "plan_next_input", None)
    for block in range(blocks):
        if block % 2:
            order.reverse()
        else:
            rng.shuffle(order)
        value = seeds[block]
        if prepare is not None:
            prepare(seeds[block + 1] if block + 1 < blocks else None)
        offset = addr.randrange(1, 2**24)
        discarded = []
        for attempt in range(3):
            batch = {}
            try:
                for pos, j in enumerate(order):
                    with ExitStack() as stack:
                        raw = None
                        if folder:
                            raw = stack.enter_context(
                                gzip.open(
                                    folder / f"{block}-{j}.csv.gz",
                                    "wt",
                                    compresslevel=1,
                                )
                            )
                        batch[j] = dict(
                            clock.sample(rows[j], reps, value, offset, raw),
                            position=pos,
                        )
            except invalid_window as exc:
                if attempt == 2:
                    raise
                discarded.append(dict(index=j, elapsed=exc.args[0]))
                continue
            for j, sample in batch.items():
                samples[j].append(dict(sample, discarded=discarded))
            break
    return samples


def decide(rows, samples, cfg, workpoint):
    policy = cfg["policy"]

    def compare(a, b):
        result = paired(*[[x["p50"] for x in samples[j]] for j in (a, b)], policy)
        return workpoint.corroborate(result, samples[a], samples[b], policy)

    aa = compare(0, 1)
    stable = workpoint.aa_ok(aa)
    decisions = []
    for j in range(2, len(rows)):
        d = compare(0, j)
        decision = dict(id=rows[j]["id"], comparison=d)
        if j > 2 and rows[2].get("origin") == "reference":
            decision["vs_reference"] = compare(2, j)
        decisions.append(decision)
    return aa, decisions, stable


def panels(base, hist, cfg, out, sample_rows, validate, workpoint):
    leaders = nominees(hist, cfg)
    pilot = sample_rows(
        [base, base],
        cfg["seed"] + 400000003,
        cfg["final_reps"],
        cfg["pilot_blocks"],
    )
    cfg = freeze_panel(cfg, pilot)
    rows = [base, base, *leaders]
    for x in [base, *leaders]:
        validate(x)
    panels = []
    for i in range(2):
        trace = out / f"panel{i}"
        trace.mkdir()
        sample = sample_rows(
            rows,
            cfg["seed"] + 500000003 + i,
            cfg["final_reps"],
            cfg["blocks"],
            trace,
        )
        aa, decisions, stable = decide(rows, sample, cfg, workpoint)
        panels.append(dict(samples=sample, aa=aa, trials=decisions, stable=stable))
    return rows, panels, pilot


def select(rows, panels, workpoint):
    require(len(panels) == 2 and len(rows) >= 2 and rows[0]["id"] == rows[1]["id"],
            "independent panels with baseline controls required")
    approved = [0]
    for j in range(2, len(rows)):
        if all(
            p["stable"]
            and workpoint.win(p["trials"][j - 2]["comparison"])
            and workpoint.win(p["trials"][j - 2].get("vs_reference", {"verdict": "WIN"}))
            for p in panels
        ):
            if workpoint.comparable(*(p["samples"][j] for p in panels)):
                approved.append(j)

    def value(j):
        return cycles([s for p in panels for s in p["samples"][j]])

    winner = min(approved, key=value)
    return winner, value(winner), value(0)
