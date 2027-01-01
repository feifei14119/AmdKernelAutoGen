"""Bounded Mode 2 same-pipe WAR falsification. CPU-only by default."""

import argparse
import fcntl
import json
import os
import random
import struct
import subprocess
from itertools import product
from pathlib import Path
from typing import NamedTuple

from . import witness as w
from .common import CORE, require, sha
from .drain import DRAIN, KINDS
from .exposure import WAVES, bits, reg

# Each operand occupies at most eight words. Disjoint from address VGPRs
# v0:2, clock scratch v57:62 and independent younger destinations v64:127.
LAYOUTS = ((8, 16, 24, 32, 40, 48), (25, 9, 17, 33, 41, 49))
ARITY = {"vector": 2, "trans": 1, "matrix": 3}
WORDS = 128
VGPRS = 128
WAIT = ("drain", "partial", "none")


class Case(NamedTuple):
    older: str
    younger: str
    k: int
    role: int
    space: str
    layout: int
    # -1: entire operand, otherwise overwrite just this word.
    word: int = -1
    accumulate: bool = False
    share_readonly: bool = False


def width(pipe):
    return 8 if pipe == "matrix" else 1


def panel(
    ks=(1, 2, 4),
    layouts=(0, 1),
    *,
    individual=False,
    accumulate=False,
    share_readonly=False,
):
    require(
        type(accumulate) is bool
        and type(share_readonly) is bool
        and (accumulate or not share_readonly),
        "sharing requires --accumulate",
    )
    if accumulate:
        require(all(k > 0 for k in ks), "accumulation requires younger instructions")
        for k, layout, space, role, word in product(
            ks, layouts, ("ds", "global"), (0, 1), range(8) if individual else (-1,)
        ):
            yield Case(
                "matrix", "matrix", k, role, space, layout, word, True, share_readonly
            )
        return
    for u, k, layout, space in product(KINDS, ks, layouts, ("ds", "global")):
        for v, role in product(KINDS if k else [u], range(ARITY[u])):
            if individual:
                if u != "matrix":
                    continue
                offsets = range(8)
            else:
                offsets = (-1,)
            for word in offsets:
                yield Case(u, v, k, role, space, layout, word)


def validate(row):
    require(
        row.older in ARITY
        and row.younger in ARITY
        and row.space in ("ds", "global")
        and type(row.k) is int
        and 0 <= row.k <= 8
        and row.layout in (0, 1)
        and 0 <= row.role < ARITY[row.older]
        and -1 <= row.word < width(row.older)
        and (not row.share_readonly or row.accumulate)
        and (
            not row.accumulate
            or (
                row.older == row.younger == "matrix"
                and row.role in (0, 1)
                and row.k > 0
            )
        ),
        "invalid trial",
    )
    slots = [r for base in LAYOUTS[row.layout] for r in range(base, base + 8)]
    require(len(set(slots)) == 48 and all(3 <= r < 57 for r in slots), "aliased layout")


def arithmetic(kind, j):
    # j=0 identifies U. Give every W its own read/write accumulator,
    # never read another instruction's destination or U's overwritten operand.
    if kind == "matrix":
        a, b, _, c = w.operands(kind)
        if j:
            c = [bits(i + 8 * j) for i in range(49, 57)]
        return (a, b, c), [
            bits(i + 8 * j + sum(t * (16 + t) for t in range(1, 17)))
            for i in range(49, 57)
        ]
    if kind == "trans":
        return ([bits(2 ** (j + 3))],), [bits(2 ** (-j - 3))]
    a, _, _, c = w.operands(kind)
    return (a, [c[0] + j]), [(a[0] + c[0] + j) & 0xFFFFFFFF]


