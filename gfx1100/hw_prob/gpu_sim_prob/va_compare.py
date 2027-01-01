"""Mode 2 VA threshold falsification on gfx1100. CPU-only preparation by default."""

import argparse
import fcntl
import hashlib
import json
import os
import random
import re
import struct
import subprocess
from pathlib import Path

from . import witness as w
from .common import CORE, require, sha
from .drain import DRAIN, KINDS
from .exposure import bits, reg

ROOT = Path(__file__).parent
ARMS = (*range(15), "none", "nop", "old")
WORDS = 256
VGPRS = 176
POISON = 0xFFFFFFFF
SENTINEL = 0xA5A5A5A5
FRESH = {"vector": bits(2), "trans": bits(1), "matrix": bits(16)}
RECORD = struct.Struct(f"<{WORDS}I")


def panel(full):
    return [
        (kind, n)
        for kind in KINDS
        for n in (range(1, 16) if full else (1, 2, 3, 14, 15))
    ]


def chunks(length):
    for i in range(0, length, 4):
        yield i, min(length - i, 4)


def width(kind):
    return 8 if kind == "matrix" else 1


def arithmetic(kind, n):
    """Newest destination at the lowest register. No source is written."""
    for j in reversed(range(n)):
        r = 40 + width(kind) * j
        src = {
            "vector": "v16, v16",
            "trans": "v17",
            "matrix": "v[16:23], v[24:31], v[32:39]",
        }[kind]
        yield f"{KINDS[kind]} {reg(r, width(kind))}, {src}"


def taps(kind, n):
    # Only the payload may be pending. One DWORD per distinct VALU instruction.
    if kind != "matrix":
        for i, size in chunks(n):
            yield f"ds_store_b{32 * size} v1, {reg(40 + i, size)} offset:{4 * i}"
    else:
        for i in range(0, n - 1, 2):
            off = f" offset0:{i}" if i else ""
            yield f"ds_store_2addr_b32 v1, v{40 + 8 * i}, v{48 + 8 * i}{off} offset1:{i + 1}"
        if n % 2:
            yield f"ds_store_b32 v1, v{40 + 8 * (n - 1)} offset:{4 * (n - 1)}"


def body(row, arm):
    kind, n = row
    require(
        kind in KINDS
        and type(n) is int
        and 1 <= n <= 15
        and type(arm) in (str, int)
        and arm in ARMS,
        "bad case",
    )
    size = width(kind) * n
    seq = [
        f"s_setreg_imm32_b32 {w.MODE}, 2",
        "s_nop 3",
        "s_load_b128 s[4:7], s[0:1], null",
        "s_waitcnt 0",
        "v_lshlrev_b32 v1, 6, v0",
        "v_lshlrev_b32 v2, 10, v0",
        "v_lshlrev_b32 v3, 5, v0",
        DRAIN,
        "global_load_b128 v[4:7], v3, s[6:7]",
        "s_waitcnt vmcnt(0)",
    ]
    # Distinct from both the fresh results and the poisoned VGPRs.
    seq.extend(f"ds_store_b128 v1, v[4:7] offset:{16 * i}" for i in range(4))
    seq.append("s_waitcnt lgkmcnt(0)")
    if kind == "matrix":
        seq.extend(f"v_mov_b32 v{i}, 0x3c003c00" for i in range(16, 32))
        seq.append(DRAIN)
        seq.extend(f"v_mov_b32 v{i}, 0" for i in range(32, 40))
    else:
        seq.extend(["v_mov_b32 v16, 1.0", "v_mov_b32 v17, 0"])
    seq.append(DRAIN)
    for i in range(size):
        seq.append(f"v_mov_b32 v{40 + i}, -1")
        if i % 16 == 15:
            seq.append(DRAIN)
    seq.extend(
        [DRAIN, "s_mov_b32 s8, exec_lo", f"s_getreg_b32 s10, {w.MODE}", "s_barrier"]
    )
    if arm == "old":
        seq.extend(taps(kind, n))
        seq.append("s_waitcnt lgkmcnt(0)")
    seq.extend(arithmetic(kind, n))
    if isinstance(arm, int):
        seq.append(f"s_waitcnt_depctr depctr_va_vdst({arm})")
    if arm == "nop":
        seq.append("s_nop 0")
    if arm != "old":
        seq.extend(taps(kind, n))
    seq.extend(
        [
            DRAIN,
            "s_waitcnt lgkmcnt(0)",
            "s_getpc_b64 s[12:13]",
            "s_mov_b32 s9, exec_lo",
            f"s_getreg_b32 s11, {w.MODE}",
        ]
    )
    seq.extend(
        f"ds_load_b{32 * k} {reg(160 + i, k)}, v1 offset:{4 * i}" for i, k in chunks(n)
    )
    seq.append("s_waitcnt lgkmcnt(0)")
    seq.extend(f"v_mov_b32 v{i}, s{i}" for i in range(8, 12))
    seq.extend(["v_mov_b32 v12, v0", "v_mov_b32 v13, s12", DRAIN])
    for base, offset, count in ((160, 0, n), (40, 16, size), (4, 136, 10)):
        for i, k in chunks(count):
            seq.append(
                f"global_store_b{k * 32} v2, {reg(base + i, k)}, s[4:5] offset:{4 * (offset + i)}"
            )
    return seq + ["s_waitcnt_vscnt null, 0", "s_endpgm"]


