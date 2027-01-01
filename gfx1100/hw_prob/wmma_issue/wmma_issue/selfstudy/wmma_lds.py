"""Measure fixed gfx1100 wave32 WMMA/LDS windows. See design_doc/17-wmma-lds.md."""
from __future__ import annotations

import argparse
import gzip
import json
import os
from dataclasses import asdict
from pathlib import Path
from statistics import median

from . import capture, encoding, kernel, paths, provenance, target

SCHEMA = "wmma-lds/1"
WM = "v_wmma_f32_16x16x16_f16"
WAIT = "s_waitcnt lgkmcnt(0)"
MARK = "s_mov_b32 s33, 1"
THREADS = (32, 128)
ITERS = 16
REPEATS = 4
RAW = "wmma_lds.raw.json.gz"
REPORT = "wmma_lds.json"


def patterns():
    yield "empty", ""
    yield "matrix", "M" * 9
    yield "reads", "D" * 12
    yield "cluster", "D" * 12 + "M" * 9
    for k in range(1, 10):
        yield f"split6_{k}", "D" * 6 + "M" * k + "D" * 6 + "M" * (9 - k)
    for k in range(1, 5):
        yield f"split4_{k}", ("D" * 4 + "M" * k) * 2 + "D" * 4 + "M" * (9 - 2 * k)
    yield "split2", "DDM" * 6 + "MMM"
    yield "alternate", "DM" * 9 + "DDD"


def setup(threads):
    # Kernel.prologue leaves the linear workitem id in v1 and 16*id in v2.
    # Initialise the 12 KiB tile once, each lane writing disjoint aligned words.
    lines = [f"ds_store_b128 v2, v[8:11] offset:{off}"
             for off in range(12288, 24576, threads * 16)]
    lines += [WAIT, "s_barrier", "v_and_b32 v4, 15, v1", "v_lshrrev_b32 v5, 5, v1",
              "v_lshrrev_b32 v6, 1, v5", "v_and_b32 v7, 1, v5"]
    for base, wave, offset in ((15, 6, 0), (19, 7, 6144)):
        lines += [f"v_mul_lo_u32 v23, 48, v{wave}", "v_add_nc_u32 v23, v23, v4"]
        for half in range(2):
            reg = base + half
            lines += [f"v_xor_b32 v{reg}, {2 * half}, v23", f"v_lshlrev_b32 v{reg}, 4, v{reg}",
                      f"v_add_nc_u32 v{reg}, {offset + half * 1536}, v{reg}"]
    lines += [f"v_mov_b32 v{i}, 0x3c003c00" for i in range(128, 176)]
    lines += [f"v_mov_b32 v{i}, 0" for i in range(176, 248)]
    return lines


