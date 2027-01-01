"""Discover the matrix instructions of the target and their operand forms.

    python3 -m selfstudy.gfx1100.isa [--mcpu gfx1100] [--out results/wmma_forms.json]

Mnemonics are read out of the LLVM AMDGPU backend (strings ``v_wmma_*`` /
``v_swmmac_*`` in libLLVM or llvm-mc) and every one is tried with ``llvm-mc
-mcpu=<target>``; the assembler's accept / reject answers give, per opcode:

  d, a, b, c        VGPR widths of D, A, B, C (C is absent for SWMMAC, D is the accumulator)
  idx               SWMMAC sparsity-index width
  scale             scale operand width of v_wmma_scale* (scale16: 2 VGPRs)
  ld_scale          True for v_wmma_ld_scale*_b32/b64 (two scale sources, no D)
  fmts              {"<a>_<b>": [a width, b width]} for opcodes taking matrix_a_fmt / matrix_b_fmt
  mods              accepted optional modifiers: reuse, c_const, sgpr_scale, scale_fmt, scale_row

Opcodes the assembler rejects on the target (other generations) are left out.
"""
from __future__ import annotations

import argparse
import glob
import itertools
import json
import os
import re
import subprocess
from typing import Dict, List, Optional

from . import paths, assembler

FORMS = os.path.join(paths.RESULTS, "wmma_forms.json")
FMTS = ["FP8", "BF8", "FP6", "BF6", "FP4"]
_W = (1, 2, 3, 4, 6, 8, 12, 16)


def _v(base: int, w: int) -> str:
    return "v{}".format(base) if w == 1 else "v[{}:{}]".format(base, base + w - 1)


def _mc(lines: List[str], mcpu: str) -> List[bool]:
    """accepted? per line (one llvm-mc run)."""
    p = subprocess.run([os.path.join(paths.LLVM, "llvm-mc"), "-arch=amdgcn", "-mcpu=" + mcpu],
                       input="\n".join(lines) + "\n", capture_output=True, text=True)
    bad = assembler.rejected_lines(p, len(lines))
    return [i not in bad for i in range(len(lines))]


def mnemonics() -> List[str]:
    """v_wmma* / v_swmmac* names known to the LLVM backend."""
    cands = sorted(glob.glob(os.path.join(paths.LLVM, "..", "lib", "libLLVM*.so*")))
    cands += [os.path.join(paths.LLVM, "llvm-mc")]
    rx = re.compile(rb"(v_s?wmma[a-z0-9_]*)(?![a-z0-9_])")
    for f in cands:
        if not os.path.isfile(f):
            continue
        with open(f, "rb") as fh:
            found = {m.group(1).decode() for m in rx.finditer(fh.read())}
        if found:
            return sorted(found)
    return []


def _search(mn: str, mcpu: str, tail: str = "") -> Optional[Dict]:
    """Smallest legal operand widths of one opcode (None = not on this target)."""
    if "ld_scale" in mn:
        c = [(dict(a=a, b=b), "{} {}, {}".format(mn, _v(40, a), _v(44, b))) for a, b in itertools.product((1, 2), (1, 2))]
    elif mn.startswith("v_swmmac"):
        c = [(dict(d=d, a=a, b=b, idx=ix), "{} {}, {}, {}, {}".format(mn, _v(64, d), _v(8, a), _v(24, b), _v(40, ix)))
             for d, a, b, ix in itertools.product((4, 8, 16), _W, _W, (1, 2))]
    elif "_scale" in mn:
        c = [(dict(d=d, a=a, b=b, c=d, scale=s), "{} {}, {}, {}, {}, {}, {}{}".format(
            mn, _v(64, d), _v(8, a), _v(24, b), _v(64, d), _v(40, s), _v(42, s), tail))
             for d, a, b, s in itertools.product((4, 8, 16), _W, _W, (1, 2))]
    else:
        c = [(dict(d=d, a=a, b=b, c=cw), "{} {}, {}, {}, {}{}".format(mn, _v(64, d), _v(8, a), _v(24, b), _v(64, cw), tail))
             for d, a, b, cw in itertools.product((4, 8, 16), _W, _W, (4, 8, 16))]
    ok = [f for (f, _t), good in zip(c, _mc([t for _f, t in c], mcpu)) if good]
    return min(ok, key=lambda f: sum(f.values())) if ok else None


