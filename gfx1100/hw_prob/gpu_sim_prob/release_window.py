"""Safe Mode 2 release and branch-exposure panels. CPU preparation by default."""

import argparse
import csv
import fcntl
import json
import os
import re
import subprocess
from itertools import product
from pathlib import Path
from typing import NamedTuple

from . import va_cost as cost
from . import witness as w
from .common import CORE, require, sha
from .drain import DRAIN, KINDS, summary
from .exposure import reg

ARMS = ("reuse", "free", "open", "aa")
VGPRS = 160
DEPTH = 8
NOP = "s_nop 0"
SKIP = 16
FIRST, LAST = cost.FIRST, cost.LAST
BASE = 16
FREE = 64
REFERENCE = 144


class Row(NamedTuple):
    window: str
    older: str
    younger: str
    space: str
    words: int
    before_branch: int
    gap: int
    before_cut: int = 0


def panel(full):
    kinds = tuple(KINDS) if full else ("matrix", "vector")
    gaps = (0, 4, 8, 16, 24, 32, 48, 64) if full else (0, 32)
    for kind, gap in product(kinds, gaps):
        yield Row("release", kind, kind, "ds", 8, -1, gap)
    pairs = list(product(kinds, kinds) if full else zip(kinds, kinds))
    spaces = ("ds", "global") if full else ("ds",)
    widths = (1, 8) if full else (8,)
    depths = (-1, 0, 1, 2, 4, 7) if full else (-1, 0, 4)
    for (u, v), space, width, k in product(pairs, spaces, widths, depths):
        yield Row("tail", u, v, space, width, k, 0)
    # Keep total arithmetic and the count before the redirect unchanged.
    # Slide the D0 + load pair across a prefix of independent arithmetic.
    for (u, v), cut, k in product(pairs, depths[2:], (-1, 0)):
        yield Row("tail", u, v, "ds", 8, k, 0, cut)


def chunks(width):
    size = min(width, 4)
    for i in range(0, width, size):
        yield i, size


def loads(space, width, base):
    address = "v12" if space == "ds" else "v13, s[6:7]"
    return [
        f"{space}_load_b{32 * n} {reg(base + i, n)}, {address} offset:{1024 * i if space == 'ds' else 4 * i}"
        for i, n in chunks(width)
    ]


def ops(row):
    # Fixed disjoint destinations. U and W may share read-only B.
    # Each tuple is (instruction, destination base, length, expected SGPR).
    for i in range(1 + (DEPTH if row.window == "tail" else 0)):
        dst = 42 if not i else 74 + 8 * (i - 1)
        src = BASE if not i else 56
        kind = row.younger if i else row.older
        if kind == "matrix":
            yield (
                f"{KINDS[kind]} {reg(dst, 8)}, {reg(src, 8)}, v[25:32], {reg(dst, 8)}",
                dst,
                8,
                10,
            )
        elif kind == "vector":
            yield f"{KINDS[kind]} v{dst}, v{src}, v{src}", dst, 1, 11
        else:
            yield f"{KINDS[kind]} v{dst}, v{src}", dst, 1, 12


def target(arm):
    return BASE if arm == "reuse" else FREE


def timed(row, arm):
    require(arm in ARMS and row in panel(True), "invalid release panel")
    u, *later = [item[0] for item in ops(row)]
    seq = [FIRST, u]
    for i in range(0, row.gap, 16):
        seq.append(f"s_nop {min(row.gap - i, 16) - 1}")
    seq.extend(later[: row.before_cut])
    later = later[row.before_cut :]
    seq.append(DRAIN if arm in ("reuse", "free") else NOP)
    if row.window == "release":
        seq.append(LAST)
    seq.extend(loads(row.space, row.words, target(arm)))
    k = row.before_branch
    if k >= 0:
        seq.extend(later[:k])
        seq.extend([f"s_branch {SKIP}"] + [NOP] * SKIP)
        later = later[k:]
    seq.extend(later)
    seq.extend(["s_waitcnt 0", DRAIN])
    if row.window == "tail":
        seq.append(LAST)
    return seq


