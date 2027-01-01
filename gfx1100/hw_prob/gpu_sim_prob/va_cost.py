"""Mode 2 VA cut contrasts on independent streams. CPU preparation by default."""

import argparse
import csv
import fcntl
import json
import os
import random
import re
import subprocess
from itertools import permutations, product
from pathlib import Path
from statistics import median

from . import witness as w
from .common import CORE, require, sha
from .drain import DRAIN, KINDS, summary
from .exposure import WAVES, reg

ROOT = Path(__file__).parent
N = 12
VGPRS = 160
ARMS = ("d0", "d1", "none", "nop")
ONE = DRAIN.replace("(0)", "(1)")
CUT = {"d0": DRAIN, "d1": ONE, "none": None, "nop": "s_nop 0"}
FIRST = f"s_getreg_b32 s14, {w.CLOCK}"
LAST = f"s_getreg_b32 s15, {w.CLOCK}"
WARM = 4


def panel(full):
    kinds = tuple(KINDS)
    mixes = tuple(p for count in (1, 2, 3) for p in permutations(kinds, count))
    if not full:
        mixes = tuple((k,) for k in kinds) + (kinds,)
    return list(product(mixes, (1, 2, 3, 6) if full else (1, 3), (False, True)))


def stream(row):
    """Fixed work and fixed DS density across all cut frequencies.

    Timed outputs are disjoint even between different pipelines. Matrix C
    is immutable. The last destination block is reserved for LDS returns.
    """
    mix, group, ds = row
    require(
        1 <= len(mix) <= 3
        and len(set(mix)) == len(mix)
        and set(mix) <= KINDS.keys()
        and group in (1, 2, 3, 6)
        and type(ds) is bool,
        "unknown profile",
    )
    for i in range(N):
        kind = mix[i % len(mix)]
        op = KINDS[kind]
        dst = 48 + 8 * i
        if kind == "matrix":
            ins = f"{op} {reg(dst, 8)}, v[16:23], v[24:31], v[32:39]"
            result = {j: "s10" for j in range(dst, dst + 8)}
        elif kind == "trans":
            ins = f"{op} v{dst}, v41"
            result = {dst: "s11"}
        else:
            ins = f"{op} v{dst}, v40, v40"
            result = {dst: "s12"}
        memory = None
        if ds:
            memory = f"ds_load_b32 v{144 + i}, v12"
            result[144 + i] = "v4"
        yield ins, memory, result


def timed(row, arm):
    require(arm in ARMS, "unknown wait policy")
    out = []
    for i, (op, mem, _) in enumerate(stream(row), 1):
        out.append(op)
        if i < N and i % row[1] == 0 and CUT[arm]:
            out.append(CUT[arm])
        if mem:
            out.append(mem)
    return out + ["s_waitcnt 0", DRAIN]


def program(row, arm):
    # The setup, start PC and LDS reservation match for every profile.
    seq = [
        f"s_setreg_imm32_b32 {w.MODE}, 2",
        "s_nop 3",
        "s_load_b128 s[4:7], s[0:1], null",
        "s_waitcnt 0",
        "v_lshlrev_b32 v1, 3, v0",
        "v_lshlrev_b32 v2, 5, v0",
        "v_lshlrev_b32 v12, 2, v0",
        DRAIN,
        "global_load_b64 v[4:5], v1, s[6:7]",
        "s_waitcnt vmcnt(0)",
        "ds_store_b32 v12, v4",
        "s_waitcnt lgkmcnt(0)",
    ]
    seq.extend(f"v_mov_b32 v{i}, 0x3c003c00" for i in range(16, 32))
    seq.extend(f"v_mov_b32 v{i}, 0" for i in range(32, 40))
    seq.extend(
        [
            "v_mov_b32 v40, 1.0",
            "v_mov_b32 v41, 0",
            "s_mov_b32 s10, 0x41800000",
            "s_mov_b32 s11, 1.0",
            "s_mov_b32 s12, 2.0",
            f"s_getreg_b32 s8, {w.MODE}",
            "s_mov_b32 s13, 3",
            "1:",
        ]
    )
    # Re-poison before each visit, including the two fetch warmups. The
    # previous visit's LGKM and VA drains precede its backedge.
    seq.extend(f"v_mov_b32 v{i}, -1" for i in range(48, 156))
    seq.extend(
        [
            DRAIN,
            "s_barrier",
            FIRST,
            *timed(row, arm),
            LAST,
            "s_sub_u32 s13, s13, 1",
            "s_cmp_lg_u32 s13, 0",
            "s_cbranch_scc1 1b",
            f"s_getreg_b32 s9, {w.MODE}",
            "v_mov_b32 v3, 0",
        ]
    )
    for _, _, results in stream(row):
        for d, expected in results.items():
            seq.extend([f"v_xor_b32 v{d}, {expected}, v{d}", f"v_or_b32 v3, v3, v{d}"])
    seq.extend(["v_mov_b32 v6, v3", "v_mov_b32 v7, v0"])
    seq.extend(f"v_mov_b32 v{i}, s{j}" for i, j in enumerate((14, 15, 8, 9), 8))
    seq.extend(
        [
            DRAIN,
            "global_store_b128 v2, v[4:7], s[4:5]",
            "global_store_b128 v2, v[8:11], s[4:5] offset:16",
            "s_waitcnt_vscnt null, 0",
            "s_endpgm",
        ]
    )
    return seq


