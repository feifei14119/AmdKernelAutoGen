"""Predict the issue timeline of a real gfx1100 assembly block with the
self-learned model, and optionally search a better interleave of the same
instructions.

    python3 -m selfstudy.sim block.s              # one pass
    python3 -m selfstudy.sim block.s --loop        # block is a loop body: steady state
    python3 -m selfstudy.sim block.s --suggest     # + best interleave of the same bag
    cat block.s | python3 -m selfstudy.sim -

Every line is mapped to the closest measured instruction class (column
"class"; "~" marks an approximate mapping, "raw" means no class matched and
only the generic unit rules apply). Labels, directives and comments are
skipped. The model has no VGPR/SGPR data dependencies except the ones that go
through s_wait_* / s_wait_alu and the SGPR interlock: check correctness
separately.
"""
from __future__ import annotations

import argparse
import re
import sys
from typing import Dict, List, Optional, Tuple

from . import catalog
from . import model as M

_MNEMONIC = {}
for _n in catalog.names():
    _MNEMONIC.setdefault(catalog.get(_n).render(0).split()[0], _n)

_TRANS = re.compile(r"v_(exp|rcp|sqrt|log|rsq|sin|cos)_")


def _width(m: str) -> int:
    w = re.search(r"_(?:b|u|i|d)(8|16|32|64|96|128|256|512)\b", m)
    return int(w.group(1)) if w else 32


def classify(text: str) -> Tuple[Optional[str], bool]:
    """(catalog class or None for raw, exact?)."""
    t = text.strip()
    m = t.split()[0]
    if m.startswith(("s_wait", "s_nop", "s_set_vgpr_msb", "s_cbranch", "s_branch")):
        return None, True
    if m.startswith(("v_wmma", "v_swmmac")) and "ld_scale" not in m:
        w, exact = catalog.wmma_class(t)
        if w in catalog.C:
            return w, exact
        raise ValueError("WMMA is not available on gfx1100: " + m)
    if m.startswith("v_"):
        lit = bool(re.search(r"0x[0-9a-fA-F]{3,}", t))
        if m == "v_add_f32" and re.search(r",\s*s\d+", t):
            return "v_add_f32_sgpr", True
        if m in ("v_fma_f32", "v_mov_b32") and lit:
            return m + "_lit", True
        if m in _MNEMONIC and catalog.family(_MNEMONIC[m]) in ("valu", "nop"):
            return _MNEMONIC[m], True
        if m.startswith("v_dual"):
            return "v_dual_add_mul", False
        if _TRANS.match(m):
            return "v_exp_f32", False
        if "_f64" in m:
            return "v_fma_f64", False
        if m.startswith(("v_mul_lo_u32", "v_mul_hi_u32", "v_mul_hi_i32", "v_mad_u32", "v_mad_co_u64", "v_mad_u64")):
            return "v_mul_lo_u32", False
        if m.startswith("v_cmp"):
            return "v_cmp_gt_f32", False
        if m.startswith(("v_readfirstlane", "v_readlane")):
            return "v_readfirstlane", False
        if m.startswith("v_pk_") and "f32" in m:
            return "v_pk_fma_f32", False
        return ("v_fma_f32_lit" if lit else "v_fma_f32"), False
    if m in _MNEMONIC and catalog.family(_MNEMONIC[m]) in ("smem", "lds", "vmem", "barrier"):
        return _MNEMONIC[m], True
    if m.startswith(("s_load", "s_buffer_load")):
        if m.startswith("s_buffer_load"):
            return "s_buffer_load_b32", m == "s_buffer_load_b32"
        return ("s_load_b32", True) if _width(m) <= 32 else ("s_load_b128", m == "s_load_b128")
    if m.startswith("s_"):
        if m in _MNEMONIC and catalog.family(_MNEMONIC[m]) == "salu":
            if m == "s_bfe_u32":
                return "s_bfe_u32_lit", True
            return _MNEMONIC[m], True
        if m.startswith(("s_mul_hi",)):
            return "s_mul_hi_u32", False
        if m.startswith("s_mul"):
            return "s_mul_i32", False
        if m.startswith(("s_add_co", "s_sub_co", "s_addc", "s_subb", "s_add_u32", "s_sub_u32")):
            return "s_add_u32", False
        if m.startswith("s_cselect"):
            return "s_cselect_b32", False
        if m.startswith("s_cmp"):
            return "s_cmp_lt_u32", False
        if m.endswith("_b64"):
            return "s_and_b64", False
        return "s_mov_b32", False
    if m.startswith("ds_"):
        if m in catalog.C:
            return m, True
        if m.startswith("ds_load_tr"):
            return "ds_load_tr16_b128", False
        if m.startswith(("ds_load_2addr", "ds_read2")):
            return "ds_load_2addr_b32", False
        if m.startswith(("ds_bpermute", "ds_permute")):
            return "ds_bpermute_b32", False
        if m.startswith(("ds_load", "ds_read")):
            w = _width(m)
            return ("ds_load_b32" if w <= 32 else "ds_load_b64" if w == 64 else "ds_load_b128"), False
        if m.startswith(("ds_store", "ds_write")):
            w = _width(m)
            return ("ds_store_b32" if w <= 32 else "ds_store_b64" if w == 64 else "ds_store_b128"), False
        return "ds_add_u32", False
    if m.startswith(("global_load_async", "global_load_lds", "cluster_load_async")):
        return ("global_load_async_b32" if _width(m) <= 32 else "global_load_async_b128"), False
    if m.startswith(("global_load", "buffer_load", "global_store", "buffer_store", "global_atomic", "buffer_atomic")):
        if "atomic" in m:
            return "global_atomic_add_u32", m == "global_atomic_add_u32"
        w = _width(m)
        if "store" in m:
            c = "global_store_b32" if w <= 64 else "global_store_b128"
        elif m.startswith("buffer"):
            c = "buffer_load_b32" if w <= 32 else "buffer_load_b128"
        else:
            c = "global_load_b32" if w <= 32 else "global_load_b64" if w == 64 else "global_load_b128"
        return c, m == c
    if m.startswith("tensor_"):
        return "tensor_load_to_lds", m == "tensor_load_to_lds"
    return None, False