def program(row, arm):
    seq = [
        f"s_setreg_imm32_b32 {w.MODE}, 2",
        "s_nop 3",
        "s_load_b128 s[4:7], s[0:1], null",
        "s_waitcnt 0",
        "v_lshlrev_b32 v1, 3, v0",
        "v_lshlrev_b32 v2, 5, v0",
        "v_lshlrev_b32 v12, 4, v0",
        "v_lshrrev_b32 v13, 2, v0",
        DRAIN,
        "v_lshlrev_b32 v13, 5, v13",
        DRAIN,
        "global_load_b64 v[4:5], v1, s[6:7]",
        *loads("global", 8, REFERENCE),
        "s_waitcnt vmcnt(0)",
        "ds_store_b128 v12, v[144:147]",
        "ds_store_b128 v12, v[148:151] offset:4096",
        "s_waitcnt lgkmcnt(0)",
        "s_mov_b32 s10, 0x41800000",
        "s_mov_b32 s11, 2.0",
        "s_mov_b32 s12, 1.0",
        f"s_getreg_b32 s8, {w.MODE}",
        "s_mov_b32 s13, 3",
        "1:",
    ]
    # Refresh sources, poison the free slot and reset all accumulators
    # before each warm visit. Mode 2 never depends on a partial wait.
    seq.extend(f"v_mov_b32 v{i}, -1" for i in range(FREE, FREE + 8))
    for base, kind in ((BASE, row.older), (25, "matrix"), (56, row.younger)):
        value = {"matrix": "0x3c003c00", "vector": "1.0", "trans": "0"}[kind]
        seq.extend(f"v_mov_b32 v{i}, {value}" for i in range(base, base + 8))
    for _, dst, _, _ in ops(row):
        seq.extend(f"v_mov_b32 v{i}, 0" for i in range(dst, dst + 8))
    seq.extend(
        [
            DRAIN,
            "s_barrier",
            *timed(row, arm),
            "s_sub_u32 s13, s13, 1",
            "s_cmp_lg_u32 s13, 0",
            "s_cbranch_scc1 1b",
            f"s_getreg_b32 s9, {w.MODE}",
            "v_mov_b32 v3, 0",
        ]
    )
    checks = {dst + i: f"s{sgpr}" for _, dst, n, sgpr in ops(row) for i in range(n)}
    checks.update({target(arm) + i: f"v{REFERENCE + i}" for i in range(row.words)})
    for dst, expected in checks.items():
        seq.extend(
            [f"v_xor_b32 v{dst}, {expected}, v{dst}", f"v_or_b32 v3, v3, v{dst}"]
        )
    seq.extend(["v_mov_b32 v6, v3", "v_mov_b32 v7, v0"])
    seq.extend(f"v_mov_b32 v{i}, s{j}" for i, j in enumerate((14, 15, 8, 9), 8))
    return seq + [
        DRAIN,
        "global_store_b128 v2, v[4:7], s[4:5]",
        "global_store_b128 v2, v[8:11], s[4:5] offset:16",
        "s_waitcnt_vscnt null, 0",
        "s_endpgm",
    ]