def body(row, mode):
    validate(row)
    require(mode in WAIT, "invalid control")
    a, b, c, d, x, y = LAYOUTS[row.layout]
    if row.accumulate:
        d = c
    base = (a, b, c)[row.role]
    n = width(row.older)
    code = [
        f"s_setreg_imm32_b32 {w.MODE}, 2",
        "s_nop 3",
        "s_load_b128 s[4:7], s[0:1], null",
        "s_waitcnt 0",
        "v_lshlrev_b32 v1, 5, v0",
        "v_lshlrev_b32 v2, 9, v0",
        DRAIN,
    ]

    def chunks(addr):
        if row.word >= 0:
            yield 32, reg(addr + row.word, 1), 4 * row.word
        else:
            for i in range(0, n, 4):
                size = min(n, 4)
                yield 32 * size, reg(addr + i, size), 4 * i

    def load(addr, kind):
        ptr = "v1, s[6:7]" if kind == "global" else "v1"
        return [
            f"{kind}_load_b{size} {r}, {ptr} offset:{off}"
            for size, r, off in chunks(addr)
        ]

    if row.space == "ds":
        code += load(64, "global") + ["s_waitcnt vmcnt(0)"]
        code += [
            f"ds_store_b{size} v1, {r} offset:{off}" for size, r, off in chunks(64)
        ]
        code += ["s_waitcnt lgkmcnt(0)"]
    initial = {}
    ops = []
    outputs = []
    for j in range(row.k + 1):
        kind = row.younger if j else row.older
        dst = 64 + 8 * (j - 1) if j else d
        values, result = arithmetic(kind, j)
        src = (x, y, dst)[3 - len(values) :] if j else (a, b, c)[: len(values)]
        for r, data in zip(src, values, strict=True):
            if r in initial:
                require(initial[r] == data, "shared W input changed")
            initial[r] = data
        if j and row.share_readonly:
            # Keep the same initializers and PCs as the private-input group.
            # Only replace W's unmodified read-only source.
            src = (x, b, dst) if row.role == 0 else (a, y, dst)
            require(
                all(initial[r] == data for r, data in zip(src, values, strict=True)),
                "shared source value mismatch",
            )
        op = {
            "vector": "v_add_nc_u32",
            "matrix": KINDS["matrix"],
            "trans": "v_rcp_f32",
        }[kind]
        ops.append(op + " " + ", ".join(reg(r, width(kind)) for r in (dst, *src)))
        outputs.append((dst, 8 * (j + 1), len(result)))
    for r, data in initial.items():
        code.extend(f"v_mov_b32 v{r + i}, 0x{v:x}" for i, v in enumerate(data))
        code.append(DRAIN)
    code += [
        "s_mov_b32 s10, exec_lo",
        f"s_getreg_b32 s12, {w.MODE}",
        "s_barrier",
        f"s_getreg_b32 s14, {w.CLOCK}",
        *ops,
    ]
    if mode != "none":
        threshold = max(1, row.k) if mode == "partial" else 0
        code += [f"s_waitcnt_depctr depctr_va_vdst({threshold})"]
    code += load(base, row.space) + [
        "s_waitcnt 0",
        DRAIN,
        f"s_getreg_b32 s15, {w.CLOCK}",
        "s_mov_b32 s11, exec_lo",
        f"s_getreg_b32 s13, {w.MODE}",
    ]
    code.extend(f"v_mov_b32 v{57 + i}, s{10 + i}" for i in range(6))
    code.append(DRAIN)
    for start, off, count in [(base, 0, n), *outputs, (57, 80, 6)]:
        for i in range(0, count, 4):
            size = min(count - i, 4)
            code.append(
                f"global_store_b{size * 32} v2, {reg(start + i, size)}, s[4:5] offset:{4 * (off + i)}"
            )
    return code + ["s_waitcnt_vscnt null, 0", "s_endpgm"]


def verify(rows, waves, isa, notes, symbols, rodata):
    programs = [body(row, m) for row in rows for m in WAIT]
    records = w.verify_programs(programs, waves, VGPRS, isa, notes, symbols, rodata)
    for j, row in enumerate(rows):
        drain, partial, none = records[3 * j : 3 * j + 3]
        diff = [
            i for i, (a, b) in enumerate(zip(drain, partial, strict=True)) if a != b
        ]
        require(len(diff) == 1, "unexpected binary delta")
        i = diff[0]
        require(
            drain[i] == 0xBF880F9F
            and partial[i] == (0xBF880F9F | max(1, row.k) << 12)
            and drain[:i] + drain[i + 1 :] == none,
            "wrong DEPCTR controls",
        )


def compile_panel(folder, rows, waves):
    src = w.render((body(row, m) for row in rows for m in WAIT), waves, VGPRS)
    return w.compile_source(folder, src, lambda *args: verify(rows, waves, *args))


