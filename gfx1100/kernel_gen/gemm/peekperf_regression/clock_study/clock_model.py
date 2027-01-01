"""Replay hardware clock evidence; no conversion of individual ATT timestamps."""

import argparse
import itertools
import json
import lzma
from pathlib import Path
from statistics import median

from .clock_probe import FIXTURE, FP, SOURCE, cases, instrument, lds_cases, sha
from hw_prob.wmma_issue.wmma_issue.selfstudy.throughput import predict


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def delta(b, a):
    return (b - a) & 0xFFFFF


def decode(path, kind, n, valu):
    obj = json.loads(path.read_text())
    wave = obj["wave"]
    require(
        obj["num_stitched"] == obj["num_insts"] == len(wave["instructions"])
        and wave["cu"] == 1
        and wave["simd"] == 0,
        "incomplete ATT",
    )
    code = json.loads((path.parent / "code.json").read_text())["code"]
    ops = {r[2]: r[0] for r in code}
    events = [(ops[line], t + s) for t, _, s, _, line in wave["instructions"]]
    markers = [(op.split()[1], t) for op, t in events if op.startswith("s_getreg_b32")]
    gemm = kind in ("gemm", "light")
    count = (n // 4 if gemm else 5) if kind != "light" and not kind.startswith("lds_") else 0
    require([reg for reg, t in markers] == ["s34,"] + ["s39,"] * count + ["s40,"], "clock markers")
    times = [t for reg, t in markers]
    require(all(a < b for a, b in itertools.pairwise(times)), "marker order")
    body = [(op, t) for op, t in events if times[0] < t < times[-1]]
    matrix = [(op, t) for op, t in body if op.startswith("v_wmma_")]
    if kind.startswith("lds_"):
        from hw_prob.wmma_issue.wmma_issue.selfstudy.wmma_lds import body as lds_body
        from hw_prob.wmma_issue.wmma_issue.selfstudy.wmma_lds import patterns

        order = dict(patterns())[kind[4:]]
        expected = [s.replace("s33,", "s30,") for s in lds_body(order)]
        seq = [
            op for op, t in body if op.startswith(("ds_", "v_wmma_", "s_waitcnt", "s_mov_b32 s30,"))
        ]
        require(seq == expected * n, "LDS window mismatch")
        entries = [t for op, t in body if op == "s_mov_b32 s30, 1"]
        require(
            len(entries) == n and all(a < b for a, b in itertools.pairwise(entries)),
            "iteration markers",
        )
        return {"se": obj["name"], "markers": times, "iterations": entries, "sha256": sha(path)}
    if gemm:
        require(
            len(matrix) == 18 * n and all(op.startswith("v_" + FP + " ") for op, t in matrix),
            "wrong GEMM",
        )
    elif kind == "mov":
        require(
            sum(op.startswith("v_mov_") for op, t in body) == 5 * n and not matrix, "wrong control"
        )
    else:
        require(
            len(matrix) == 5 * n
            and all(
                op.startswith("v_" + kind.split("__")[0] + " ")
                and op.endswith(", 0") == kind.endswith("__c0")
                for op, t in matrix
            ),
            "wrong WMMA",
        )
        require(sum(op.startswith("v_add_f32") for op, t in body) == 5 * n * valu, "wrong mix")
    return {
        "se": obj["name"],
        "markers": times,
        "wmma": [t for op, t in matrix],
        "sha256": sha(path),
    }


def read_frames(path, count):
    frames = [json.loads(line) for line in path.read_text().splitlines() if line.startswith("{")]
    require(len(frames) == count, "dispatch count")
    for f in frames:
        require(
            f["khz"] == 100000 and f["us"] > 0 and len(f["waves"]) == 192,
            "launch shape or realtime clock",
        )
        for r in f["waves"]:
            require(
                len(r) == 12 and all(type(x) == int and 0 <= x < 2**32 for x in r), "clock buffer"
            )
            # Drop the data-dependent drain value; keep both 64-bit REALTIME samples.
            r[9] = 0
    return frames


def collect(root, lds=False):
    require(sha(FIXTURE) == SOURCE and sha(root / "kernel.co") == BASE, "wrong parent")
    rows = {}
    for kind, n, v in lds_cases() if lds else cases():
        d = root / f"{kind}-{v}-{n}"
        require(
            (d / "kernel.s").read_text() == instrument(FIXTURE.read_text(), kind, n, v),
            "source drift",
        )
        co = sha(d / "kernel.co")
        item = {
            "co": co,
            "source": sha(d / "kernel.s"),
            "plain": read_frames(d / "plain", 10),
            "captures": [],
        }
        for i in range(3):
            a = d / f"att{i}"
            require(
                len(list(a.glob("ui_output_agent_*_dispatch_5"))) == 1
                and len(list(a.glob("ui_output_agent_*_dispatch_*"))) == 1,
                "expected timed dispatch 5",
            )
            require(co in {sha(p) for p in a.rglob("*.out")}, "wrong capture CO")
            traces = [decode(p, kind, n, v) for p in sorted(a.rglob("se*_wv*.json"))]
            require([t["se"] for t in traces] == [f"SE{j}" for j in range(6)], "SE coverage")
            item["captures"].append({"timers": read_frames(a / "timers", 1)[0], "traces": traces})
        if lds:
            # No inner SGPR stamps in this suite.
            for f in [*item["plain"], *(c["timers"] for c in item["captures"])]:
                for r in f["waves"]:
                    r[3:8] = [0] * 5
        rows[d.name] = item
    return {
        "schema": "gfx1100-lds-clock/1" if lds else "gfx1100-same-dispatch/1",
        "fixture": SOURCE,
        "parent": BASE,
        "host": sha(root / "host"),
        "rows": rows,
    }


def stats(frames, kind):
    rows = [r for f in frames for r in f["waves"]]
    require(
        frames and all(len(f["waves"]) == 192 and f["khz"] == 100000 for f in frames), "bad capture"
    )
    total = [delta(r[8], r[2]) for r in rows]
    real = [((r[11] << 32) + r[10] - (r[1] << 32) - r[0]) % (1 << 64) for r in rows]
    require(
        min(total) > 0 and max(total) < 2**19 and min(real) > 0 and max(real) < 10000,
        "bad duration",
    )
    out = {"sclk": median(total), "realtime_us": median(real) / 100}
    if kind != "light":
        out["period"] = [median(delta(r[j + 1], r[j]) for r in rows) for j in range(3, 7)]
    return out


def summarize(item, kind, n):
    require(len(item["plain"]) == 10 and len(item["captures"]) == 3, "missing repeats")
    # Host runs 512 launches per event. Only the final dispatch is copied out.
    warm = item["plain"][3:]
    out = stats(warm, kind)
    out["event_us"] = median(f["us"] for f in warm)
    samples = []
    for capture in item["captures"]:
        c = stats([capture["timers"]], kind)
        traces = capture["traces"]
        require([t["se"] for t in traces] == [f"SE{i}" for i in range(6)], "incomplete sample")
        for trace in traces:
            marks = trace["markers"]
            count = {"light": 0, "gemm": n // 4}.get(kind, 5)
            require(
                len(marks) == count + 2 and all(a < b for a, b in itertools.pairwise(marks)),
                "bad clock markers",
            )
            require(
                len(trace["wmma"])
                == (0 if kind == "mov" else n * (18 if kind in ("light", "gemm") else 5)),
                "wrong WMMA count",
            )
        c["att"] = median(t["markers"][-1] - t["markers"][0] for t in traces)
        if kind != "light":
            c["att_period"] = [
                median(t["markers"][j + 1] - t["markers"][j] for t in traces) for j in range(-6, -2)
            ]
        if kind in ("gemm", "light"):
            c["first_wmma_gap"] = median(
                t["wmma"][18 * (i + 1)] - t["wmma"][18 * i] for t in traces for i in range(4, n - 5)
            )
        elif kind != "mov":
            c["tail"] = median(
                t["wmma"][j + 1] - t["wmma"][j] for t in traces for j in range(-7, -1)
            )
        samples.append(c)
    out["traces"] = samples
    return out


BASE = "c60d530468080925ea36a61d5ab300db7467a580968e0f9af26feef840a39b88"

EVIDENCE = Path(__file__).parent / "results" / "clock_evidence_v1.json.xz"
EVIDENCE_SHA = "0f28d0797dedb612cecab027be7a62402920547a39e93a2c0e1bdd43ccf2b674"


def replay(file=EVIDENCE):
    if file.resolve() == EVIDENCE.resolve():
        require(sha(file) == EVIDENCE_SHA, "archived clock measurements changed")
    if file.resolve() == LDS_EVIDENCE.resolve():
        require(sha(file) == LDS_EVIDENCE_SHA, "archived LDS measurements changed")
    with lzma.open(file) as f:
        return json.load(f)


def observations(raw):
    require(
        raw["schema"] == "gfx1100-same-dispatch/1"
        and raw["fixture"] == SOURCE
        and raw["parent"] == BASE,
        "wrong fixture",
    )
    data = {}
    for k, n, v in cases():
        item = raw["rows"][f"{k}-{v}-{n}"]
        data.setdefault((k, v), {})[n] = summarize(item, k, n)
    return data


def calibrate(group):
    # Two lengths identify the cost, the middle length is never used for fitting.
    def measure(s):
        return median(s["period"])

    lo, mid, hi = [group[n] for n in (16, 32, 64)]
    slope = (measure(hi) - measure(lo)) / 48
    require(slope > 0 and slope.is_integer(), "non-integral or unstable sclk service")
    require(measure(mid) == measure(lo) + 16 * slope, "32-group holdout failed")
    for s in group.values():
        require(
            all(measure(c) == measure(s) for c in s["traces"]), "tracing perturbed steady clock"
        )
    require((hi["sclk"] - lo["sclk"]) / 240 == slope, "endpoints disagree with inner markers")
    return int(slope)


def derive(raw):
    data = observations(raw)
    matrix = {}
    for (k, v), group in data.items():
        if k in ("gemm", "light"):
            continue
        service = calibrate(group)
        if k == "mov":
            require(service == 1, "v_mov control failed")
            continue
        att = predict(k, v)
        require(
            all(t["tail"] == att for s in group.values() for t in s["traces"]),
            "ATT tail mismatch " + k,
        )
        if v == 0:
            matrix[k] = {"shader_cycles": service, "att_ticks": att}
    # Fit the extra VALU and transition costs on counts 1 and 2 only.
    bare = matrix[FP]["shader_cycles"]
    first = calibrate(data[FP, 1])
    rate = calibrate(data[FP, 2]) - first
    overhead = first - bare - rate
    require(
        rate > 0
        and overhead >= 0
        and all(bare + rate * v + overhead == calibrate(data[FP, v]) for v in (3, 4, 8)),
        "mixed service holdout failed",
    )
    # Same code and problem, second variant does not timestamp inside the loop.
    light = data["light", 0]
    clocked = data["gemm", 0]
    cycles = (light[52]["sclk"] - light[20]["sclk"]) / 32
    middle_error = light[36]["sclk"] - light[20]["sclk"] - 16 * cycles
    period = median(clocked[20]["period"][1:]) / 4
    require(
        abs(middle_error) < cycles and abs(period - cycles) < 0.02 * cycles,
        "GEMM marker cross-check failed",
    )
    for n in (20, 36, 52):
        require(abs(clocked[n]["sclk"] / light[n]["sclk"] - 1) < 0.02, "intrusive quad markers")
        for case in (light[n], clocked[n]):
            require(
                all(abs(t["sclk"] / case["sclk"] - 1) < 0.02 for t in case["traces"]),
                "tracing changed GEMM cycles",
            )
    return {
        "schema": "gfx1100-wmma-clock/1",
        "wave_size": 32,
        "grid": 48,
        "threads": 128,
        "lds_bytes": 49152,
        "matrix": matrix,
        "mixed": {
            "op": FP,
            "valu": "v_add_f32",
            "service": rate,
            "transition": overhead,
            "counts": [1, 2, 3, 4, 8],
        },
        "gemm": {
            "kernel": "prefix6",
            "shader_cycles_per_tile": period,
            "endpoint_slope": cycles,
            "middle_error_sclk": middle_error,
            "compute_floor": bare * 18,
            "efficiency": bare * 18 / period,
            "marked": clocked,
            "endpoints_only": light,
        },
    }


LDS_EVIDENCE = Path(__file__).parent / "results" / "lds_clock_evidence_v1.json.xz"

LDS_EVIDENCE_SHA = "5a9a9eb4acfabc4c1d825537f66ede421d810c3b43e44e6aba22a01432bc04a7"


def lds_window(name, *, grid, threads, wave_size, lds_bytes):
    """Lookup only a named clock_probe fixture, including its loop and register layout."""
    f = Path(__file__).parent / "results" / "lds_clock_model_v1.json"
    require(
        sha(f) == "295a58a2657c1db819bf429ed1f1a34009b43fbb84dbc464c1df1f684023dea1",
        "wrong LDS calibration",
    )
    data = json.loads(f.read_text())
    require(
        (grid, threads, wave_size, lds_bytes)
        == tuple(data[k] for k in ("grid", "threads", "wave_size", "lds_bytes")),
        "unmeasured LDS launch",
    )
    w = data["windows"].get(name)
    require(w and w["identified"], "unknown or unstable LDS window")
    return w["shader_cycles"]


def derive_lds(raw):
    """Only exact physical windows, no additive latency or arbitrary extrapolation."""
    from hw_prob.wmma_issue.wmma_issue.selfstudy.wmma_lds import patterns

    require(
        raw["schema"] == "gfx1100-lds-clock/1"
        and raw["parent"] == BASE
        and raw["fixture"] == SOURCE,
        "wrong LDS fixture",
    )
    results = {}
    for name, order in patterns():
        points = {}
        batches = {}
        for n in (16, 32, 48):
            item = raw["rows"][f"lds_{name}-0-{n}"]
            require(
                len(item["plain"]) == 10 and len(item["captures"]) == 3, "incomplete LDS capture"
            )
            warm = item["plain"][3:]
            plain = stats(warm, "light")
            batches[n] = [stats([f], "light")["sclk"] for f in warm]
            samples = []
            for c in item["captures"]:
                t = stats([c["timers"]], "light")
                require(
                    [w["se"] for w in c["traces"]] == [f"SE{i}" for i in range(6)], "SE coverage"
                )
                stamps = [w["iterations"] for w in c["traces"]]
                require(
                    all(
                        len(row) == n and all(a < b for a, b in itertools.pairwise(row))
                        for row in stamps
                    ),
                    "LDS trip count",
                )
                t["att_gap"] = median(b - a for row in stamps for a, b in itertools.pairwise(row[3:]))
                t["att_span"] = median(w["markers"][1] - w["markers"][0] for w in c["traces"])
                samples.append(t)
            points[n] = dict(**plain, traces=samples)
        lo, mid, hi = [points[n]["sclk"] for n in (16, 32, 48)]
        slope = (hi - lo) / 32
        require(slope > 0, "invalid slope")
        check = abs(mid - (lo + hi) / 2) / mid
        repeats = [
            (points[48]["traces"][i]["sclk"] - points[16]["traces"][i]["sclk"]) / 32
            for i in range(3)
        ]
        plain_slopes = [(b - a) / 32 for a, b in zip(batches[16], batches[48])]
        drift = max(abs(x / slope - 1) for x in repeats + plain_slopes)
        # Keep outliers visible. Gate the lookup, not the evidence.
        results[name] = {
            "order": order,
            "shader_cycles": slope,
            "holdout_relative_error": check,
            "plain_slopes": plain_slopes,
            "traced_slopes": repeats,
            "max_relative_drift": drift,
            "identified": check <= 0.02 and drift <= 0.02,
            "points": points,
        }
    return {
        "schema": "gfx1100-lds-clock/1",
        "grid": 48,
        "threads": 128,
        "wave_size": 32,
        "lds_bytes": 49152,
        "op": FP,
        "windows": results,
    }



def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--collect", type=Path, help="archive a new clock_probe output directory")
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--lds", action="store_true")
    args = ap.parse_args()
    if args.evidence is None:
        args.evidence = LDS_EVIDENCE if args.lds else EVIDENCE
    if args.collect:
        require(not args.evidence.exists(), "refusing to overwrite evidence")
        x = collect(args.collect, args.lds)
        with args.evidence.open("xb") as f:
            f.write(lzma.compress(json.dumps(x, separators=(",", ":")).encode()))
    result = (derive_lds if args.lds else derive)(replay(args.evidence))
    result["evidence_sha256"] = sha(args.evidence)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