def verify_hazards(seq, row, arm):
    """Track timed live VGPRs independently of the generator.

    Single-assignment VALUs, immutable inputs and one memory burst.
    Treat any read or write still in flight as a conflict with an
    overlapping destination. Self-accumulation is internal to one op.
    """
    reads, writes, pending, returned = set(), set(), set(), set()
    values = 0

    def regs(arg):
        match = re.fullmatch(r"v(?:([0-9]+)|\[([0-9]+):([0-9]+)\])", arg)
        require(match, "invalid VGPR")
        word, lo, hi = match.groups()
        start, end = int(word or lo), int(word or hi)
        require(0 <= start <= end < VGPRS, "VGPR range")
        return set(range(start, end + 1))

    require(seq[0] == FIRST and seq.count(LAST) == 1, "bad markers")
    stop = seq.index(LAST)
    require(
        seq[stop + 1].startswith("ds_load")
        if row.window == "release"
        else stop == len(seq) - 1,
        "bad stop position",
    )
    branch_count = 0
    for i, line in enumerate(seq):
        if line in (FIRST, LAST) or line.startswith("s_nop "):
            continue
        if line == DRAIN:
            reads.clear()
            writes.clear()
            continue
        if line == "s_waitcnt 0":
            pending.clear()
            continue
        op, args = line.split(" ", 1)
        if op == "s_branch":
            branch_count += 1
            require(
                values == 1 + row.before_cut + row.before_branch
                and args == str(SKIP)
                and seq[i + 1 : i + 1 + SKIP] == [NOP] * SKIP
                and seq[i + 1 + SKIP].startswith("v_"),
                "invalid branch",
            )
            continue
        dst, *src = args.split(", ")
        output = regs(dst)
        require(not output & (reads | writes | returned), "unretired VGPR conflict")
        if op in KINDS.values():
            inputs = set().union(*(regs(v) for v in src))
            require(
                not inputs & (writes | pending | returned), "invalid timed consumption"
            )
            base = 42 if not values else 74 + 8 * (values - 1)
            kind = row.older if not values else row.younger
            length = 8 if kind == "matrix" else 1
            require(
                op == KINDS[kind]
                and output == set(range(base, base + length))
                and (BASE if not values else 56) in inputs,
                "wrong arithmetic",
            )
            values += 1
            reads.update(inputs)
            writes.update(output)
        else:
            require(
                values == 1 + row.before_cut
                and line in loads(row.space, row.words, target(arm)),
                "invalid load",
            )
            require(not writes.intersection({12, 13}), "address hazard")
            pending.update(output)
            returned.update(output)
    require(
        branch_count == int(row.before_branch >= 0)
        and values == (1 if row.window == "release" else 1 + DEPTH),
        "incorrect counts",
    )
    require(
        returned == set(range(target(arm), target(arm) + row.words)),
        "incomplete coverage",
    )
    require(not (reads or writes or pending), "missing drain")