def body(order):
    """Fixed operand order within D and M, no DS -> WMMA data dependence."""
    d = m = 0
    if not order:
        yield "s_mov_b32 s33, 0"  # idle wait control
    for kind in order:
        if kind == "D":
            dst = 80 + 4 * d
            addr = (15 if d < 6 else 19) + d % 2
            off = 12288 + (d % 6 // 2) * 256
            yield f"ds_load_b128 v[{dst}:{dst+3}], v{addr} offset:{off}"
            d += 1
        else:
            a, b, acc = 128 + 8 * (m // 3), 152 + 8 * (m % 3), 176 + 8 * m
            yield f"{WM} v[{acc}:{acc+7}], v[{a}:{a+7}], v[{b}:{b+7}], v[{acc}:{acc+7}]"
            m += 1
    yield WAIT
    yield MARK


def cases(threads, reverse=False):
    if threads not in THREADS:
        raise ValueError("unsupported workgroup size")
    seq = list(patterns())
    if reverse:
        seq.reverse()
    return [kernel.Case(name, stream=["!" + s for s in body(order)], align=0,
                        setup=setup(threads) if i == 0 else ["s_barrier"], fence=False,
                        threads=threads, iters=ITERS, meta={"order": order})
            for i, (name, order) in enumerate(seq)]


def validate(record, order, threads):
    """Reject partial traces, including a consistent but incomplete modal shape."""
    q = record["quality"]
    if (record["error"] or not q or not q["valid"] or q["total_iterations"] != ITERS
            or record["threads"] != threads or record["meta"]["order"] != order):
        raise ValueError(f"incomplete trace or incompatible case: {order} / {threads}")
    rows = [r for r in record["rows"] if r["role"] == "item"]
    if ([r["text"] for r in rows] != [encoding.translate(x) for x in body(order)]
            or any(r["issue"] is None for r in rows) or rows[0]["addr"] % 64):
        raise ValueError("incorrect instruction window")
    samples = record["iterations"]
    if [x["id"] for x in samples] != list(range(2, ITERS - 1)):
        raise ValueError("lost iterations")
    if any(b["start"] <= a["start"] for a, b in zip(samples, samples[1:])):
        raise ValueError("non-monotonic iteration starts")
    for sample in samples:
        t = sample["issues"]
        if len(t) != len(rows) or t[0] != 0 or t != sorted(t):
            raise ValueError("invalid instruction timestamps")


def measure(dry=False):
    if paths.TARGET != "gfx1100" or target.features()["lds_bytes"] != 65536:
        raise ValueError("requires gfx1100 with 64 KiB LDS per workgroup")
    decoder = Path(paths.DEVEL) / "lib" / "librocprof-trace-decoder.so"
    data = {"schema": SCHEMA, "target": target.features(), "captures": [],
            "decoder_sha256": provenance.file_hash(decoder)}
    for threads in THREADS:
        for rep in range(2 if dry else REPEATS):
            name = f"wmma_lds_t{threads}_r{rep}"
            batch = cases(threads, reverse=rep % 2)
            if dry:
                capture.assemble(kernel.build(name, batch), os.path.join(paths.WORK, name))
                print(name, "assembled", flush=True)
                continue
            result = capture.run(name, batch, paths.WORK)
            for key, order in patterns():
                validate(result["cases"][key], order, threads)
            run = result["cases"]["cluster"]["provenance"]["run_id"]
            manifest = json.loads((Path(paths.RESULTS) / "runs" / run / "manifest.json").read_text())
            data["captures"].append({"threads": threads, "rep": rep, "manifest": manifest, **result})
            print(name, run, "valid", flush=True)
    return data


def stats(samples):
    """One median per capture. Captures carry equal weight."""
    medians = [median(s) for s in samples]
    return {"median": median(medians), "captures": medians,
            "min": min(min(s) for s in samples), "max": max(max(s) for s in samples)}


def summarize(order, records):
    samples = [r["iterations"] for r in records]
    times = [[x["issues"] for x in s] for s in samples]

    def gap(a, b):
        return stats([[t[b] - t[a] for t in row] for row in times])

    def sequence(op):
        pos = [i for i, token in enumerate(order) if token == op]
        return [gap(i, j)["median"] for i, j in zip(pos, pos[1:])]

    return {
        "order": order, "iterations": sum(map(len, samples)),
        "issue": [gap(0, i)["median"] for i in range(len(times[0][0]))],
        "ds_gaps": sequence("D"), "wmma_gaps": sequence("M"),
        "last_ds_to_marker": gap(order.rindex("D"), -1) if "D" in order else None,
        "last_op_to_wait": gap(-3, -2), "wait_to_marker": gap(-2, -1),
        "last_op_to_marker": gap(-3, -1), "first_to_marker": gap(0, -1),
        "iteration_interval": stats([[b["start"] - a["start"] for a, b in zip(s, s[1:])]
                                     for s in samples]),
    }


def report(raw_path):
    with gzip.open(raw_path, "rt") as f:
        data = json.load(f)
    env = data["target"]["environment_hash"]
    if (data["schema"] != SCHEMA or data["target"]["target"] != "gfx1100"
            or data["target"]["lds_bytes"] != 65536):
        raise ValueError("unexpected probe type or target")
    runs = data["captures"]
    expected = [(threads, i) for threads in THREADS for i in range(REPEATS)]
    if ([(r["threads"], r["rep"]) for r in runs] != expected or
            len({r["manifest"]["run_id"] for r in runs}) != len(expected)):
        raise ValueError("missing or duplicate captures")
    for run in runs:
        m = run["manifest"]
        threads = run["threads"]
        if (m["environment_hash"] != env or provenance.digest(m["environment"]) != env
                or m["capture"]["threads"] != threads or m["target"] != "gfx1100"):
            raise ValueError("incompatible launch")
        for case in cases(threads, reverse=run["rep"] % 2):
            name, order = case.name, case.meta["order"]
            definition = m["cases"][name]["definition"]
            if dict(definition, pad=0) != asdict(case):
                raise ValueError("incompatible instruction setup")
            record = run["cases"][name]
            stamp = record["provenance"]
            if (stamp["case_signature"] != m["cases"][name]["signature"]
                    or stamp["run_id"] != m["run_id"] or stamp["environment_hash"] != env):
                raise ValueError("incompatible provenance")
            validate(record, order, threads)
    rows = []
    for t in THREADS:
        for name, order in patterns():
            records = [run["cases"][name] for run in runs if run["threads"] == t]
            rows.append(dict(name=name, threads=t, **summarize(order, records)))
    return {
        "schema": SCHEMA, "source": "measured ATT", "unit": "ATT ticks",
        "target": "gfx1100", "wave_size": 32, "op": WM, "lds_bytes": 65536,
        "address_pattern": "duplicated half-wave, swizzled TileK, 48x2 by 48x2",
        "window": "fixed A/B and accumulator order; D/M (idle control: s_mov_b32) then lgkmcnt(0), s_mov_b32",
        "aggregation": "median of capture medians; gaps within iteration, interval between successive starts",
        "decoder_sha256": data["decoder_sha256"],
        "limits": [
            "One decoded wave per batch launch. Waves per workgroup do not imply measured occupancy.",
            "Marker gaps include queueing and scheduling. No isolated LDS latency or WMMA completion.",
            "Loop interval includes branch, control and loop-carried accumulator reuse.",
            "No VMEM, barriers within the loop, other register orders or unmeasured schedules.",
        ],
        "raw_sha256": provenance.file_hash(raw_path), "environment_hash": env,
        "runs": [{"id": r["manifest"]["run_id"], "threads": r["threads"],
                  "reverse": bool(r["rep"] % 2)} for r in runs],
        "cases": rows,
    }


def lookup(data, order, threads):
    """Exact lookup under the fixed register, address and launch conventions only."""
    if (data.get("schema") != SCHEMA or data.get("target") != "gfx1100"
            or data.get("op") != WM or data.get("wave_size") != 32 or data.get("lds_bytes") != 65536
            or data.get("unit") != "ATT ticks" or data.get("source") != "measured ATT"):
        raise ValueError("incompatible WMMA/LDS report")
    return next((c for c in data["cases"] if c["threads"] == threads and c["order"] == order), None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("dry", "collect", "verify", "lookup"))
    parser.add_argument("--threads", type=int)
    parser.add_argument("--order", help="exact D/M sequence, e.g. DDDDDDDDDDDDMMMMMMMMM")
    args = parser.parse_args(argv)
    root = Path(paths.RESULTS)
    raw, out = root / RAW, root / REPORT
    if args.action == "lookup":
        if args.order is None or args.threads is None:
            parser.error("lookup needs --threads and --order")
        row = lookup(json.loads(out.read_text()), args.order, args.threads)
        print(json.dumps(row, indent=2) if row is not None else "unmeasured")
        return 0 if row is not None else 1
    if args.action == "verify":
        if report(raw) != json.loads(out.read_text()):
            raise ValueError("derived report differs from raw captures")
        print("Verified", out)
        return 0
    if root.resolve() == Path(paths.BUNDLED).resolve():
        parser.error("set SELFSTUDY_RESULTS to a new temporary directory for dry/collect")
    if args.action == "dry":
        measure(dry=True)
        return 0
    with paths.file_lock(str(root / "wmma_lds.lock")):
        if raw.exists() or out.exists():
            parser.error("measurements exist; choose a new SELFSTUDY_RESULTS directory")
        paths.atomic_json(str(raw), measure())
        paths.atomic_json(str(out), report(raw))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