def verify(rows, waves, isa, notes, symbols, rodata):
    codes = [body(r, a) for r in rows for a in ARMS]
    words = w.verify_programs(codes, waves, VGPRS, isa, notes, symbols, rodata)
    for j in range(len(rows)):
        records = words[j * len(ARMS) : (j + 1) * len(ARMS)]
        base = records[0]
        diff = [
            i for i, (x, y) in enumerate(zip(base, records[1], strict=True)) if x != y
        ]
        require(len(diff) == 1 and base[diff[0]] == 0xBF880F9F, "bad D0")
        pos = diff[0]
        for a, record in zip(ARMS, records, strict=True):
            require(record[:2] == [0xB980081A, 2], "entry mode")
            if a == "old":
                continue
            expected = (
                []
                if a == "none"
                else [0xBF800000 if a == "nop" else 0xBF880F9F | (a << 12)]
            )
            require(
                record == base[:pos] + expected + base[pos + 1 :],
                "threshold word or control drift",
            )


def compile_panel(folder, rows, waves):
    require(type(waves) is int and waves in (1, 4), "private LDS bound")
    src = w.render((body(r, a) for r in rows for a in ARMS), waves, VGPRS)
    return w.compile_source(folder, src, lambda *args: verify(rows, waves, *args))


def plan(rows, samples):
    require(
        type(samples) is int and 2 <= samples <= 18 and samples % 2 == 0,
        "need paired repeats",
    )
    rng = random.Random(0xDECC)
    for _ in range(samples // 2):
        groups = []
        for j in range(len(rows)):
            ids = list(range(j * len(ARMS), (j + 1) * len(ARMS)))
            rng.shuffle(ids)
            groups.append(ids)
        rng.shuffle(groups)
        first = [k for group in groups for k in group]
        yield first
        yield first[::-1]


def tags(waves, rep):
    return [
        [0x11000000 | rep << 16 | lane << 8 | i for i in range(8)]
        for lane in range(waves * 32)
    ]


def pc_table(isa, count):
    pcs = [
        int(m, 16) + 4
        for m in re.findall(r"s_getpc_b64 s\[12:13\]\s*//\s*([0-9a-fA-F]+):", isa)
    ]
    require(len(pcs) == count == len(set(pcs)), "invalid PC tags")
    return pcs


def prepare(folder, rows, waves, samples, gpu):
    files = compile_panel(folder, rows, waves)
    orders = list(plan(rows, samples))
    source = folder / "input.bin"
    with source.open("xb") as f:
        for rep in range(samples):
            for words in tags(waves, rep):
                f.write(struct.pack("<8I", *words))
    header = folder / "witness.inc"
    table = ",".join("{" + ",".join(map(str, row)) + "}" for row in orders)
    header.write_text(
        f"#define RECORD_WORDS {WORDS}\nconstexpr bool audited={str(gpu).lower()};\n"
        f"constexpr unsigned count={len(orders[0])},threads={waves * 32},samples={samples};\n"
        f"constexpr unsigned order[samples][count]={{{table}}};\n"
    )
    exe = folder / "bench"
    subprocess.run(
        [
            CORE / "bin/hipcc",
            "--offload-arch=gfx1100",
            "-O2",
            "-I",
            folder,
            ROOT / "witness.hip",
            "-o",
            exe,
        ],
        check=True,
    )
    files.update({p.name: sha(p) for p in (source, header, exe)})
    return {
        "orders": orders,
        "files": files,
        "pcs": pc_table((folder / "isa").read_text(), len(orders[0])),
    }


def inspect_file(path, rows, waves, orders, pcs):
    base = None
    require(orders == list(plan(rows, len(orders))), "wrong launch plan")
    data = []
    with path.open("rb") as f:
        for rep, order in enumerate(orders):
            inputs = tags(waves, rep)
            for k in order:
                j, a = divmod(k, len(ARMS))
                arm = ARMS[a]
                kind, n = rows[j]
                size = n * width(kind)
                tail = [SENTINEL] * (WORDS - n)
                tail[16 - n : 16 + size - n] = [FRESH[kind]] * size
                masks = [0] * waves
                where = f"rep={rep} id={k}"
                block = f.read(RECORD.size * 32 * waves)
                require(
                    len(block) == RECORD.size * 32 * waves, "short payload " + where
                )
                for lane, row in enumerate(RECORD.iter_unpack(block)):
                    offset = (row[145] - pcs[k]) & 0xFFFFFFFF
                    if base is None:
                        base = offset
                    tail[136 - n : 146 - n] = [
                        *inputs[lane][:4],
                        POISON,
                        POISON,
                        2,
                        2,
                        lane,
                        (base + pcs[k]) & 0xFFFFFFFF,
                    ]
                    require(
                        row[n:] == tuple(tail),
                        "invalid final state " + where + f" lane={lane}",
                    )
                    for i, x in enumerate(row[:n]):
                        require(
                            x in (POISON, FRESH[kind]),
                            "unexpected payload " + where + f" lane={lane}",
                        )
                        if arm == "old":
                            require(x == POISON, "broken old control " + where)
                        if arm == 0:
                            require(x == FRESH[kind], "broken D0 control " + where)
                        if x == POISON:
                            masks[lane // 32] |= 1 << i
                data.append({"rep": rep, "id": k, "masks": masks})
        require(not f.read(1), "trailing payload")
    return data


def analyze(rows, orders, data):
    """Count distinct delayed producers within one wave, never across launches."""
    expected = [(rep, k) for rep, order in enumerate(orders) for k in order]
    require([(x["rep"], x["id"]) for x in data] == expected, "incomplete raw series")
    counts = [[] for _ in range(len(rows) * len(ARMS))]
    for item in data:
        counts[item["id"]].append(max(m.bit_count() for m in item["masks"]))
    report = []
    for j, (kind, n) in enumerate(rows):
        samples = counts[len(ARMS) * j : len(ARMS) * (j + 1)]
        peaks = list(map(max, samples))
        require(peaks[0] == 0 and min(samples[-1]) == n, "failed controls")
        for d in range(15):
            bad = [r for r, c in enumerate(samples[d]) if c > d]
            # Matched attempts, without subtracting or combining separate launches.
            observed = [r for r, c in enumerate(samples[d]) if c == d]
            omitted = [r for r, c in enumerate(samples[15]) if c > d]
            nop = [r for r, c in enumerate(samples[16]) if c > d]
            next_arm = (
                [r for r, c in enumerate(samples[d + 1]) if c > d] if d < 14 else []
            )
            lower = peaks[d - 1] if d else None
            report.append(
                {
                    "kind": kind,
                    "issued": n,
                    "threshold": d,
                    "relation": ("below" if d < n else "equal" if d == n else "above"),
                    "peak": peaks[d],
                    "by_rep": samples[d],
                    "exceeds": bad,
                    "at_limit": observed,
                    "omitted_over": omitted,
                    "nop_over": nop,
                    "next_over": next_arm,
                    "omitted_peak": peaks[15],
                    "nop_peak": peaks[16],
                    "lower_peak": lower,
                    "permits_vs_previous": bool(
                        d and observed and lower < d and not bad
                    ),
                    "exposed_vs_omission": bool(d < n and omitted and not bad),
                }
            )
    return report


def summarize(report):
    def thresholds(rows):
        return sorted({x["threshold"] for x in rows})

    violations = [x for x in report if x["exceeds"]]
    visible = thresholds(x for x in report if x["permits_vs_previous"])
    sensitive = thresholds(x for x in report if x["exposed_vs_omission"])
    return {
        "status": "counterexample" if violations else "no_counterexample_observed",
        "violations": violations,
        "adjacent_observed": visible,
        "adjacent_unresolved": sorted(set(range(1, 15)) - set(visible)),
        "omission_sensitive": sensitive,
        "omission_unresolved": sorted(set(range(15)) - set(sensitive)),
    }


def run(directory, *, full=False, waves=1, samples=6, gpu=False):
    require(type(gpu) is bool and type(full) is bool, "invalid switch")
    rows = panel(full)
    require(type(waves) is int and waves in (1, 4), "invalid waves")
    list(plan(rows, samples))
    out = Path(directory).resolve()
    out.mkdir()
    folder = out / "code"
    meta = prepare(folder, rows, waves, samples, gpu)
    meta.update(
        schema="gfx1100-va-compare/1",
        arch="gfx1100",
        mode=2,
        tg=1,
        waves=waves,
        cases=rows,
        arms=ARMS,
        record_words=WORDS,
        status="prepared",
        sources={
            p.name: sha(p)
            for p in [
                Path(__file__),
                ROOT / "witness.hip",
                ROOT / "witness.py",
                ROOT / "common.py",
                ROOT / "drain.py",
                ROOT / "exposure.py",
            ]
        },
    )
    (out / "manifest.json").write_text(json.dumps(meta, indent=2))
    if not gpu:
        return meta
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(
            all(sha(folder / f) == h for f, h in meta["files"].items()),
            "artifact drift",
        )
        subprocess.run(["./bench", "--gpu"], cwd=folder, check=True)
    path = folder / "output.bin"
    with path.open("rb") as stream:
        meta["files"][path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    try:
        data = inspect_file(path, rows, waves, meta["orders"], meta["pcs"])
        detail = out / "readbacks.json"
        detail.write_text(json.dumps(data))
        results = analyze(rows, meta["orders"], data)
        meta.update(**summarize(results), results=results, readbacks_sha256=sha(detail))
    except ValueError as err:
        meta.update(status="invalid", error=str(err))
        (out / "report.json").write_text(json.dumps(meta, indent=2))
        raise
    (out / "report.json").write_text(json.dumps(meta, indent=2))
    return meta


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--gpu", action="store_true")
    cli.add_argument("--full", action="store_true")
    cli.add_argument("--waves", type=int, choices=(1, 4), default=1)
    cli.add_argument("--samples", type=int, default=6)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    report = run(
        args.out, full=args.full, waves=args.waves, samples=args.samples, gpu=args.gpu
    )
    print(report["status"], args.out)
    if args.gpu:
        for k in (
            "adjacent_observed",
            "adjacent_unresolved",
            "omission_sensitive",
            "omission_unresolved",
        ):
            print(k, report[k])
        if report["violations"]:
            raise SystemExit("VA bound contradicted, inspect report.json")


if __name__ == "__main__":
    main()