def verify(rows, waves, isa, notes, symbols, rodata):
    programs = [program(r, a) for r in rows for a in ARMS]
    for i, seq in enumerate(programs):
        seq.remove("1:")
        start = seq.index(FIRST)
        require(seq[start - 2 : start] == [DRAIN, "s_barrier"], "missing setup drain")
        verify_hazards(
            seq[start : seq.index("s_sub_u32 s13, s13, 1")], rows[i // 4], ARMS[i % 4]
        )
    jumps = []

    def normalize(m):
        pc, word = (int(s, 16) for s in m.groups())
        delta = (word & 65535) - 65536
        require(word >> 16 == 0xBFA2 and -32768 <= delta < 0, "invalid warm branch")
        jumps.append(pc + 4 + delta * 4)
        return f"s_cbranch_scc1 1b // {pc:x}: {word:08x}"

    isa = re.sub(
        r"(?m)^\s*s_cbranch_scc1 [^\n]*?//\s*([a-fA-F0-9]+):\s*([a-fA-F0-9]{8})[ \t]*<probe\d+\+0x[0-9a-f]+>[ \t]*$",
        normalize,
        isa,
    )
    dest = [
        int(loc, 16)
        for loc in re.findall(r"v_mov_b32_e32 v64, -1\s*//\s*([a-fA-F0-9]+):", isa)
    ]
    require(jumps == dest and len(jumps) == len(programs), "wrong warmup target")
    isa = re.sub(
        r"(?m)(s_branch \d+\s*//\s*[a-fA-F0-9]+:\s*[a-fA-F0-9]{8})[ \t]*<probe\d+\+0x[0-9a-f]+>[ \t]*$",
        r"\1",
        isa,
    )
    records = w.verify_programs(programs, waves, VGPRS, isa, notes, symbols, rodata)
    for i, r in enumerate(rows):
        reuse, free, opened, aa = records[4 * i : 4 * i + 4]
        require(opened == aa, "broken A/A")
        require(
            [(a, b) for a, b in zip(free, opened, strict=True) if a != b]
            == [(0xBF880F9F, 0xBF800000)],
            "wrong wait contrast",
        )
        for code in [reuse, free, opened, aa]:
            require(
                code[:2] == [0xB980081A, 2]
                and code.count(0xB88E981D) == code.count(0xB88F981D) == 1,
                "clock or Mode 2 encoding",
            )
            jumps = [j for j, x in enumerate(code) if x >> 16 == 0xBFA0]
            require(len(jumps) == int(r.before_branch >= 0), "missing branch")
            for j in jumps:
                require(
                    code[j : j + SKIP + 1] == [0xBFA00000 | SKIP] + [0xBF800000] * SKIP
                    and j + SKIP + 1 < code.index(0xB88F981D),
                    "branch displacement",
                )
        begin, end = free.index(0xB88E981D), free.index(0xB88F981D)
        require(
            reuse.index(0xB88E981D) == begin and reuse.index(0xB88F981D) == end,
            "timed PC drift",
        )
        require(
            sum(x != y for x, y in zip(reuse[begin:end], free[begin:end], strict=True))
            == (0 if r.window == "release" else len(list(chunks(r.words)))),
            "wrong alias contrast",
        )


def compile_panel(folder, rows, waves):
    return w.compile_source(
        folder,
        w.render((program(r, a) for r in rows for a in ARMS), waves, VGPRS),
        lambda *args: verify(rows, waves, *args),
    )


def analyze(lines, rows, waves, samples):
    orders = cost.plan(len(rows), samples)
    data = cost.inspect(lines, orders, waves)[cost.WARM :]
    orders = orders[cost.WARM :]
    results = []
    for i, row in enumerate(rows):
        ids = {arm: i * 4 + j for j, arm in enumerate(ARMS)}
        contrasts = {
            a + "_minus_" + b: cost.contrast(data, orders, ids[a], ids[b], 1)
            for a, b in (
                ("reuse", "free"),
                ("free", "open"),
                ("reuse", "open"),
                ("open", "aa"),
            )
        }
        noise = summary([abs(r[ids["open"]] - r[ids["aa"]]) for r in data])
        result = {
            **row._asdict(),
            "waves": waves,
            "ticks": {arm: summary([r[k] for r in data]) for arm, k in ids.items()},
            "paired": contrasts,
            "abs_aa": noise,
        }
        if row.before_branch >= 0:
            ref = rows.index(row._replace(before_branch=-1))
            result["branch_minus_linear"] = {
                arm: summary([r[k] - r[4 * ref + j] for r in data])
                for j, (arm, k) in enumerate(ids.items())
            }
            result["branch_interaction"] = summary(
                [
                    (r[ids["reuse"]] - r[ids["open"]]) - (r[4 * ref] - r[4 * ref + 2])
                    for r in data
                ]
            )
        if row.before_cut:
            linear = row.before_branch < 0
            ref = rows.index(
                row._replace(
                    before_cut=0, before_branch=-1 if linear else row.before_cut
                )
            )
            result["late_minus_early"] = {
                arm: summary([r[k] - r[4 * ref + j] for r in data])
                for j, (arm, k) in enumerate(ids.items())
            }
        results.append(result)
    return results


def write_table(path, results):
    with path.open("x", newline="") as f:
        out = csv.writer(f, delimiter="\t")
        pairs = ("reuse_minus_free", "free_minus_open", "reuse_minus_open")
        out.writerow(
            [
                "waves",
                *Row._fields,
                *ARMS,
                *pairs,
                "abs_aa_p90",
                *("branch_" + a for a in ARMS),
                "branch_interaction",
                *("late_" + a for a in ARMS),
            ]
        )
        for r in results:
            out.writerow(
                [
                    r["waves"],
                    *(r[k] for k in Row._fields),
                    *(r["ticks"][a]["median"] for a in ARMS),
                    *(r["paired"][k]["difference"]["median"] for k in pairs),
                    r["abs_aa"]["p90"],
                    *(
                        r.get("branch_minus_linear", {}).get(a, {}).get("median", "")
                        for a in ARMS
                    ),
                    r.get("branch_interaction", {}).get("median", ""),
                    *(
                        r.get("late_minus_early", {}).get(a, {}).get("median", "")
                        for a in ARMS
                    ),
                ]
            )


def batches(rows):
    # Group all changes to placement or branch position in one module.
    cohorts = {}
    for row in rows:
        key = row._replace(before_cut=0, before_branch=-1)
        cohorts.setdefault(key, []).append(row)
    batch = []
    for group in cohorts.values():
        if len(batch) + len(group) > 128:
            yield batch
            batch = []
        require(len(group) <= 128, "too many arms for the host")
        batch.extend(group)
    if batch:
        yield batch


def run(directory, *, full=False, gpu=False):
    require(type(full) is bool and type(gpu) is bool, "invalid options")
    folder = Path(directory).resolve()
    folder.mkdir()
    rows = list(panel(full))
    samples = cost.WARM + (20 if full else 8)
    host = cost.ROOT / "va_cost.hip"
    exe = folder / "bench"
    subprocess.run(
        [CORE / "bin/hipcc", "--offload-arch=gfx1100", "-O2", host, "-o", exe],
        check=True,
    )
    manifest = {
        "schema": "gfx1100-release-window/1",
        "arch": "gfx1100",
        "mode": 2,
        "tg": 1,
        "full": full,
        "status": "prepared",
        "samples": samples,
        "warmup": cost.WARM,
        "visits": 3,
        "arms": ARMS,
        "unit": "SHADER_CYCLES",
        "depth": DEPTH,
        "skip_dwords": SKIP,
        "device": os.environ.get("HIP_VISIBLE_DEVICES", "default"),
        "sources": {
            p.name: sha(p)
            for p in [
                Path(__file__),
                host,
                exe,
                *[
                    cost.ROOT / (n + ".py")
                    for n in ("va_cost", "witness", "common", "drain", "exposure")
                ],
            ]
        },
        "groups": [],
    }
    # Keep a linear reference and all its branch variants together in a module.
    for wave in (1, 4):
        for j, batch in enumerate(batches(rows)):
            name = f"wave{wave}-{j}"
            path = folder / name
            files = compile_panel(path, batch, wave)
            order = path / "order"
            order.write_text(
                f"{len(batch) * 4} {wave} {samples}\n"
                + "".join(
                    " ".join(map(str, o)) + "\n" for o in cost.plan(len(batch), samples)
                )
            )
            files["order"] = sha(order)
            manifest["groups"].append(
                {
                    "waves": wave,
                    "name": name,
                    "files": files,
                    "profiles": [r._asdict() for r in batch],
                }
            )
    state = folder / "manifest.json"
    state.write_text(json.dumps(manifest, indent=2))
    if not gpu:
        return manifest
    results = []
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest["status"] = "incomplete"
        state.write_text(json.dumps(manifest, indent=2))
        for group in manifest["groups"]:
            path = folder / group["name"]
            require(
                sha(exe) == manifest["sources"]["bench"]
                and all(
                    sha(path / name) == digest
                    for name, digest in group["files"].items()
                ),
                "prepared artifact drift",
            )
            subprocess.run([exe, "--gpu"], cwd=path, check=True)
            raw = path / "ticks"
            group["files"]["ticks"] = sha(raw)
            results.extend(
                analyze(
                    raw.read_text().splitlines(),
                    [Row(**r) for r in group["profiles"]],
                    group["waves"],
                    samples,
                )
            )
    table = folder / "contrasts.tsv"
    write_table(table, results)
    manifest.update(status="measured", results=results, table_sha256=sha(table))
    (folder / "report.json").write_text(json.dumps(manifest, indent=2, allow_nan=False))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.out, full=args.full, gpu=args.gpu)
    print(report["status"], args.out)


if __name__ == "__main__":
    main()
