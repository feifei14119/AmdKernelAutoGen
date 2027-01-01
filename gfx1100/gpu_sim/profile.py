"""Read-only adapters and calibration. Only independent hardware evidence is used."""

from .evidence import catalog
import hashlib
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GFX = ROOT.parent
PROVIDER = GFX / "hw_prob/gpu_sim_prob"
CALIBRATION = PROVIDER / "calibration"
RECORD = CALIBRATION / "rx7900xtx.json"
DEFAULT = ROOT / "profiles/rx7900xtx.json"
WMMA = "v_wmma_f32_16x16x16_f16"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save(path, data):
    with Path(path).open("x") as f:
        print(
            json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False), file=f
        )


def delta(start, end, elapsed_us):
    check(
        0 < elapsed_us < 100 and 0 <= start < 2**20 and 0 <= end < 2**20, "ambiguous shader clock"
    )
    return (end - start) % 2**20


def slope(group, op):
    waves = group["waves_per_tg"]
    rows = group["rows"][op]
    n = max(map(int, rows))
    field = "shader_ticks" if waves <= 4 else "tg_max_ticks"
    check(
        n > 16
        and group["arch"] == "gfx1100"
        and group["wave"] == 32
        and group["grid"] == 48
        and group["shader_samples_per_case"] == 48 * waves,
        "issue_trace shape",
    )
    check(len(rows[str(n)]["issue_offsets"]) == n, "issue_trace missing offsets")
    if "quality" in group:
        check(group["quality"]["series"][op]["accepted"] >= 3, "issue_trace insufficient captures")
    value = (rows[str(n)][field] - rows["16"][field]) / (n - 16)
    check(value > 0, "nonpositive issue_trace slope")
    return value


def peak(row):
    samples = row["peak_histograms"]
    check(
        len(samples) >= 5
        and all(
            sum(h.values()) == 48 and all(int(k) > 0 and v > 0 for k, v in h.items())
            for h in samples
        ),
        "lds_residency incomplete",
    )
    value = max(int(k) for h in samples for k in h)
    check(sum(h.get(str(value), 0) >= 0.9 * 48 for h in samples) >= 3, "lds_residency unstable")
    return value