def render(mn: str, f: Dict, d=64, a=8, b=24, sa=40, sb=42, idx=40, fmt: str = "", sgpr_scale=False,
           extra: str = "", c=None) -> str:
    """Assembly text of one instance (register bases as given; C defaults to D, swmmac has no C)."""
    if f.get("ld_scale"):
        return "{} {}, {}".format(mn, _v(sa, f["a"]), _v(sa + 4, f["b"]))
    aw, bw = f["a"], f["b"]
    if fmt:
        aw, bw = f["fmts"][fmt]
    head = "{} {}, {}, {}".format(mn, _v(d, f["d"]), _v(a, aw), _v(b, bw))
    if mn.startswith("v_swmmac"):
        s = head + ", " + _v(idx, f["idx"])
    else:
        s = head + ", " + (_v(d if c is None else c, f["c"]) if not extra.startswith("c_const") else "0")
        if "scale" in f:
            w = f["scale"]
            for r in (sa, sb):
                s += ", " + (("s{}".format(r) if w == 1 else "s[{}:{}]".format(r, r + 1)) if sgpr_scale else _v(r, w))
    if fmt:
        fa, fb = fmt.split("_")
        s += " matrix_a_fmt:MATRIX_FMT_{} matrix_b_fmt:MATRIX_FMT_{}".format(fa.upper(), fb.upper())
    if extra == "reuse":
        s += " matrix_a_reuse matrix_b_reuse"
    return s


def discover(mcpu: str = paths.TARGET) -> Dict[str, Dict]:
    out: Dict[str, Dict] = {}
    for mn in mnemonics():
        f = _search(mn, mcpu)
        if f is None:
            continue
        if "ld_scale" in mn:
            f["ld_scale"] = True
        f["mods"] = []
        # A / B data formats (f8f6f4 family): widths change with the format
        probe = render(mn, f) + " matrix_a_fmt:MATRIX_FMT_FP8 matrix_b_fmt:MATRIX_FMT_FP8"
        if not f.get("ld_scale") and _mc([probe], mcpu)[0]:
            fm = {}
            for fa, fb in itertools.product(FMTS, FMTS):
                tail = " matrix_a_fmt:MATRIX_FMT_{} matrix_b_fmt:MATRIX_FMT_{}".format(fa, fb)
                g = _search(mn, mcpu, tail)
                if g:
                    fm["{}_{}".format(fa.lower(), fb.lower())] = [g["a"], g["b"]]
            f["fmts"] = fm
        if f.get("ld_scale"):
            out[mn[2:]] = f
            continue
        tests = {"reuse": render(mn, f) + " matrix_a_reuse matrix_b_reuse",
                 "c_const": render(mn, f, extra="c_const") if "c" in f else None,
                 "sgpr_scale": render(mn, f, sgpr_scale=True) if "scale" in f else None,
                 "scale_fmt": render(mn, f) + " matrix_a_scale_fmt:MATRIX_SCALE_FMT_E4M3 "
                                             "matrix_b_scale_fmt:MATRIX_SCALE_FMT_E4M3" if "scale" in f else None,
                 "scale_row": render(mn, f) + " matrix_a_scale:MATRIX_SCALE_ROW1 "
                                             "matrix_b_scale:MATRIX_SCALE_ROW1" if "scale" in f else None}
        names = [k for k, t in tests.items() if t]
        for k, good in zip(names, _mc([tests[k] for k in names], mcpu)):
            if good:
                f["mods"].append(k)
        out[mn[2:]] = f
    return out


def load() -> Dict[str, Dict]:
    for p in (FORMS, os.path.join(paths.BUNDLED, "wmma_forms.json")):
        if os.path.exists(p):
            with open(p) as fh:
                return json.load(fh)
    return {}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mcpu", default=paths.TARGET)
    ap.add_argument("--out", default=FORMS)
    a = ap.parse_args(argv)
    forms = discover(a.mcpu)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as fh:
        json.dump(forms, fh, indent=1, sort_keys=True)
    print("{} matrix opcodes on {} -> {}".format(len(forms), a.mcpu, a.out))
    for n, f in sorted(forms.items()):
        print("  {:42s} {}".format(n, {k: v for k, v in f.items() if k != "fmts"}),
              "fmts={}".format(len(f["fmts"])) if "fmts" in f else "")


if __name__ == "__main__":
    main()
