"""Repeat stream captures independently and reject outliers within each matched series."""
import argparse
import json
import math
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

if __package__:
    from .probe import DS, MIXED, PATTERNS, WAVES, WMMA, compile_bench, measure
else:
    from probe import DS, MIXED, PATTERNS, WAVES, WMMA, compile_bench, measure


def slope(rows, field="shader_ticks"):
    n = max(map(int, rows))
    return (rows[str(n)][field] - rows["16"][field]) / (n - 16)


def check_run(sample):
    waves, rows = sample["waves_per_tg"], sample["rows"]
    mov = rows["v_mov_b32_e32"]
    slots = (waves + 3) // 4
    if (mov["64"]["tail_gap"] != 1 or (slots == 1 and abs(slope(mov) - 1) > .1)
            or abs(slope(mov, "tg_max_ticks") / slots - 1) > .25):
        raise ValueError("v_mov clock control failed")
    for op in WMMA:
        short = (rows[op]["3"]["shader_ticks"] - rows[op]["1"]["shader_ticks"]) / 2
        if abs(short - slope(rows[op])) > .1 * short:
            raise ValueError(f"{op} short/long shader slopes disagree")
    for op, series in rows.items():
        if op in MIXED:
            continue
        period = slope(series)
        if period <= 0 or slope(series, "tg_max_ticks") <= 0:
            raise ValueError(f"{op} non-positive shader slope")
        if waves == 4 and op in DS:
            tail = series[str(max(map(int, series)))]["tail_gap"]
            if abs(period - tail) > max(.5, period * .1):
                raise ValueError(f"{op} ATT/shader slopes disagree")


def metrics(rows):
    # Compare the same instruction index across runs. Never reject long gaps
    # by comparing them with neighbouring instructions in the same burst.
    if "16" in rows:
        for field in ("shader_ticks", "tg_max_ticks"):
            yield field + "_slope", slope(rows, field), .5
    for n, row in rows.items():
        for field, value in row.items():
            if isinstance(value, list):
                for i, x in enumerate(value):
                    yield f"{n}.{field}[{i}]", x, max(8, 2 * row["tail_gap"])
            else:
                yield f"{n}.{field}", value, .5 if field == "tail_gap" else 4


def select(series, minimum):
    """Select a real paired sequence nearest the consensus, or request another run."""
    rejected, scores = {}, dict.fromkeys(series, 0.)
    for column in zip(*(metrics(rows) for rows in series.values()), strict=True):
        name = column[0][0]
        floor = median(f for _, _, f in column)
        values = [v for _, v, _ in column]
        center = median(values)
        mad = median(abs(v - center) for v in values)
        limit = max(floor, .1 * center, 3 * 1.4826 * mad)
        if name.endswith("_slope") and mad > max(floor, .1 * center):
            return None
        for run, value in zip(series, values):
            error = abs(value - center)
            if not math.isfinite(value) or error > limit:
                rejected.setdefault(run, f"{name}={value:g}, median={center:g}, limit={limit:g}")
            scores[run] += error / limit
    valid = series.keys() - rejected.keys()
    if len(valid) < minimum or 2 * len(valid) <= len(series):
        return None
    chosen = min(valid, key=lambda r: (scores[r], r))
    return series[chosen], dict(selected=chosen, accepted=len(valid), rejected=rejected)


def aggregate(collect, minimum=3, attempts=9):
    runs, failed = {}, {}
    for i in range(1, attempts + 1):
        try:
            sample = collect(i)
            check_run(sample)
        except (ValueError, subprocess.CalledProcessError) as exc:
            failed[i] = str(exc)
            continue
        runs[i] = sample["rows"]
        if len(runs) < minimum:
            continue
        rows, audit, pending = {}, {}, []
        for op in sample["rows"]:
            result = select({j: run[op] for j, run in runs.items()}, minimum)
            if result is None:
                pending.append(op)
            else:
                rows[op], audit[op] = result
        if not pending:
            return dict(sample, rows=rows, quality=dict(attempts=i, failed=failed, series=audit))
    reason = pending if len(runs) >= minimum else "too few valid captures"
    raise ValueError(f"no reproducible calibration after {attempts} attempts: {reason}, {failed}")


def calibrate(root, waves):
    root.mkdir()
    compile_bench(root, waves)

    def collect(i):
        path = root / f"run-{i}"
        path.mkdir()
        print(f"gpu_sim_prob streams {waves} waves/TG, run {i}", file=sys.stderr, flush=True)
        result = measure(path, root/"bench", waves)
        (path/"sample.json").write_text(json.dumps(result, indent=2))
        return result

    sample = aggregate(collect)
    rows = sample["rows"]
    # Ratios use the same fixed panel, address geometry and sequence lengths.
    sample["conflict_ratios"] = {
        op: {p: slope(rows[f"{op}_{p}"], "tg_max_ticks") / slope(rows[f"{op}_control"], "tg_max_ticks")
             for p in PATTERNS if p != "control"} for op in DS}
    sample["conflict_ratios"]["fma"] = slope(rows["fma_same_bank"], "tg_max_ticks") / slope(rows["fma_spread"], "tg_max_ticks")
    return sample


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, help="retain independent runs under a new directory")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        root = args.out.resolve() if args.out else Path(tmp)
        if args.out:
            root.mkdir(parents=True)
        samples = {str(w): calibrate(root / str(w), w) for w in WAVES}
        # Preserve the existing samples.rows path for four-wave readers.
        main_sample = samples.pop("4")
        print(json.dumps(dict(main_sample, other_waves=samples), allow_nan=False))


if __name__ == "__main__":
    main()