def independent(insns):
    """Prove no RAW, WAW or WAR inside the measured body even with every
    internal wait erased. Sources and addresses are immutable inputs."""
    require(insns[-2:] == ["s_waitcnt 0", DRAIN], "missing tail")
    written = set()
    for t in insns[:-2]:
        if t in (DRAIN, ONE, "s_nop 0"):
            continue
        op, args = t.split(" ", 1)
        dst, *src = args.split(", ")
        if op == KINDS["matrix"]:
            require(src == ["v[16:23]", "v[24:31]", "v[32:39]"], "matrix source drift")
            match = re.fullmatch(r"v\[(\d+):(\d+)\]", dst)
            require(match, "invalid tuple")
            lo, hi = map(int, match.groups())
            require(hi - lo == 7 and 48 <= lo <= hi < 144, "matrix alias")
        else:
            expected = {
                KINDS["vector"]: ["v40", "v40"],
                KINDS["trans"]: ["v41"],
                "ds_load_b32": ["v12"],
            }
            require(
                op in expected and src == expected[op] and re.fullmatch(r"v\d+", dst),
                "source drift",
            )
            lo = hi = int(dst[1:])
            require(
                (144 <= lo < 156) if op == "ds_load_b32" else (48 <= lo < 144),
                "operand alias",
            )
        regs = range(lo, hi + 1)
        require(written.isdisjoint(regs), "repeated destination")
        written.update(regs)


def verify(rows, waves, isa, notes, symbols, rodata):
    """Check the warm loop target before normalizing objdump's symbolic label."""
    programs = [program(r, a) for r in rows for a in ARMS]
    for p in programs:
        p.remove("1:")
        independent(p[p.index(FIRST) + 1 : p.index(LAST)])

    # LLVM prints a signed branch displacement and a kernel-specific label.
    def branch(match):
        loc, word = (int(v, 16) for v in match.groups())
        require(word >> 16 == 0xBFA2, "unexpected conditional branch")
        target = loc + 4 + 4 * ((word & 65535) ^ 32768) - 4 * 32768
        jumps.append(target)
        return f"s_cbranch_scc1 1b // {loc:x}: {word:08x}"

    jumps = []
    norm = re.sub(
        r"(?m)^\s*s_cbranch_scc1 [^\n]*?//\s*([a-fA-F0-9]+):\s*([a-fA-F0-9]{8})[ \t]*<probe\d+\+0x[0-9a-f]+>[ \t]*$",
        branch,
        isa,
    )
    destinations = [
        int(loc, 16)
        for loc in re.findall(
            r"(?m)^\s*v_mov_b32_e32 v48, -1\s*//\s*([a-fA-F0-9]+):", isa
        )
    ]
    require(
        jumps == destinations and len(jumps) == len(programs), "wrong warmup target"
    )
    words = w.verify_programs(programs, waves, VGPRS, norm, notes, symbols, rodata)
    starts = [
        int(loc, 16) % 256
        for loc in re.findall(
            r"s_getreg_b32 s14, hwreg\(HW_REG_SHADER_CYCLES, 0, 20\)\s*//\s*([a-fA-F0-9]+):",
            isa,
        )
    ]
    require(len(starts) == len(programs) and len(set(starts)) == 1, "start alignment")
    for p, record in zip(programs, words, strict=True):
        require(
            record[:2] == [0xB980081A, 2]
            and record.count(0xB88E981D) == record.count(0xB88F981D) == 1
            and record.count(0xBF880F9F) == p.count(DRAIN)
            and record.count(0xBF881F9F) == p.count(ONE),
            "timer or wait encoding",
        )
    references = {}
    for i, r in enumerate(rows):
        x, y, z, nop = words[4 * i : 4 * i + 4]
        require(references.setdefault((r[0], r[2]), z) == z, "A/A machine code drift")
        count = N // r[1] - 1
        delta = [
            (a, b, c) for a, b, c in zip(x, y, nop, strict=True) if a != b or b != c
        ]
        require(
            delta == [(0xBF880F9F, 0xBF881F9F, 0xBF800000)] * count
            and len(x) == len(z) + count,
            "wait binary mismatch",
        )


