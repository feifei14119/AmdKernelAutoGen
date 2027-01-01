"""Measure the pinned four-wave GEMM core loop with same-CO clocks and ATT."""

import contextlib
import itertools
import json
import subprocess
import sys
from pathlib import Path
from statistics import median

from ..common import CORE, LLVM, require, sha

FIXTURE = Path(__file__).with_name("prefix6.s")
SOURCE = "abfd6b629abd1ab14702942e362af43c3344526ff2c0102c556277a812698685"
BASE = "c60d530468080925ea36a61d5ab300db7467a580968e0f9af26feef840a39b88"


def stamp(i):
    return f"    s_getreg_b32 s{i}, hwreg(HW_REG_SHADER_CYCLES)\n"


def real(i):
    return f"    s_sendmsg_rtn_b64 s[{i}:{i + 1}], sendmsg(MSG_RTN_GET_REALTIME)\n    s_waitcnt lgkmcnt(0)\n"


def instrument(src, entry=".Lquad129", exit_label=".Ldone129"):
    head, body = src.split(f"{entry}:\n")
    body, tail = body.split(f"{exit_label}:\n")
    markers = ""
    before = real(32) + "".join(f"    s_mov_b32 s{i}, 0\n" for i in range(35, 40)) + stamp(34)
    if entry.startswith(".Lpair"):
        # Move one 8-byte prologue load to an out-of-line clock stub. Keep
        # the entire loop at its original PC including any experimental padding.
        prefix, load = head.rsplit("    ds_load_b128 ", 1)
        operands, padding = load.split("\n", 1)
        require(not padding.replace("    s_nop 0\n", ""), "unexpected prologue")
        head = prefix + "    s_branch .Lclock_stub\n    s_nop 0\n" + padding
        stub = ".Lclock_stub:\n    ds_load_b128 " + operands + "\n" + before
        tail = tail.replace(".Lend:\n", stub + f"    s_branch {entry}\n.Lend:\n")
        before = ""
    last = 240
    after = f"    v_readfirstlane_b32 s41, v{last}\n" + stamp(40) + real(42)
    write = """    s_add_u32 s8, s8, 1769472
    s_addc_u32 s9, s9, 0
    s_mul_i32 s30, s2, 128
    v_add_nc_u32 v25, s30, v0
    v_mul_lo_u32 v25, 48, v25
"""
    for i in range(12):
        write += (
            f"    v_mov_b32 v26, s{32 + i}\n    global_store_b32 v25, v26, s[8:9] offset:{i * 4}\n"
        )
    text = (
        head
        + before
        + f"{entry}:\n"
        + markers
        + body
        + f"{exit_label}:\n"
        + after
        + tail.replace("    s_waitcnt_vscnt", write + "    s_waitcnt_vscnt")
    )
    return text.replace("next_free_sgpr 32", "next_free_sgpr 45").replace(
        ".sgpr_count: 32", ".sgpr_count: 45"
    )


def build(d, text):
    (d / "kernel.s").write_text(text)
    subprocess.run(
        [
            LLVM / "clang",
            "-target",
            "amdgcn-amd-amdhsa",
            "-mcpu=gfx1100",
            "-c",
            "kernel.s",
            "-o",
            "kernel.o",
        ],
        cwd=d,
        check=True,
    )
    subprocess.run([LLVM / "ld.lld", "-shared", "kernel.o", "-o", "kernel.co"], cwd=d, check=True)
    return d / "kernel.co"


def run(d, n, src=None, labels=(), trace=True):
    if src is None:
        src = FIXTURE.read_text()
    sym = src.split(".globl ")[1].split()[0]
    variant = d / f"light-0-{n}"
    variant.mkdir()
    co = build(variant, instrument(src, *labels))
    cmd = [d / "host", d / "kernel.co", co, sym, "gemm", str(n)]
    with (variant / "plain").open("w") as out:
        subprocess.run([*cmd, "2" if labels else "0"], stdout=out, check=True)
    if not trace:
        return
    for t in range(1):
        target = variant / f"att{t}"
        target.mkdir()
        with (target / "timers").open("w") as out:
            subprocess.run(
                [
                    CORE / "bin/rocprofv3",
                    "--att",
                    "--att-simd-select",
                    "0",
                    "--att-target-cu",
                    "1",
                    "--att-library-path",
                    CORE / "lib",
                    "--att-shader-engine-mask",
                    "63",
                    "--kernel-include-regex",
                    "^" + sym + "$",
                    "--kernel-iteration-range",
                    "[2-2]",
                    "-d",
                    target,
                    "--",
                    *cmd,
                    "1",
                ],
                stdout=out,
                check=True,
            )


def delta(b, a):
    return (b - a) & 0xFFFFF


def decode(path, n):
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

    require([reg for reg, t in markers] == ["s34,", "s40,"], "clock markers")
    times = [t for reg, t in markers]
    require(all(a < b for a, b in itertools.pairwise(times)), "marker order")
    body = [(op, t) for op, t in events if times[0] < t < times[-1]]
    matrix = [(op, t) for op, t in body if op.startswith("v_wmma_")]

    require(
        len(matrix) == 18 * n
        and all(op.startswith("v_wmma_f32_16x16x16_f16 ") for op, t in matrix),
        "wrong GEMM",
    )
    return dict(se=obj["name"], markers=times, sha256=sha(path))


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


def stats(frames):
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
    return out


def collect(d):
    d.mkdir()

    require(
        sha(FIXTURE) == SOURCE and sha(build(d, FIXTURE.read_text())) == BASE,
        "fixture mismatch",
    )
    subprocess.run(
        [
            CORE / "bin/hipcc",
            "-O2",
            "--offload-arch=gfx1100",
            Path(__file__).with_name("clock_host.cpp"),
            "-o",
            d / "host",
        ],
        check=True,
    )
    rows = {}

    for n in [20, 36, 52]:
        with contextlib.redirect_stdout(sys.stderr):
            run(d, n)
        path = d / f"light-0-{n}"
        a = path / "att0"
        co = sha(path / "kernel.co")
        require(
            co in {sha(f) for f in a.rglob("*.out")}
            and len(list(a.glob("ui_output_agent_*_dispatch_5"))) == 1,
            "ATT code or dispatch",
        )
        traces = [decode(f, n) for f in sorted(a.rglob("se*_wv*.json"))]
        require([t["se"] for t in traces] == [f"SE{i}" for i in range(6)], "incomplete SEs")
        frames = read_frames(path / "plain", 10)[3:]
        rows[str(n)] = dict(
            co=co,
            plain_sha=sha(path / "plain"),
            plain=stats(frames),
            repeats=[stats([f])["sclk"] for f in frames],
            traced=stats(read_frames(a / "timers", 1)),
            trace_sha=[t["sha256"] for t in traces],
            att_ticks=median(t["markers"][-1] - t["markers"][0] for t in traces),
        )
    return dict(fixture=SOURCE, host=sha(d / "host"), parent=BASE, rows=rows)
