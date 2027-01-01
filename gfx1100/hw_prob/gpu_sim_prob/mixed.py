"""Independent steady-state LDS, WMMA, hot VMEM and barrier experiments."""

import argparse
import fcntl
import json
import os
from pathlib import Path
from statistics import median
import subprocess
from . import issue_pairs, diversity, common as core, transfer, vmem, lds_sync, dispatch, ingress, schedule_panel

ROOT = Path(__file__).parent
MATRIX = "v_wmma_f32_16x16x16_f16"


def cases(pressure=False):
    if pressure == "issue":
        return [(key, split) for key, split, _ in issue_pairs.panel()]
    if pressure == "diversity":
        return [(key, "holdout") for key, _ in diversity.panel()]
    if pressure in (schedule_panel.NAME, schedule_panel.CONFIRM, schedule_panel.STORES):
        return schedule_panel.cases(pressure)
    if pressure in ingress.PANELS:
        return ingress.cases(pressure)
    if pressure in dispatch.PANELS:
        return dispatch.cases(pressure)
    if pressure in lds_sync.PANELS:
        return list(lds_sync.cases(pressure))
    if pressure == "overlap":
        return list(vmem.overlap_cases())
    if pressure == "vmem":
        return list(vmem.cases())
    if pressure == "unseen":
        return [(key, "holdout") for key in transfer.unseen()]
    if pressure == "publication":
        return [
            (
                k,
                "holdout"
                if k.split("/")[1] in ("bf16", "exp") or k.split("/")[2] == "3"
                else "train",
            )
            for k in transfer.publication()
        ]
    if pressure == "execution":
        return [
            (
                key,
                "holdout"
                if key.split("/")[1] in ("max", "sqrt") or key.split("/")[2] == "2"
                else "train",
            )
            for key in transfer.execution()
        ]
    if pressure in ("transfer", "unrolled"):
        return [(key, "holdout") for key in transfer.panel(pressure == "unrolled")]
    if pressure in ("lengths", "odd"):
        return [
            ("D" * cut + "M" * count + "D" * (n - cut) + "M" * (9 - count) + end, "holdout")
            for n in ((7, 9, 11) if pressure == "odd" else (6, 8, 10, 12))
            for count in ((2, 4) if pressure == "odd" else (1, 3, 5))
            for end in ("", "TB")
            for cut in range(1, n)
        ]
    if pressure == "cuts":
        return [
            (
                "D" * cut + "M" * count + "D" * (12 - cut) + "M" * (9 - count) + "TB",
                "holdout" if cut % 2 else "train",
            )
            for pad in range(4)
            for count in (1, 2)
            for cut in (range(1, 12) if pad % 2 == 0 else range(11, 0, -1))
        ]
    if pressure == "sync":
        return [
            (op * n + end, "train" if n in (4, 8, 12) else "holdout")
            for op in "DS"
            for n in (4, 8, 12, 3, 7, 11)
            for end in ("", "T", "TT", "TB", "TTB", "TBT", "TBB")
        ]
    if pressure:
        panel = []
        for n in (2, 4, 6, 8, 10, 12, 5, 9):
            split = "holdout" if n in (5, 9) else "train"
            for op in "DWS":
                for suffix in ("", "TB"):
                    panel.append((op * n + suffix, split))
        for cut in (0, 3, 6, 9, 12, 2, 7, 10):
            split = "holdout" if cut in (2, 7, 10) else "train"
            a, b = "D" * cut, "D" * (12 - cut)
            for pattern in (
                a + "M" + b + "M" * 8,
                a + "GG" + b + "W" * 6 + "M" * 9 + "V",
                a + "GG" + b + "M" * 9 + "V",
                "D" * 12 + "W" * (cut // 2) + "GG" + "W" * (6 - cut // 2) + "M" * 9 + "V",
            ):
                if not any(key == pattern for key, _ in panel):
                    panel.append((pattern, split))
        for n in (0, 3, 6, 9, 1, 5, 8):
            split = "holdout" if n in (1, 5, 8) else "train"
            for gap in ("GG", "GGV", "GGH"):
                pattern = "D" * 12 + "M" * n + gap + "W" * 6 + "M" * (9 - n) + "TBV"
                panel.append((pattern, split))
        for n in (2, 4, 6, 8, 10, 3, 5, 7, 9):
            split = "holdout" if n % 2 else "train"
            panel.append(("D" * n + "MM" + "D" * (12 - n) + "M" * 7 + "TB", split))
        return panel

    # Independent panels. A full drain ends each iteration. Odd lengths, cuts
    # and combined paths are held apart from the calibration sweep.
    train = ["", "M" * 9] + [op * n for op in "DW" for n in (1, 4, 8, 12)]
    train += ["D" * 12 + "M" * i + "W" * 6 + "M" * (9 - i) + "TB" for i in (0, 3, 6, 9)]
    train += ["D" * 6 + "M" * i + "D" * 6 + "M" * (9 - i) for i in (1, 4, 8)]
    train += ["G" * 4 + "V", "D" * 8 + "G" * 4 + "V", "G" * 4 + "D" * 8 + "V"]
    train += ["D" * n + "W" * w + "M" * 9 for n in (0, 4, 8, 12) for w in (1, 3, 6, 9)]
    train += ["D" * n + "M" * 9 for n in (1, 4, 8, 12)]
    train += ["D" * n + "W" * w + "M" * 9 for n in (0, 4, 8, 12) for w in (2, 4, 5)]
    train += ["D" * n + "S" * w + "M" * 9 for n in (0, 4, 8, 12) for w in (1, 2, 3, 6)]
    test = [op * n for op in "DW" for n in (3, 7, 11)]
    test += ["D" * 12 + "M" * i + "W" * 6 + "M" * (9 - i) + "TB" for i in (1, 5, 8)]
    test += ["D" * 6 + "M" * i + "D" * 6 + "M" * (9 - i) for i in (2, 5, 7)]
    test += [
        "D" * 6 + "W" * 4 + "G" * 3 + "M" * 7 + "TBV",
        "G" * 3 + "M" * 6 + "D" * 8 + "V",
        "D" * 10 + "G" * 2 + "V",
        "D" * 8 + "M" * 5 + "TB" + "D" * 4 + "M" * 4,
    ]
    test += ["D" * n + "W" * w + "M" * 9 for n in (2, 6, 10) for w in (2, 5, 8)]
    test += ["D" * n + "S" * w + "M" * 9 for n in (2, 6, 10) for w in (2, 5, 8)]
    return [(x, "train") for x in train] + [(x, "holdout") for x in test]


def body(pattern):
    counts = dict.fromkeys("DMWGSA", 0)
    if pattern.startswith(("ingress/","ingress-bf16/")):
        yield from ingress.instructions(pattern)
        pattern = ""
    if pattern.startswith("dispatch/"):
        yield from dispatch.instructions(pattern)
        pattern = ""
    if pattern.startswith("lds/"):
        yield from lds_sync.instructions(pattern)
        pattern = ""
    if pattern.startswith("overlap/"):
        yield from vmem.overlap_body(pattern)
        pattern = ""
    if pattern.startswith("vmem/"):
        yield from vmem.body(pattern)
        pattern = ""
    if pattern.startswith("issue/"):
        yield from next(seq for key, _, seq in issue_pairs.panel() if key == pattern)
        pattern = ""
    if pattern.startswith("diversity/"):
        yield from dict(diversity.panel())[pattern]
        pattern = ""
    if pattern.startswith("unseen/"):
        yield from transfer.unseen()[pattern]
        pattern = ""
    if pattern.startswith("publication/"):
        yield from transfer.publication()[pattern]
        pattern = ""
    if pattern.startswith("execution/"):
        yield from transfer.execution()[pattern]
        pattern = ""
    if pattern.startswith(("audit/", "unrolled/")):
        yield from transfer.panel(pattern.startswith("unrolled/"))[pattern]
        pattern = ""
    for op in pattern:
        if op in counts:
            i = counts[op]
            counts[op] += 1
        if op == "D":
            yield f"ds_load_b128 v[{56 + i * 4}:{59 + i * 4}], v4 offset:{i * 2048}"
        elif op == "A":
            yield f"v_add_f32_e32 v{104+i}, v8, v9"
        elif op == "L":
            yield "s_add_u32 s31, s40, 1"
        elif op == "W":
            yield f"ds_store_b128 v4, v[8:11] offset:{32768 + i * 2048}"
        elif op == "S":
            b = 8 + 4 * i
            yield f"ds_store_b128 v4, v[{b}:{b + 3}] offset:{32768 + i * 2048}"
        elif op == "M":
            yield f"{MATRIX} v[{112 + i * 8}:{119 + i * 8}], v[16:23], v[24:31], v[{112 + i * 8}:{119 + i * 8}]"
        elif op == "G":
            yield f"global_load_b128 v[{40 + i * 4}:{43 + i * 4}], v5, s[36:37] offset:{i * 512}"
        else:
            yield {
                "H": "s_waitcnt vmcnt(1)",
                "V": "s_waitcnt vmcnt(0)",
                "T": "s_waitcnt lgkmcnt(0)",
                "B": "s_barrier",
            }[op]
    yield from [
        "s_waitcnt lgkmcnt(0)",
        "s_mov_b32 s30, 1",
        "s_sub_u32 s40, s40, 1",
        "s_cmp_gt_u32 s40, 0",
        "s_cbranch_scc1 .Lwindow",
    ]


def generate(waves, pressure=False, *, runtime_phase=False):
    if runtime_phase:
        core.require(pressure == "ingress-phase" and waves == 4, "invalid phase control")
    param = ",unsigned mask" if runtime_phase else ""
    operand = ', [mask]"s"(mask)' if runtime_phase else ""
    code = [
        f"constexpr int waves={waves}, cases={len(cases(pressure))};",
        'extern "C" __global__ void mixed_loop(unsigned *ticks,const unsigned *input,unsigned n' + param + ') {',
        "unsigned start,end;",
    ]
    if pressure in ingress.PANELS:
        code.insert(0,"#define SAVE_PHASE 1")
    if runtime_phase:
        code.insert(0, "#define RUNTIME_PHASE 1")
    clobber = ",".join(f'"v{i}"' for i in range(4, 184))
    for j, (pattern, _) in enumerate(cases(pressure)):
        seq = [
            "s_mov_b32 s40, %[n]",
            "s_mov_b64 s[36:37], %[base]",
            "v_lshlrev_b32 v4, 4, %[tid]",
            "v_mov_b32 v5, v4",
        ]
        if pressure in (*dispatch.PANELS,*ingress.PANELS):
            shift = int(pattern.split("/")[1]).bit_length() - 1
            seq[2] = f"v_lshlrev_b32 v4, {shift}, %[tid]"
            seq[3] = "v_lshlrev_b32 v5, 4, %[tid]"
        if pressure in ("vmem", "overlap", *lds_sync.PANELS):
            shift = int(pattern.split("/")[1]).bit_length() - 1
            seq[-1] = f"v_lshlrev_b32 v5, {shift}, %[tid]"
        seq += [f"v_mov_b32 v{i}, 0" for i in [*range(8, 56), *range(112, 184)]]
        if pattern.startswith("lds/"):
            seq += [f"ds_store_b128 v4, v[8:11] offset:{i * 2048}" for i in (12, 13)]
        base = "v5" if pressure in (*dispatch.PANELS,*ingress.PANELS) else "v4"
        seq += [f"ds_store_b128 {base}, v[8:11] offset:{i * 2048}" for i in range(24 if pressure in ingress.PANELS else 12)]
        seq += [
            "s_waitcnt lgkmcnt(0)",
            "s_barrier",
            "s_getreg_b32 %[start], hwreg(HW_REG_SHADER_CYCLES)",
            ".Lwindow:",
        ]
        if pressure in ("cuts", "lengths", "odd", schedule_panel.NAME, schedule_panel.CONFIRM, schedule_panel.STORES, *dispatch.PANELS):
            # Align outside the timed region. The first measured instruction
            # follows a four-byte clock read. Check emitted PCs through ATT.
            seq[-2:-2] = [".p2align 7"] + ["s_nop 0"] * ((j // 22) * 4 if pressure == "cuts" else 0)
        if pressure in ingress.PANELS:
            seq[-2:-2] = ingress.preclock(pattern, runtime_phase=runtime_phase)
        seq += list(body(pattern))
        last = 112 + max(pattern.count("M") - 1, 0) * 8
        if pressure in ingress.PANELS:
            last=152+8*(pattern.count("M")-1)
        if pattern.startswith("lds/") and "M" in pattern:
            last = 24 + ((pattern.count("M") - 1) % 4) * 8
        seq += [
            f"v_readfirstlane_b32 s31, v{last}",
            "s_getreg_b32 %[end], hwreg(HW_REG_SHADER_CYCLES)",
        ]
        code.append("asm volatile(")
        code.extend(f'"{line.replace(".Lwindow", f".Lwindow{j}_%=")}\\n"' for line in seq)
        code.append(
            ': [start]"=&s"(start), [end]"=&s"(end) : [tid]"v"(threadIdx.x), [base]"s"(input+8192*blockIdx.x), [n]"s"(n)' + operand + ' : "memory","scc","s30","s31","s36","s37","s40",'
            + clobber
            + ");"
        )
        code.append(
            f"if(threadIdx.x%32==0) ticks[{j}*48*waves+blockIdx.x*waves+threadIdx.x/32]=(end-start)&0xfffff;"
        )
        if pressure in ingress.PANELS:
            code.append(f"if(threadIdx.x%32==0) ticks[(cases+{j})*48*waves+blockIdx.x*waves+threadIdx.x/32]=start&0xfffff;")
    return "\n".join(code + ["}"])


def analyze(path, waves, pressure=False):
    lo, mid, hi = (64, 192, 320) if pressure else (16, 40, 64)
    span = hi - lo
    table = {}
    phases = {}
    if pressure in ingress.PANELS:
        core.require(waves==4, "phase data requires four waves")
    for line in path.read_text().splitlines():
        n, j, *vals = map(int, line.split())
        if pressure in ingress.PANELS:
            count=48*waves*len(cases(pressure))
            vals,starts=vals[:count],vals[count:]
            core.require(len(starts)==count and all(0<=v<1048576 for v in starts),"phase samples")
            phases[n,j]=starts
        core.require(
            len(vals) == 48 * waves * len(cases(pressure))
            and min(vals) > 0
            and max(vals) < 524288
            and (n, j) not in table,
            "incomplete or ambiguous clock samples",
        )
        table[n, j] = [median(vals[i : i + 48 * waves]) for i in range(0, len(vals), 48 * waves)]
    core.require(
        set(table) == {(n, j) for n in (lo, mid, hi) for j in range(6)}, "incomplete panel"
    )
    rows = []
    for i, (pattern, split) in enumerate(cases(pressure)):
        points = [[table[n, j][i] for j in range(1, 6)] for n in (lo, mid, hi)]
        a, b, c = map(median, points)
        slopes = [(z - x) / span for x, z in zip(points[0], points[2])]
        value = median(slopes)
        core.require(value > 0, "invalid clock slope")
        rows.append(
            dict(
                pattern=pattern,
                split=split,
                points=points,
                sclk=value,
                stable=max(
                    abs(t / value - 1) for t in [*slopes, 2 * (b - a) / span, 2 * (c - b) / span]
                )
                <= 0.05,
                source=".Lwindow:\n" + "\n".join(body(pattern)),
            )
        )
    if phases:
        for i,row in enumerate(rows):
            diffs=[]
            for (_,j),starts in phases.items():
                if j:
                    for a in range(i*192,(i+1)*192,4):
                        diffs.extend(((starts[b+1]-starts[b]+524288)%1048576)-524288 for b in (a,a+2))
            diffs.sort()
            row["phase_quantiles"]=[diffs[int(q*len(diffs))] for q in (.1,.5,.9)]
    return rows


def trace(out, exe, rows, *, env=None):
    target = out / "att"
    cmd = [
        core.CORE / "bin/rocprofv3",
        "--att",
        "--att-simd-select",
        "0",
        "--att-target-cu",
        "1",
        "--att-library-path",
        core.CORE / "lib",
        "--att-shader-engine-mask",
        "63",
        "--kernel-include-regex",
        "^mixed_loop$",
        "--kernel-iteration-range",
        "[2-2]",
        "-d",
        target,
        "--",
        exe,
        out / "att_ticks",
    ]
    with (out / "trace.log").open("w") as log:
        subprocess.run(cmd, stdout=log, stderr=log, check=True, env=env)
    files = sorted(target.rglob("se*_wv*.json"))
    core.require(
        [f.name.split("_")[0] for f in files] == [f"se{i}" for i in range(6)], "missing SE"
    )
    gaps = [[] for _ in rows]
    for path in files:
        data = json.loads(path.read_text())
        inst = data["wave"]["instructions"]
        core.require(data["num_insts"] == data["num_stitched"] == len(inst), "partial wave")
        table = {
            r[2]: r[0].split()[0]
            for r in json.loads((path.parent / "code.json").read_text())["code"]
            if r[0].strip()
        }
        pcs = {
            r[2]: r[5]
            for r in json.loads((path.parent / "code.json").read_text())["code"]
            if r[0].strip()
        }
        events = [(table[line], t + stall) for t, _, stall, _, line in inst]
        markers = [j for j, (op, _) in enumerate(events) if op == "s_getreg_b32"]
        core.require(len(markers) == 2 * len(rows), "bad marker count")
        for i, row in enumerate(rows):
            pc = pcs[inst[markers[2 * i] + 1][-1]]
            core.require(row.setdefault("pc", pc) == pc, "SE disagree on entry PC")
            seq = events[markers[2 * i] + 1 : markers[2 * i + 1]]
            ops = [x.split()[0] for x in body(row["pattern"])]
            if row["pattern"].startswith("dispatch/"):
                # LLVM selects the compact encoding for the independent FP32 add.
                ops = ["v_add_f32_e32" if op == "v_add_f32" else op for op in ops]
            core.require(
                [op for op, _ in seq] == ops * 16 + ["v_readfirstlane_b32"], "unexpected loop ISA"
            )
            size = len(ops)
            for start in range(size, 14 * size, size):
                gaps[i].append([seq[j + 1][1] - seq[j][1] for j in range(start, start + size)])
    for row, values in zip(rows, gaps):
        if row["pattern"].startswith(("ingress/","ingress-bf16/")):
            row["att_samples"]=values
        row["att_gap_ticks"] = [median(c) for c in zip(*values)]
    return {f.name: core.sha(f) for f in files + [files[0].parent / "code.json", out / "att_ticks"]}


def collect(out, waves, att, pressure=False):
    if pressure in ingress.PANELS:
        core.require(waves==4 and att, "ingress requires four waves and ATT")
    out.mkdir()
    (out / "loops.inc").write_text(generate(waves, pressure))
    exe = out / "bench"
    host = ROOT / ("issue_pairs.hip" if pressure == "issue" else "mixed.hip")
    subprocess.run(
        [
            core.CORE / "bin/hipcc",
            "-O2",
            "--offload-arch=gfx1100",
            "-I",
            out,
            host,
            "-o",
            exe,
        ],
        check=True,
    )
    subprocess.run([exe, out / "ticks"] + (["long"] if pressure and pressure != "issue" else []), check=True)
    results = dict(
        waves=waves,
        rows=analyze(out / "ticks", waves, pressure),
        iterations=[64, 192, 320] if pressure else [16, 40, 64],
        hashes={
            f.name: core.sha(f)
            for f in [Path(__file__), host, out / "loops.inc", exe, out / "ticks"]
        },
    )
    if pressure == "issue":
        results["hashes"]["issue_pairs.py"] = core.sha(ROOT / "issue_pairs.py")
    if pressure == "diversity":
        results["hashes"]["diversity.py"] = core.sha(ROOT / "diversity.py")
    if pressure in ("transfer", "unrolled", "execution", "publication", "unseen"):
        results["hashes"]["transfer.py"] = core.sha(Path(transfer.__file__))
    if pressure in ("vmem", "overlap"):
        results["hashes"]["vmem.py"] = core.sha(Path(vmem.__file__))
    if pressure in lds_sync.PANELS:
        results["hashes"]["lds_sync.py"] = core.sha(Path(lds_sync.__file__))
    if pressure in dispatch.PANELS:
        results["hashes"]["dispatch.py"] = core.sha(Path(dispatch.__file__))
    if pressure in (schedule_panel.NAME, schedule_panel.CONFIRM, schedule_panel.STORES):
        results["hashes"]["schedule_panel.py"] = core.sha(Path(schedule_panel.__file__))
    if pressure in ingress.PANELS:
        results["hashes"]["ingress.py"]=core.sha(Path(ingress.__file__))
    if att:
        results["att"] = trace(out, exe, results["rows"])
    if pressure in ("cuts", "lengths", "odd", schedule_panel.NAME, schedule_panel.CONFIRM, schedule_panel.STORES, *dispatch.PANELS, *ingress.PANELS):
        core.require(
            att
            and all(
                r["pc"] % 128 == 4 + (16 * (i // 22) if pressure == "cuts" else 0)
                for i, r in enumerate(results["rows"])
            ),
            "unexpected loop alignment",
        )
    (out / "mixed.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gpu", required=True, action="store_true")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--waves", choices=[1, 2, 4], type=int, default=4)
    p.add_argument("--att", action="store_true")
    panels = p.add_mutually_exclusive_group()
    panels.add_argument("--pressure", action="store_true")
    panels.add_argument("--sync", action="store_const", const="sync", dest="pressure")
    panels.add_argument("--cuts", action="store_const", const="cuts", dest="pressure")
    panels.add_argument("--lengths", action="store_const", const="lengths", dest="pressure")
    panels.add_argument("--odd", action="store_const", const="odd", dest="pressure")
    panels.add_argument("--transfer", action="store_const", const="transfer", dest="pressure")
    panels.add_argument("--unrolled", action="store_const", const="unrolled", dest="pressure")
    panels.add_argument("--execution", action="store_const", const="execution", dest="pressure")
    panels.add_argument("--publication", action="store_const", const="publication", dest="pressure")
    panels.add_argument("--diversity", action="store_const", const="diversity", dest="pressure")
    panels.add_argument("--unseen", action="store_const", const="unseen", dest="pressure")
    panels.add_argument("--vmem", action="store_const", const="vmem", dest="pressure")
    panels.add_argument("--overlap", action="store_const", const="overlap", dest="pressure")
    panels.add_argument("--lds-sync", choices=lds_sync.PANELS, dest="pressure")
    panels.add_argument("--dispatch", choices=dispatch.PANELS, dest="pressure")
    panels.add_argument("--ingress", choices=ingress.PANELS, dest="pressure")
    panels.add_argument("--scheduling", action="store_const", const=schedule_panel.NAME, dest="pressure")
    panels.add_argument("--scheduling-confirm", action="store_const", const=schedule_panel.CONFIRM, dest="pressure")
    panels.add_argument("--store-splits", action="store_const", const=schedule_panel.STORES, dest="pressure")
    a = p.parse_args()
    if a.pressure in ("cuts", "lengths", "odd", schedule_panel.NAME, schedule_panel.CONFIRM, schedule_panel.STORES, *dispatch.PANELS, *ingress.PANELS) and not a.att:
        p.error("aligned panels require --att for PC verification")
    if a.att and a.waves != 4:
        p.error("--att requires four waves")
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        collect(a.out.resolve(), a.waves, a.att, a.pressure)