_DATA = re.compile(r"^(\.long|\.word|\.inst|\.4byte)\b")


def parse_asm(src: str) -> List[Dict]:
    out = []
    for line in src.splitlines():
        line = re.sub(r"/\*.*?\*/", "", line)
        line = re.sub(r"(//|;).*$", "", line).strip()
        line = re.sub(r"\s+,", ",", line)
        if not line or line.endswith(":") or (line.startswith(".") and not _DATA.match(line)):
            continue
        cls, exact = classify(line)
        out.append({"cls": cls or "raw", "text": line, "exact": exact})
    return out


def _wmma_rows(seq) -> List[int]:
    return [i for i, x in enumerate(seq) if M._norm_cached(x)["unit"] == "wmma"]


def timeline(seq, loop: bool = False, reps: int = 0, params=None):
    """Predicted (cycle relative to the first instruction, reason) per line and
    the per-iteration cost when loop=True."""
    P = params or M.load_params()
    if not loop:
        out, why = M.simulate(seq, P, explain=True)
        return out, why, None
    slow = any(M._norm_cached(x)["unit"] == "tdm" or M._norm_cached(x)["sub"] == "dp" for x in seq)
    reps = reps or (10 if slow else 4)
    out, why = M.loop_timeline(seq, reps, P)
    n, k0 = len(seq), reps // 2
    anchor = next((i for i in range(n) if out[i] is not None), 0)
    per = (out[(reps - 1) * n + anchor] - out[k0 * n + anchor]) / (reps - 1 - k0)
    base = (reps - 1) * n
    return out[base:base + n], why[base:base + n], per


def render(seq, out, why) -> str:
    vis = [c for c in out if c is not None]
    t0 = min(vis) if vis else 0
    lines = ["   tick  class                          reason / instruction"]
    for x, c, r in zip(seq, out, why):
        cls = x["cls"] + ("" if x.get("exact", True) or x["cls"] == "raw" else "~")
        cyc = "    -" if c is None else "%5d" % (c - t0)
        lines.append("  {}  {:<30} {}{}".format(cyc, cls[:30], x["text"][:70], ("    <- " + r) if r else ""))
    return "\n".join(lines)