def output(row, source):
    vals, old = arithmetic(row.older, 0)
    target = list(vals[row.role])
    if row.word < 0:
        target = source[: len(target)]
    else:
        target[row.word] = source[row.word]
    record = [0xA5A5A5A5] * WORDS
    record[: len(target)] = target
    record[8 : 8 + len(old)] = old
    for j in range(1, row.k + 1):
        _, r = arithmetic(row.younger, j)
        off = 8 * (j + 1)
        record[off : off + len(r)] = r
    record[80:84] = [0xFFFFFFFF, 0xFFFFFFFF, 2, 2]
    return record


def inspect_file(path, rows, waves, orders):
    """A bad U is evidence only if all controls and other observations pass."""
    results = []
    with path.open("rb") as f:
        for rep, order in enumerate(orders):
            src = w.inputs(waves, rep)
            require(sorted(order) == list(range(3 * len(rows))), "incomplete controls")
            for idx in order:
                row = rows[idx // 3]
                mode = WAIT[idx % 3]
                times = []
                bad = 0
                first = None
                templates = {}
                for lane, data in enumerate(src):
                    values = list(struct.unpack(f"<{WORDS}I", f.read(4 * WORDS)))
                    key = tuple(data)
                    if key not in templates:
                        templates[key] = output(row, data)
                    expected = templates[key].copy()
                    t0, t1 = values[84:86]
                    if lane % 32 == 0:
                        times.append((t0, t1))
                    label = f"{waves=} {rep=} {idx=} {lane=}"
                    require(
                        t0 < 1 << 20
                        and t1 < 1 << 20
                        and t0 != t1
                        and (t0, t1) == times[-1],
                        "invalid wave timestamps " + label,
                    )
                    expected[84:86] = [t0, t1]
                    if values != expected:
                        wrong = [i for i, v in enumerate(values) if v != expected[i]]
                        require(
                            mode != "drain"
                            and all(8 <= i < 8 + width(row.older) for i in wrong),
                            f"control or non-U mismatch {label} {wrong=}",
                        )
                        bad += 1
                        if first is None:
                            i = wrong[0]
                            first = {
                                "lane": lane,
                                "word": i,
                                "expected": expected[i],
                                "actual": values[i],
                            }
                results.append(
                    {
                        "rep": rep,
                        "id": idx,
                        "bad_lanes": bad,
                        "first": first,
                        "cycles": [(b - a) & 0xFFFFF for a, b in times],
                    }
                )
        require(not f.read(1), "unexpected trailing output")
    return results


def classify(rows, idx):
    row = rows[idx // 3]
    if idx % 3 == 0:
        return "D0"
    if idx % 3 == 2:
        return "omitted"
    if not row.k:
        return "D1_without_W"
    if row.older != row.younger:
        return "mixed"
    return "same"


def sensitivity(rows, data):
    """Flag insensitive panels without reclassifying them as safety evidence."""
    found = {item["id"] for item in data if item["bad_lanes"]}
    table = {}
    for j, row in enumerate(rows):
        if not row.k or row.older != row.younger:
            continue
        key = f"{row.older}/{row.space}/{row.k}"
        stats = table.setdefault(key, {"tested": 0, "partial_bad": 0, "omitted_bad": 0})
        stats["tested"] += 1
        stats["partial_bad"] += int(3 * j + 1 in found)
        stats["omitted_bad"] += int(3 * j + 2 in found)
    return table


def prepare(folder, rows, waves, samples, gpu):
    files = compile_panel(folder, rows, waves)
    rng = random.Random(0x1100)
    orders = []
    with (folder / "input.bin").open("xb") as f:
        for rep in range(samples):
            for words in w.inputs(waves, rep):
                f.write(struct.pack("<8I", *words))
            ids = list(range(len(rows)))
            rng.shuffle(ids)
            orders.append([3 * j + ((rep + j + t) % 3) for j in ids for t in range(3)])
    header = folder / "witness.inc"
    table = ",".join("{" + ",".join(map(str, r)) + "}" for r in orders)
    header.write_text(
        f"#define RECORD_WORDS {WORDS}\nconstexpr bool audited={str(gpu).lower()};\n"
        f"constexpr unsigned count={3 * len(rows)},threads={32 * waves},samples={samples};\n"
        f"constexpr unsigned order[samples][count]={{{table}}};\n"
    )
    exe = folder / "bench"
    host = w.ROOT / "witness.hip"
    subprocess.run(
        [
            CORE / "bin/hipcc",
            "--offload-arch=gfx1100",
            "-O2",
            "-I",
            folder,
            host,
            "-o",
            exe,
        ],
        check=True,
    )
    files.update(
        {
            p.name: sha(p)
            for p in (
                header,
                host,
                exe,
                folder / "input.bin",
                Path(__file__),
                Path(w.__file__),
            )
        }
    )
    return {"waves": waves, "orders": orders, "files": files}


def run(
    directory,
    *,
    ks=None,
    waves=WAVES,
    layouts=(0, 1),
    samples=3,
    individual=False,
    accumulate=False,
    share_readonly=False,
    gpu=False,
):
    require(
        type(gpu) is bool
        and type(samples) is int
        and samples >= 3
        and samples % 3 == 0,
        "need balanced triplets",
    )
    if ks is None:
        ks = (1, 2, 4) if accumulate else (0, 1, 2, 4)
    for values, domain in [(ks, range(9)), (waves, WAVES), (layouts, range(2))]:
        require(
            bool(values)
            and len(set(values)) == len(values)
            and all(type(x) is int and x in domain for x in values),
            "invalid axes",
        )
    rows = list(
        panel(
            ks,
            layouts,
            individual=individual,
            accumulate=accumulate,
            share_readonly=share_readonly,
        )
    )
    directory = Path(directory).resolve()
    directory.mkdir()
    manifest = {
        "kind": "independent_war_falsification",
        "cases": [
            {
                k: v
                for k, v in r._asdict().items()
                if accumulate or k not in ("accumulate", "share_readonly")
            }
            for r in rows
        ],
        "controls": WAIT,
        "groups": [],
        "status": "preparing",
        "record_words": WORDS,
    }
    path = directory / "manifest.json"

    def save():
        path.write_text(json.dumps(manifest, indent=2))

    save()
    for wave in waves:
        manifest["groups"].append(
            prepare(directory / str(wave), rows, wave, samples, gpu)
        )
    manifest["status"] = "prepared"
    save()
    if not gpu:
        return manifest
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest["status"] = "incomplete"
        save()
        for group in manifest["groups"]:
            wave = group["waves"]
            folder = directory / str(wave)
            for key in (
                "probe.s",
                "probe.co",
                "isa",
                "notes",
                "symbols",
                "rodata",
                "input.bin",
                "bench",
                "witness.inc",
            ):
                require(
                    sha(folder / key) == group["files"][key], "verified files changed"
                )
            subprocess.run(["./bench", "--gpu"], cwd=folder, check=True)
            raw = folder / "output.bin"
            group["files"][raw.name] = sha(raw)
            try:
                data = inspect_file(raw, rows, wave, group["orders"])
            except (ValueError, struct.error) as exc:
                manifest.update(status="invalid", error=str(exc))
                save()
                raise
            detail = folder / "readbacks.json"
            detail.write_text(json.dumps(data))
            group["files"][detail.name] = sha(detail)
            summary = {}
            for item in data:
                key = classify(rows, item["id"])
                stats = summary.setdefault(
                    key, {"launches": 0, "bad_launches": 0, "bad_lanes": 0}
                )
                stats["launches"] += 1
                stats["bad_launches"] += int(bool(item["bad_lanes"]))
                stats["bad_lanes"] += item["bad_lanes"]
            group["summary"] = summary
            group["sensitivity"] = sensitivity(rows, data)
            save()
        views = [
            g["summary"]["same"] for g in manifest["groups"] if "same" in g["summary"]
        ]
        manifest["status"] = (
            "controls_only"
            if not views
            else "same_pipe_counterexample"
            if any(v["bad_lanes"] for v in views)
            else "no_same_pipe_counterexample_observed"
        )
        save()
    return manifest


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--gpu", action="store_true")
    cli.add_argument("--samples", type=int, default=3)
    cli.add_argument("--individual", action="store_true")
    cli.add_argument(
        "--accumulate",
        action="store_true",
        help="WMMA with U.C = U.D, overwrite only A or B",
    )
    cli.add_argument(
        "--share-readonly",
        action="store_true",
        help="reuse only U’s unmodified A or B in every W",
    )
    cli.add_argument("--waves", nargs="+", type=int, default=WAVES)
    cli.add_argument("--layouts", nargs="+", type=int, default=(0, 1))
    cli.add_argument("--ks", nargs="+", type=int)
    args = vars(cli.parse_args())
    report = run(args.pop("out"), **args)
    print(report["status"])
    for group in report["groups"]:
        print(group["waves"], group.get("summary", "CPU only"))


if __name__ == "__main__":
    main()
