"""Same-CO ATT, shader and realtime experiment for the pinned Wave32 GEMM."""

import argparse
import hashlib
import subprocess
from pathlib import Path

from hw_prob.wmma_issue.wmma_issue.selfstudy import catalog, paths

FIXTURE = Path(__file__).resolve().parents[1] / "history/experiments/four_slot/prefix6.s"
SOURCE = "abfd6b629abd1ab14702942e362af43c3344526ff2c0102c556277a812698685"
CORE = Path(paths.CORE)
LLVM = Path(paths.LLVM)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def stamp(i):
    return f"    s_getreg_b32 s{i}, hwreg(HW_REG_SHADER_CYCLES)\n"


def real(i):
    return f"    s_sendmsg_rtn_b64 s[{i}:{i + 1}], sendmsg(MSG_RTN_GET_REALTIME)\n    s_waitcnt lgkmcnt(0)\n"


def instrument(src, kind, n, valu=0):
    head, body = src.split(".Lquad129:\n")
    body, tail = body.split(".Ldone129:\n")
    # Five consecutive quad entry samples. No VALU drain in these intervals.
    markers = "".join(f"    s_mov_b32 s{i}, s{i + 1}\n" for i in range(35, 39)) + stamp(39)
    before = real(32) + stamp(34)
    if kind.startswith("lds_"):
        from hw_prob.wmma_issue.wmma_issue.selfstudy.wmma_lds import body as lds_body
        from hw_prob.wmma_issue.wmma_issue.selfstudy.wmma_lds import patterns

        order = dict(patterns())[kind[4:]]
        # Original prologue publishes slot 1, and v15/v16/v19/v20 match
        # the swizzled address convention. s33 holds the REALTIME high word.
        before = "    s_waitcnt vmcnt(0) lgkmcnt(0)\n"
        before += "".join(f"    v_mov_b32 v{i}, 0x3c003c00\n" for i in range(128, 176))
        before += f"    s_mov_b32 s44, {n}\n    s_barrier\n" + real(32) + stamp(34)
        markers = ""
        body = "".join("    " + op.replace("s33,", "s30,") + "\n" for op in lds_body(order))
        body += "    s_sub_u32 s44, s44, 1\n    s_cmp_gt_u32 s44, 0\n    s_cbranch_scc1 .Lquad129\n"
        a = 240
    elif kind == "light":
        markers = ""
        before = real(32) + "".join(f"    s_mov_b32 s{i}, 0\n" for i in range(35, 40)) + stamp(34)
    elif kind != "gemm":
        before += "    s_mov_b32 s44, 5\n"
        body = ""
        for j in range(n):
            a = 176 + 8 * (j % 9)

            if kind == "mov":
                body += "    v_mov_b32 v247, 0\n"
            else:
                body += "    " + catalog.wmma_text(kind, a, 80, 104) + "\n"
                body += "    v_add_f32 v23, v1, v2\n" * valu
        body += "    s_sub_u32 s44, s44, 1\n    s_cmp_gt_u32 s44, 0\n    s_cbranch_scc1 .Lquad129\n"
    # Read the final matrix result before the endpoint (lgkmcnt only covers memory).
    last = 240 if kind in ("gemm", "light") else (247 if kind == "mov" else a)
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
        + ".Lquad129:\n"
        + markers
        + body
        + ".Ldone129:\n"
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


def run(d, kind, n, attempts, valu=0):
    if sha(FIXTURE) != SOURCE:
        raise ValueError("fixture changed")
    src = FIXTURE.read_text()
    sym = src.split(".globl ")[1].split()[0]
    launch(d, kind, n, attempts, valu, sym, instrument(src, kind, n, valu))


def launch(d, kind, n, attempts, valu, sym, text):
    variant = d / f"{kind}-{valu}-{n}"
    variant.mkdir()
    co = build(variant, text)
    cmd = [
        d / "host",
        d / "kernel.co",
        co,
        sym,
        "gemm" if kind == "light" else kind,
        str(n if kind in ("gemm", "light") else 20),
    ]
    with (variant / "plain").open("w") as out:
        subprocess.run([*cmd, "0"], stdout=out, check=True)
    for t in range(attempts):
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
    print(variant, flush=True)


FP = "wmma_f32_16x16x16_f16"


def cases():
    for kind in ("gemm", "light"):
        for n in (20, 36, 52):
            yield kind, n, 0
    for kind in ["mov", *sorted(catalog.WMMA_VARIANT)]:
        for n in (16, 32, 64):
            yield kind, n, 0
    for v in (1, 2, 4, 8, 3):
        for n in (16, 32, 64):
            yield FP, n, v


def lds_cases():
    from hw_prob.wmma_issue.wmma_issue.selfstudy.wmma_lds import patterns

    for name, _ in patterns():
        for n in (16, 32, 48):
            yield "lds_" + name, n, 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--lds", action="store_true")
    cli.add_argument("--gpu", action="store_true")
    args = cli.parse_args()
    if not args.gpu:
        cli.error("requires explicit --gpu")
    d = args.directory.resolve()
    d.mkdir()
    if sha(FIXTURE) != SOURCE:
        raise ValueError("source mismatch")
    base = build(d, FIXTURE.read_text())
    if sha(base) != "c60d530468080925ea36a61d5ab300db7467a580968e0f9af26feef840a39b88":
        raise ValueError("CO mismatch")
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
    for kind, n, v in lds_cases() if args.lds else cases():
        run(d, kind, n, 3, v)


if __name__ == "__main__":
    main()
