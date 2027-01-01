"""Controlled resource sweeps on a copy of prefix6. Never modify the fixture."""

import argparse
import re
import subprocess
from pathlib import Path

from . import clock_model as cm
from . import clock_probe as cp
from hw_prob.wmma_issue.wmma_issue.selfstudy import wmma_lds as lds


def windows():
    for tag in ("V", "S", "A", "G", "D", "W", "B", "T"):
        for n in (1, 3, 6, 9, 12):
            yield tag * n
    for tag in ("V", "S", "A", "G", "W", "B"):
        for n in (1, 3, 6):
            yield tag * n + "M" * 9
            yield (tag * n + "MMM") * 3 if n <= 3 else "MMM" + tag * n + "MMMMMM"
    for d in (2, 3, 4, 5, 6, 7, 8, 9, 10):
        for m in (1, 3, 5, 7, 9):
            yield "D" * d + "M" * m + "D" * (12 - d) + "M" * (9 - m)
    for a in (3, 4, 5):
        for b in (1, 2, 3, 4):
            yield ("D" * a + "M" * b) * 2 + "D" * (12 - 2 * a) + "M" * (9 - 2 * b)
    for i in (1, 3, 6, 9):
        yield "D" * 12 + "M" * i + "T" + "M" * (9 - i)
        yield "D" * 12 + "M" * i + "B" + "M" * (9 - i)
        yield "D" * 12 + "M" * i + "G" * 6 + "F" + "W" * 6 + "M" * (9 - i) + "TB"
        yield "D" * 12 + "M" * i + "W" * 6 + "M" * (9 - i) + "TB"
    yield "D" * 12 + "T" + "R" * 9
    yield "G" * 6 + "F" + "W" * 6 + "TB"
    yield "G" * 6 + "M" * 9 + "F" + "W" * 6 + "TB"


def ops(seq):
    ds = list(lds.body("D" * 12))[:12]
    mat = list(lds.body("M" * 9))[:9]
    dep = [
        x.replace(f"v[{a}:{a + 7}]", f"v[{a - 48}:{a - 41}]")
        for x, a in zip(mat, [128] * 3 + [136] * 3 + [144] * 3)
    ]
    for i, x in enumerate(dep):
        b = 152 + 8 * (i % 3)
        dep[i] = x.replace(f"v[{b}:{b + 7}]", f"v[{b - 48}:{b - 41}]")
    for j, k in enumerate(seq):
        i = seq[:j].count(k)
        r = 32 + i * 4
        yield {
            "D": ds[i % 12],
            "M": mat[i % 9],
            "R": dep[i % 9],
            "V": f"v_add_f32 v{27 + i % 4}, v1, v2",
            "A": "v_add_f32 v27, v27, v2",
            "S": "s_add_u32 s30, s30, 1",
            "G": f"global_load_b128 v[{r}:{r + 3}], v{8 + i % 3}, s[4:5]",
            "W": f"ds_store_b128 v14, v[{r}:{r + 3}] offset:{24576 + 512 * (i % 3)}",
            "B": "s_barrier",
            "T": lds.WAIT,
            "F": "s_waitcnt vmcnt(0)",
        }[k]
    if "G" in seq:
        yield "s_waitcnt vmcnt(0)"
    yield lds.WAIT
    yield "s_mov_b32 s30, 1"


def micro(seq, n):
    src = cp.instrument(cp.FIXTURE.read_text(), "lds_matrix", n)
    prefix, tail = src.split(".Lquad129:\n")
    tail = tail[tail.index("    s_sub_u32 s44,") :]
    return prefix + ".Lquad129:\n" + "".join("    " + op + "\n" for op in ops(seq)) + tail


def gemm(k, n):
    src = cp.instrument(cp.FIXTURE.read_text(), "light", n)

    def change(match):
        w = (match[1] + match[3]).splitlines(True)
        assert len(w) == 9
        return "".join(w[:k]) + match[2] + "".join(w[k:])

    src, count = re.subn(
        r"((?:    v_wmma_[^\n]+\n){6})(    s_cbranch_scc1 \.Lsteady.*?\.Lcomp0\d+:\n)((?:    v_wmma_[^\n]+\n){3})",
        change,
        src,
        flags=re.S,
    )
    assert count == 4
    return src


def configs():
    for k in (0, 2, 4, 6, 8, 9, 1, 3, 5, 7):
        for n in (20, 36, 52):
            yield "light", k, n, gemm(k, n)
    for seq in windows():
        for n in (16, 32, 48):
            yield seq, 0, n, micro(seq, n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--gpu", action="store_true", required=True)
    suite = ap.add_mutually_exclusive_group()
    suite.add_argument("--blind", action="store_true")
    suite.add_argument("--cross", action="store_true")
    suite.add_argument("--phase", action="store_true")
    args = ap.parse_args()
    d = args.root.resolve()
    factory = configs
    if args.blind:
        from . import blind

        factory = blind.configs
    if args.cross:
        from . import cross

        factory = cross.configs
    if args.phase:
        from . import phase_check

        factory = phase_check.configs
    d.mkdir()
    src = cp.FIXTURE.read_text()
    cm.require(
        cp.sha(cp.FIXTURE) == cp.SOURCE and cp.sha(cp.build(d, src)) == cm.BASE, "source or CO"
    )
    subprocess.run(
        [
            cp.CORE / "bin/hipcc",
            "-O2",
            "--offload-arch=gfx1100",
            Path(cp.__file__).with_name("clock_host.cpp"),
            "-o",
            d / "host",
        ],
        check=True,
    )
    sym = src.split(".globl ")[1].split()[0]
    for kind, k, n, text in factory():
        cp.launch(d, kind, n, 1 if n in (32, 36) else 0, k, sym, text)


if __name__ == "__main__":
    main()