def rounded(x, g):
    return ((x + g - 1) // g) * g


def residency(p, waves, vgpr, sgpr=0, lds=0, dynamic=0, grid=48, partitions=1):
    check(
        all(type(v) is int for v in (waves, vgpr, sgpr, lds, dynamic, grid, partitions))
        and 1 <= waves <= 32
        and grid >= 1
        and 1 <= vgpr <= p["vgpr_limit"]
        and 0 <= sgpr <= p["normal_sgpr_per_wave"]
        and min(lds, dynamic) >= 0
        and partitions >= 1,
        "illegal launch or register count",
    )
    used = rounded(lds + dynamic, p["lds_granule"])
    check(used <= p["lds_per_block"], "LDS exceeds TG limit")
    cost = rounded(vgpr, p["vgpr_granule_wave32"])
    n = p["simds_per_wgp"]
    limits = {
        "vgpr": n * (p["vgpr_per_simd"] // cost) // waves,
        "wave_slots": n * p["waves_per_simd"] // waves,
    }
    if used:
        limits["lds"] = partitions * ((p["lds_per_wgp"] // partitions) // used)
    capacity = min(limits.values())
    resident = min(capacity, math.ceil(grid / p["wgp"]))
    per = [0] * n
    for i in range(resident * waves):
        per[i % n] += 1
    return dict(
        lds_allocated=used,
        vgpr_allocated=cost,
        limits=limits,
        capacity=capacity,
        limiting=[k for k, v in limits.items() if v == capacity],
        waves_on_busiest_wgp=per,
        grid_batches=math.ceil(grid / (capacity * p["wgp"])) if capacity else None,
        status="resource_upper_bound" if capacity else "infeasible",
    )


def fit_lds(samples, p):
    check(
        samples["device"]["arch"] == "gfx1100" and samples["device"]["mp"] == 48,
        "lds_residency device",
    )
    rows = [
        r
        for r in samples["rows"]
        if not r["static_B"] and r["waves"] != 12 and r["bytes"] not in (24576, 25600, 25604)
    ]
    possible = []
    for cap in (65536, 131072, 196608, 262144):
        for gran in (128, 256, 512, 1024, 2048, 4096):
            for parts in (1, 2):
                q = dict(p, lds_per_wgp=cap, lds_granule=gran)
                if all(
                    residency(q, r["waves"], r["vgpr"], lds=r["bytes"], partitions=parts)[
                        "capacity"
                    ]
                    == peak(r)
                    for r in rows
                ):
                    possible.append((cap, gran, parts))
    check(len(possible) == 1 and possible[0][2] == 1, f"lds_residency ambiguous {possible}")
    return possible[0][:2]


def execution_parameters(data):
    """Infer integer issue spacing and recurrence latency from independent length sweeps."""
    check(data["iterations"] == [64, 192, 320], "execution grid")
    samples = {}
    for row in data["train"]:
        family, op, chains, n = row["pattern"].split("/")
        check(
            family == "execution" and op in ("add", "mul", "exp", "rcp") and chains in ("1", "8"),
            "holdout in calibration",
        )
        key = row["waves"], op, int(chains), int(n)
        check(key not in samples, "duplicate chain")
        a, b, c = row["points"]
        check(len(a) == len(b) == len(c) == 5, "execution capture length")
        slopes = [(z - y) / 256 for y, z in zip(a, c)]
        value = statistics.median(slopes)
        check(value > 0, "execution clock")
        mids = [
            (statistics.median(b) - statistics.median(a)) / 128,
            (statistics.median(c) - statistics.median(b)) / 128,
        ]
        samples[key] = value if max(abs(v / value - 1) for v in slopes + mids) <= 0.05 else None
    check(len(samples) == 96, "execution panel size")
    estimates = {}
    for unit, ops in [("vector", ("add", "mul")), ("trans", ("exp", "rcp"))]:
        for chains, metric in [(1, "latency"), (8, "service")]:
            slopes = []
            for op in ops:
                for waves in (1, 2, 4):
                    series = [(n, samples[waves, op, chains, n]) for n in (16, 32, 48, 64)]
                    stable = [(n, v) for n, v in series if v is not None]
                    if len(stable) < 3:
                        continue
                    x, y = zip(*stable)
                    slopes.append(statistics.linear_regression(x, y).slope)
            value = round(statistics.median(slopes))
            check(
                len(slopes) >= 5 and value > 0 and all(round(v) == value for v in slopes),
                "ambiguous " + unit + " " + metric,
            )
            estimates[unit + "_" + metric] = dict(value=value, slopes=slopes)
    return estimates


def stable_read_clock(points):
    a, b, c = points
    check(len(a) == len(b) == len(c) == 5, "VMEM repeats")
    slopes = [(z - y) / 256 for y, z in zip(a, c)]
    value = statistics.median(slopes)
    check(value > 0, "VMEM slope")
    slopes.extend(
        [
            (statistics.median(b) - statistics.median(a)) / 128,
            (statistics.median(c) - statistics.median(b)) / 128,
        ]
    )
    return value if max(abs(v / value - 1) for v in slopes) <= 0.05 else None


def overlap_parameters(data, hot):
    """Pair single ADD insertions with the corresponding read-only drains."""
    check(data["iterations"] == [64, 192, 320], "overlap grid")
    samples = {}
    for row in data["train"]:
        family, width, count, repeat, mode = row["pattern"].split("/")
        w = row["waves"]
        width, count = int(width), int(count)
        key = w, width, count, mode
        check(
            family == "overlap"
            and w in (1, 2, 4)
            and width in (4, 8, 16)
            and count in (1, 4)
            and repeat == "4"
            and (mode in ("none", "before", "after") or (mode == "inside" and count == 4))
            and key not in samples,
            "invalid overlap training row",
        )
        samples[key] = stable_read_clock(row["points"])
    check(len(samples) == 63, "overlap coverage")
    pairs = dict(forward=[], reverse=[], hidden=[])
    for (w, width, count, mode), value in samples.items():
        if mode == "none" or value is None:
            continue
        other = samples[w, width, count, "before" if mode == "inside" else "none"]
        if other is None:
            continue
        gap = (value - other) / 4
        if mode == "inside":
            # Moving ADD past the first load hides one return slot.
            gap += max(hot["minimum"], hot["spacing"] * width // 4)
        pairs[dict(before="forward", inside="reverse", after="hidden")[mode]].append(gap)
    estimates = {}
    for k, values in pairs.items():
        check(len(values) >= (6 if k == "reverse" else 12), "insufficient paired reads")
        middle = round(statistics.median(values))
        check(
            sum(abs(v - middle) <= 2 for v in values) >= len(values) * 2 / 3,
            "ambiguous read transition",
        )
        estimates[k] = middle
    check(
        estimates["hidden"] == 0 and min(estimates["forward"], estimates["reverse"]) > 0,
        "unresolved read overlap",
    )
    return dict(vector_to_read=estimates["forward"], read_to_vector=estimates["reverse"]), pairs


def hot_read_parameters(data, loop_cost):
    """Fit effective per-SIMD return costs, not cache hit latency or physical bus width."""
    check(data["iterations"] == [64, 192, 320], "VMEM grid")
    samples = {}
    for row in data["train"]:
        family, width, count, repeat, mode = row["pattern"].split("/")
        w = row["waves"]
        width, count, repeat = map(int, (width, count, repeat))
        key = w, width, count, repeat
        check(
            family == "vmem"
            and mode == "drain"
            and width in (4, 8, 16)
            and count in (1, 2, 4, 8)
            and repeat in (1, 4)
            and w in (1, 2, 4)
            and key not in samples,
            "invalid VMEM training row",
        )
        samples[key] = stable_read_clock(row["points"])
    check(len(samples) == 72, "VMEM coverage")
    fits = []
    for w in (1, 2, 4):
        for width in (4, 8, 16):
            # Each drained batch ends in one wait. Fit the long repetition only.
            rows = [
                (n * width // 4, (v - loop_cost) / 4 - 1)
                for n in (1, 2, 4, 8)
                if (v := samples[w, width, n, 4]) is not None
            ]
            if len(rows) >= 3:
                slope, intercept = statistics.linear_regression(*zip(*rows))
                fits.append(dict(waves=w, width=width, spacing=slope, base=intercept))
    # Aggregate across waves before combining widths to limit leverage from one sweep.
    vals = {}
    for field in ("spacing", "base"):
        medians = []
        for width in (4, 8, 16):
            group = [r[field] for r in fits if r["width"] == width]
            check(len(group) >= 2, "insufficient stable VMEM sweeps")
            medians.append(statistics.median(group))
        if field == "spacing":
            # The narrowest load constrains the request floor. Wide loads
            # independently estimate the transfer cost per 128-byte line.
            vals["minimum"] = round(medians.pop(0))
            check(vals["minimum"] > 0, "invalid VMEM request floor")
        value = round(statistics.median(medians))
        check(
            value > 0 and all(abs(v / value - 1) <= 0.25 for v in medians),
            "inconsistent VMEM sweeps",
        )
        vals[field] = value
    return vals, fits


def compile_profile(record):
    # Training evidence is independent of full-kernel regression archives.
    for name, sha in read(CALIBRATION / "manifest.json")["sha256"].items():
        check(
            hashlib.sha256((CALIBRATION / name).read_bytes()).hexdigest() == sha,
            "calibration input changed: " + name,
        )
    c = record["captures"]
    check(record["profile_version"] == 2 and record["base"] == "rx7900xtx-v1", "unknown snapshot")
    required = set(
        "lds hierarchy compute gl0 gl1 gl2 infinity sqc bandwidth freq power wmma_issue issue_trace lds_residency dispatch".split()
    )
    check(required <= c.keys(), f"need hw_prob {sorted(required - c.keys())}")
    p = dict(record["base_parameters"])
    p["lds_per_block"] = c["lds_residency"]["samples"]["device"]["shared_per_block"]
    p["lds_per_wgp"], p["lds_granule"] = fit_lds(c["lds_residency"]["samples"], p)
    lds = c["lds"]["samples"]
    p["barrier"] = {str(r["waves"]): r["cycles"] for r in lds["barrier"]}
    p["chase_cycles"] = dict(p["chase_cycles"], LDS=lds["lat"]["cycles"])
    p["lds_read_GBs"] = lds["chip"]["gbps"]
    p["dispatch_us"] = statistics.median(c["dispatch"]["samples"]["rows"][1]["process_medians"])
    p["clock_MHz"] = c["compute"]["samples"]["clock_MHz"]
    t = c["issue_trace"]["samples"]
    single = t["other_waves"]["1"]
    p["completion"] = {r["op"] + str(r["width_B"]): r["cycles"] for r in lds["completion"]}
    p["lds_service"] = {}
    for op in ("read", "write"):
        for width in (4, 8, 12, 16):
            k = op + str(width)
            p["lds_service"][k] = [slope(single, k), slope(t, k) / 4]
            if width in (8, 12):
                p["completion"][k] = slope(single, k + "_wait")
    clock = read(CALIBRATION / "controls.json")
    p["matrix"] = {"v_" + k: v["shader_cycles"] for k, v in clock["matrix"].items()}
    check(
        slope(single, WMMA) == p["matrix"][WMMA] and slope(single, "v_mov_b32_e32") == 1,
        "incompatible clocks",
    )
    pair = t["other_waves"]["2"]
    p["pair_service"] = {k: slope(pair, k) for k in p["lds_service"]}
    p["slot_increment"] = slope(t["other_waves"]["8"], WMMA) - 2 * p["matrix"][WMMA]
    p["fma_spread"] = slope(t, "fma_spread")
    p["fma_bank"] = slope(t, "fma_same_bank") / slope(t, "fma_spread")
    p["evidence"] = {
        k: dict(
            sha256=digest(v),
            source=v["source"],
            captured=v.get("captured_at_utc"),
            format="samples" if "samples" in v else "report",
        )
        for k, v in c.items()
    }
    p["evidence"]["shader_calibration"] = {
        "sha256": digest(clock["matrix"]),
        "source": "wmma_issue/clock_model_v1.matrix",
    }
    # Isolated mixed controls only. Exclude all prefix and held-out values.
    controls = clock["transitions"]
    # Strip measured matrix work from each independent control.
    costs = {
        key.rstrip("M"): value - key.count("M") * p["matrix"][WMMA]
        for key, value in controls.items()
    }
    transition = costs["G"] - 1
    write = (costs["WWW"] - costs["W"]) / 2
    check(
        transition >= 0 and write > 0 and costs["W"] == transition + write,
        "mixed calibration",
    )
    p["transitions"] = dict(memory=transition, write=write, vector=costs["V"] - 1)
    p["evidence"]["mixed_controls"] = dict(
        source="wmma_issue/resource_v1", sha256=digest(controls), samples=controls
    )
    loads = clock["loads"]
    p["evidence"]["global_burst"] = dict(
        source="wmma_issue/resource_v1", samples=loads, sha256=digest(loads)
    )
    train = read(CALIBRATION / "execution.json")
    timing = execution_parameters(train)
    p["evidence"]["execution"] = dict(
        sha256=digest(train), estimates=timing, source="gpu_sim_prob/calibration/execution.json"
    )
    p["assumptions"] = dict(
        publish_delay=transition,
        # Empirical onset of b128 read/store contention, not physical FIFO sizes.
        mixed_lds=dict(write_slots=4, min_requests=8, handoff_slots=1),
        # Long b128 sweeps. Empirical residuals in sclk and hot read coverage.
        lds_tail=dict(drain=16, sync=14, hot_reads=2),
        memory_queue=dict(vmcnt=32, vscnt=32, lgkmcnt=32),
        queue=8,
        frontend_bytes=16,
        fetch_line=64,
        backedge=17,
        vgpr_latency=timing["vector_latency"]["value"],
        vector_service=timing["vector_service"]["value"],
        trans_latency=timing["trans_latency"]["value"],
        trans_service=timing["trans_service"]["value"],
        scalar_latency=1,
        scalar_service=1,
        global_interval=(loads["12"] - loads["6"]) / 6 / 4,
    )
    train = read(CALIBRATION / "vmem.json")
    # Four scalar instructions including lgkmcnt(0), then a taken backedge.
    loop_cost = 4 + 1 + p["assumptions"]["backedge"]
    hot, fits = hot_read_parameters(train, loop_cost)
    p["assumptions"]["hot_read"] = hot
    p["evidence"]["hot_read"] = dict(
        source="gpu_sim_prob/calibration/vmem.json",
        sha256=digest(train),
        fits=fits,
        loop_cost=loop_cost,
    )
    overlap = read(CALIBRATION / "overlap.json")
    gaps, pairs = overlap_parameters(overlap, hot)
    hot.update(gaps)
    p["evidence"]["overlap"] = dict(
        source="gpu_sim_prob/calibration/overlap.json", sha256=digest(overlap), paired_gaps=pairs
    )
    from .traffic_model import identify_depth, identify_share, identify_roof

    depth = read(CALIBRATION / "depth.json")
    p["traffic"] = dict(read=identify_depth(depth, p))
    p["evidence"]["traffic"] = dict(depth=digest(depth))
    p["assumptions"]["memory_queue"]["vmcnt"] = max(row["spec"]["n"] for row in depth)
    share = read(CALIBRATION / "share.json")
    p["traffic"]["share"] = identify_share(share, p)
    p["evidence"]["traffic"]["share"] = digest(share)
    roof = read(CALIBRATION / "roof.json")
    p["traffic"]["share"]["GL2"] = identify_roof(roof, p)
    p["evidence"]["traffic"]["roof"] = digest(roof)
    from .traffic_model import identify_stores

    stores = read(CALIBRATION / "stores.json")
    duplex = read(CALIBRATION / "duplex.json")
    p["traffic"]["write"] = identify_stores(stores, duplex, p)
    p["evidence"]["traffic"].update(stores=digest(stores), duplex=digest(duplex))
    scheduling = read(CALIBRATION / "scheduling.json")
    check(scheduling["arch"] == "gfx1100" and scheduling["readback"] == [0, 2, 1, 0]
          and scheduling["rows"][:3] == ["vector_lds", "trans_lds", "matrix_lds"],
          "invalid scheduling calibration")
    # Remove one issue slot for the wait. Mixed packets are held out.
    p["assumptions"]["va_retire"] = dict(zip(
        ("vector", "trans", "matrix"),
        (round(v) - 1 for v in scheduling["isolated_drain_interval"]), strict=True))
    p["evidence"]["scheduling"] = digest(scheduling)
    from .placement import calibrate
    p["placement"], manifest = calibrate(PROVIDER / "regression/operand_layout")
    p["evidence"]["placement"] = digest(manifest)
    p["parameter_evidence"] = catalog()
    p["units"] = {
        "time": "sclk",
        "capacity": "bytes",
        "clock": "MHz",
        "bandwidth": "GB/s",
        "dispatch": "us",
    }
    p["snapshot_sha256"] = digest(record)
    return {"schema": "gfx1100-wave32/1", "sha256": digest(p), "device": p}


def missing(p):
    fields = {
        "lds_residency": "lds_per_wgp lds_per_block lds_granule vgpr_granule_wave32 vgpr_per_simd",
        "hierarchy": "wave wgp simds_per_wgp waves_per_simd bank_bytes lds_banks line_bytes normal_sgpr_per_wave vgpr_limit gl0_per_cu gl1_per_sa gl2_chip mall_bytes",
        "issue_trace": "pair_service slot_increment fma_bank fma_spread lds_service",
        "wmma_issue": "matrix transitions",
        "lds": "completion barrier",
        "bandwidth": "chase_cycles",
        "dispatch": "dispatch_us",
        "compute": "clock_MHz",
    }
    if "traffic" in p or "traffic" in p.get("evidence", {}):
        fields["gpu_sim_prob"] = (
            "traffic gl2_read_GBs mall_read_GBs dram_read_GBs dram_write_GBs mall_write_GBs mem_clock_MHz bus_bits"
        )
    return [
        dict(probe=k, parameter=x, reason="missing parameter")
        for k, keys in fields.items()
        for x in keys.split()
        if not p.get(x)
    ]


def load(path=DEFAULT):
    data = read(path)
    p = data["device"]
    check(
        data["schema"] == "gfx1100-wave32/1" and data["sha256"] == digest(p),
        "profile version or hash mismatch",
    )
    check(
        (p["wave"], p["wgp"], p["simds_per_wgp"]) == (32, 48, 4)
        and "gfx1100" in p["card"]
        and p["units"]["time"] == "sclk",
        "device mismatch",
    )
    gaps = missing(p)
    check(not gaps, "need hw_prob " + json.dumps(gaps))
    if "traffic" in p:
        from .traffic_model import LEVELS

        t = p["traffic"]

        def positive(obj, keys):
            return isinstance(obj, dict) and all(
                type(obj.get(k)) in (float, int) and math.isfinite(obj[k]) and obj[k] > 0
                for k in keys
            )

        check(
            isinstance(t, dict)
            and isinstance(t.get("read"), dict)
            and all(positive(t["read"].get(k), ("base", "spacing")) for k in LEVELS)
            and positive(t.get("share"), ("GL0", "GL2", "MALL", "DRAM"))
            and positive(t.get("write"), ("base", "local", "spacing"))
            and positive(t["write"].get("mixed"), ("MALL", "DRAM")),
            "incomplete traffic profile",
        )
    if "mixed_lds" in p["assumptions"]:
        cfg = p["assumptions"]["mixed_lds"]
        check(
            isinstance(cfg, dict)
            and all(
                type(cfg.get(k)) is int and cfg[k] > 0
                for k in ("write_slots", "min_requests", "handoff_slots")
            ),
            "invalid mixed LDS model",
        )
    a = p["assumptions"]
    if "hot_read" in a or "hot_read" in p.get("evidence", {}):
        check(
            isinstance(a.get("hot_read"), dict)
            and all(
                type(a["hot_read"].get(k)) is int and a["hot_read"][k] > 0
                for k in ("base", "spacing", "minimum")
            ),
            "invalid hot read model",
        )
    if "overlap" in p.get("evidence", {}):
        check(
            all(
                type(a["hot_read"].get(k)) is int and a["hot_read"][k] > 0
                for k in ("vector_to_read", "read_to_vector")
            ),
            "invalid overlap model",
        )
    if "scheduling" in p.get("evidence", {}):
        check(all(a.get("va_retire", {}).get(u, 0) > 0 for u in ("vector", "trans", "matrix")),
              "invalid VA_VDST retirement")
    if "placement" in p or "placement" in p.get("evidence", {}):
        check(
            bool(p.get("placement")) and bool(p["evidence"].get("placement")) and all(
                op in p["matrix"] and (item["mode"], item["waves"], item["width"]) == (2, 4, 8)
                and len(item["interval"]) == 4 and all(
                    len(row) == 4 and all(type(t) is int and t > 0 for t in row)
                    for row in item["interval"]
                )
                for op, item in p["placement"].items()
            ), "invalid placement calibration"
        )
    if "parameter_evidence" in p:
        check(
            all(
                type(a.get(k)) is int and a[k] > 0
                for k in ("vector_service", "vgpr_latency", "trans_service", "trans_latency")
            ),
            "invalid execution parameters",
        )
    if "lds_tail" in a:
        tail = a["lds_tail"]
        check(
            "mixed_lds" in a
            and isinstance(tail, dict)
            and all(
                type(tail.get(k)) is int and tail[k] > 0 for k in ("drain", "sync", "hot_reads")
            ),
            "invalid LDS tail",
        )
    check(
        all(type(a[k]) is int and a[k] > 0 for k in ["queue", "frontend_bytes", "fetch_line"])
        and all(
            type(a["memory_queue"][k]) is int and a["memory_queue"][k] > 0
            for k in ["vmcnt", "lgkmcnt", "vscnt"]
        ),
        "invalid queue or frontend",
    )
    check(
        len(p["matrix"]) == 12
        and min(p["matrix"].values()) > 0
        and set(p["barrier"]) == set(map(str, range(1, 33))),
        "incomplete matrix or barrier calibration",
    )
    return p