def compile_panel(folder, rows, waves):
    return w.compile_source(
        folder,
        w.render((program(r, a) for r in rows for a in ARMS), waves, VGPRS),
        lambda *args: verify(rows, waves, *args),
    )


def plan(count, samples, seed=0x56414355):
    """Adjacent arms. Each four-round block balances position and predecessor."""
    require(
        count > 0 and WARM < samples <= 256 and samples % 4 == 0, "incomplete blocks"
    )
    rng = random.Random(seed)
    orders = []
    for _ in range(samples // 4):
        blocks = []
        for k in range(count):
            labels = [4 * k + i for i in range(4)]
            rng.shuffle(labels)
            rows = [[labels[(a + j) % 4] for a in (0, 1, 3, 2)] for j in range(4)]
            rng.shuffle(rows)
            blocks.append(rows)
        for j in range(4):
            rng.shuffle(blocks)
            orders.append([k for block in blocks for k in block[j]])
    return orders


def inspect(lines, orders, waves):
    """Host checks all lanes, here independently check each wave's leader."""
    iterator = iter(lines)
    data = []
    for rep, order in enumerate(orders):
        values = {}
        for k in order:
            line = next(iterator, "")
            fields = list(map(int, line.split()))
            require(
                len(fields) == 3 + waves * 8 and fields[:2] == [rep, k],
                "missing or displaced sample",
            )
            ns = fields[2]
            require(0 < ns < 250000, "unsafe event envelope")
            samples = []
            for lane in range(0, waves * 32, 32):
                i = 3 + lane // 4
                word, tag, bad, tid, start, end, before, after = fields[i : i + 8]
                require(
                    (word, tag, bad, tid, before, after)
                    == (
                        0x35A00000 | (rep << 8) | lane,
                        1 + rep * len(order) + k,
                        0,
                        lane,
                        2,
                        2,
                    ),
                    "stale or incorrect wave",
                )
                elapsed = (end - start) & 0xFFFFF
                require(
                    0 <= start < 1 << 20
                    and 0 <= end < 1 << 20
                    and 0 < elapsed < 1 << 19
                    and elapsed <= 4 * ns,
                    "ambiguous timer",
                )
                samples.append(elapsed)
            require(k not in values, "duplicate sample")
            values[k] = max(samples)
        data.append(values)
    require(next(iterator, None) is None, "trailing records")
    return data


def contrast(data, orders, a, b, cuts):
    delta = [r[a] - r[b] for r in data]
    early = [
        x
        for x, order in zip(delta, orders, strict=True)
        if order.index(a) < order.index(b)
    ]
    late = [
        x
        for x, order in zip(delta, orders, strict=True)
        if order.index(a) > order.index(b)
    ]
    require(len(early) == len(late) > 0 and len(delta) % 4 == 0, "unbalanced order")
    return {
        "difference": summary(delta),
        "per_cut": summary([x / cuts for x in delta]),
        "four_round_means": summary(
            [sum(delta[i : i + 4]) / 4 for i in range(0, len(delta), 4)]
        ),
        "first_median": median(early),
        "second_median": median(late),
        "positive": sum(x > 0 for x in delta),
        "negative": sum(x < 0 for x in delta),
        "ties": delta.count(0),
    }


def analyze(lines, rows, waves, samples):
    orders = plan(len(rows), samples)
    data = inspect(lines, orders, waves)[WARM:]
    orders = orders[WARM:]
    results = []
    for i, (mix, group, ds) in enumerate(rows):
        cuts = N // group - 1
        ids = dict(zip(ARMS, range(4 * i, 4 * i + 4), strict=True))
        pairs = {
            (a + "_minus_" + b): contrast(data, orders, ids[a], ids[b], cuts)
            for a, b in (
                ("d0", "d1"),
                ("d0", "none"),
                ("d1", "none"),
                ("nop", "none"),
                ("d1", "nop"),
            )
        }
        # A/A: same instruction stream, separate code location and launch order.
        other = next(
            j for j, r in enumerate(rows) if r[0] == mix and r[2] == ds and j != i
        )
        noise = summary([abs(v[ids["none"]] - v[4 * other + 2]) for v in data])
        saving = pairs["d0_minus_d1"]
        signal = saving["difference"]
        band = noise["p90"]
        outcome = (
            "inside_aa"
            if -band <= signal["p10"] and signal["p90"] <= band
            else "unresolved"
        )
        if (
            signal["p10"] > band
            and min(saving["first_median"], saving["second_median"]) > 0
        ):
            outcome = "d1_faster"
        if (
            signal["p90"] < -band
            and max(saving["first_median"], saving["second_median"]) < 0
        ):
            outcome = "d1_slower"
        results.append(
            {
                "pipelines": mix,
                "waves": waves,
                "ds": ds,
                "every": group,
                "cuts": cuts,
                "last_before_cuts": [
                    mix[(j - 1) % len(mix)] for j in range(group, N, group)
                ],
                "ticks": {a: summary([r[k] for r in data]) for a, k in ids.items()},
                "paired": pairs,
                "aa_control": other,
                "abs_aa": noise,
                "direction": outcome,
            }
        )
    return results


def write_table(path, results):
    with path.open("x", newline="") as stream:
        out = csv.writer(stream, delimiter="\t")
        out.writerow(
            [
                "mix",
                "ds",
                "waves",
                "every",
                "cuts",
                "direction",
                "D0",
                "D1",
                "none",
                "nop",
                "D0-D1/cut",
                "D1-none/cut",
                "D1-nop/cut",
                "nop-none/cut",
                "abs_AA_p90",
            ]
        )
        for row in results:
            out.writerow(
                [
                    "/".join(row["pipelines"]),
                    int(row["ds"]),
                    row["waves"],
                    row["every"],
                    row["cuts"],
                    row["direction"],
                    *(row["ticks"][a]["median"] for a in ARMS),
                    *(
                        row["paired"][k]["per_cut"]["median"]
                        for k in (
                            "d0_minus_d1",
                            "d1_minus_none",
                            "d1_minus_nop",
                            "nop_minus_none",
                        )
                    ),
                    row["abs_aa"]["p90"],
                ]
            )


def run(directory, *, full=False, gpu=False):
    require(type(full) is bool and type(gpu) is bool, "invalid capture options")
    folder = Path(directory).resolve()
    folder.mkdir()
    rows = panel(full)
    samples = WARM + (24 if full else 8)
    orders = plan(len(rows), samples)
    host = ROOT / "va_cost.hip"
    exe = folder / "bench"
    subprocess.run(
        [CORE / "bin/hipcc", "--offload-arch=gfx1100", "-O2", host, "-o", exe],
        check=True,
    )
    manifest = {
        "schema": "gfx1100-va-cost/1",
        "arch": "gfx1100",
        "mode": 2,
        "tg": 1,
        "status": "prepared",
        "full": full,
        "samples": samples,
        "warmup": WARM,
        "visits": 3,
        "device": os.environ.get("HIP_VISIBLE_DEVICES", "default"),
        "arithmetic_count": N,
        "profiles": rows,
        "arms": ARMS,
        "unit": "SHADER_CYCLES",
        "sources": {
            p.name: sha(p)
            for p in (
                Path(__file__),
                host,
                ROOT / "witness.py",
                ROOT / "common.py",
                ROOT / "drain.py",
                ROOT / "exposure.py",
                exe,
            )
        },
        "groups": [],
    }
    for waves in WAVES if full else (1, 4):
        path = folder / str(waves)
        files = compile_panel(path, rows, waves)
        order = path / "order"
        order.write_text(
            f"{len(rows) * 4} {waves} {samples}\n"
            + "".join(" ".join(map(str, o)) + "\n" for o in orders)
        )
        files["order"] = sha(order)
        manifest["groups"].append({"waves": waves, "files": files})
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
    if not gpu:
        return manifest
    results = []
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for group in manifest["groups"]:
            waves = group["waves"]
            path = folder / str(waves)
            require(
                sha(exe) == manifest["sources"]["bench"]
                and all(
                    sha(path / name) == expected
                    for name, expected in group["files"].items()
                ),
                "prepared artifact drift",
            )
            subprocess.run([exe, "--gpu"], cwd=path, check=True)
            raw = path / "ticks"
            results.extend(analyze(raw.read_text().splitlines(), rows, waves, samples))
            group["files"]["ticks"] = sha(raw)
    table = folder / "contrasts.tsv"
    write_table(table, results)
    manifest.update(status="measured", results=results, table_sha256=sha(table))
    (folder / "report.json").write_text(json.dumps(manifest, indent=2, allow_nan=False))
    return manifest


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--gpu", action="store_true")
    cli.add_argument("--full", action="store_true")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    report = run(args.out, full=args.full, gpu=args.gpu)
    print(report["status"], args.out)
    if args.gpu:
        for label in ("d1_faster", "d1_slower", "inside_aa", "unresolved"):
            print(label, sum(r["direction"] == label for r in report["results"]))


if __name__ == "__main__":
    main()