def suggest(seq, loop: bool, iters: int = 4000, restarts: int = 4):
    """Treat the block as W g1 W g2 ...: search the best interleave of the same
    non-WMMA instructions into the same WMMAs (items before the first W are
    moved behind the last one, i.e. the block is rotated)."""
    from . import query as Q
    ws = _wmma_rows(seq)
    if not ws:
        return None
    wcls = seq[ws[0]]["cls"]
    items = [x["cls"] if x["cls"] != "raw" else "!" + x["text"]
             for x in seq if M._norm_cached(x)["unit"] not in ("wmma", "branch")]
    pb = Q.Problem(wcls, len(ws), items, mode="loop" if loop else "once")
    order = seq[ws[0]:] + seq[:ws[0]]
    cur, g = [], None
    for x in order:
        u = M._norm_cached(x)["unit"]
        if u == "wmma":
            g = []
            cur.append(g)
        elif u != "branch":
            g.append(x["cls"] if x["cls"] != "raw" else "!" + x["text"])
    best = Q.solve(pb, iters=iters, restarts=restarts)[0]
    return pb, cur, best


def reorder_asm(seq, groups) -> str:
    """The original lines in the order of groups (same-class lines keep their
    relative order, so per-class dependencies stay intact)."""
    pools: Dict[str, List[str]] = {}
    wl = []
    for x in seq:
        u = M._norm_cached(x)["unit"]
        if u == "wmma":
            wl.append(x["text"])
        elif u != "branch":
            pools.setdefault(x["cls"] if x["cls"] != "raw" else "!" + x["text"], []).append(x["text"])
    out = []
    for gi, g in enumerate(groups):
        out.append(wl[gi] + "        // W{}".format(gi + 1))
        out += ["  " + pools[k].pop(0) for k in g]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", help="assembly file, or - for stdin")
    ap.add_argument("--loop", action="store_true", help="the block is a loop body: report steady state")
    ap.add_argument("--reps", type=int, default=0)
    ap.add_argument("--suggest", action="store_true", help="search the best interleave of the same instructions")
    ap.add_argument("--iters", type=int, default=4000)
    a = ap.parse_args(argv)
    src = sys.stdin.read() if a.file == "-" else open(a.file).read()
    seq = parse_asm(src)
    if not seq:
        raise SystemExit("no instructions found")
    out, why, per = timeline(seq, a.loop, a.reps)
    print("Unit: predicted ATT ticks (issue only, not shader cycles)")
    print(render(seq, out, why))
    ws = [out[i] for i in _wmma_rows(seq) if out[i] is not None]
    vis = [c for c in out if c is not None]
    print()
    if ws:
        print("WMMA issue ticks:", [w - min(vis) for w in ws], " gaps:", [b - a_ for a_, b in zip(ws, ws[1:])])
    if per is not None:
        br = any(M._norm_cached(x)["unit"] == "branch" for x in seq)
        print("steady state: %.2f ticks per iteration%s" % (
            per, " (includes the taken-branch back-edge, %d ticks)" % M.load_params()["backedge"] if br else ""))
    else:
        print("block: %d ticks from first to last issue" % (max(vis) - min(vis)))
    approx = sorted({x["text"].split()[0] + " -> " + x["cls"] for x in seq if not x.get("exact", True)})
    if approx:
        print("approximate class mapping:", "; ".join(approx))
    if a.suggest:
        r = suggest(seq, a.loop, a.iters)
        if r is None:
            print("no WMMA in the block: nothing to interleave")
            return
        from . import query as Q
        pb, cur, best = r
        print()
        print("search objective excludes the loop branch (block repeated back to back)")
        print(Q.render(pb, cur, "current order (as W g1 W g2 ...)"))
        print()
        print(Q.render(pb, best, "best interleave"))
        print()
        print(reorder_asm(seq, best))
        print("\nNOTE: the search only knows issue timing. Re-check VGPR/SGPR dependencies, s_wait_* counts "
              "and MSB state of the reordered code before using it.")


if __name__ == "__main__":
    main()
