"""Static re-scheduling of one assembly block with the learned issue model.

    python3 -m selfstudy.gfx1100.optimize block.s [-o out.s] [--window R] [--rounds N] [--no-loop]

The block is LLVM / llvm-objdump syntax (comments and /*vNNN*/ annotations are
ignored) and may contain s_set_vgpr_msb.  Every instruction gets its physical
VGPRs from the MSB value in effect; the MSB instructions are dropped and
re-emitted (only where the needed value changes) after re-ordering.

Order that is always kept (conservative dependency graph):
  * s_wait_*, s_nop, s_barrier, branches, s_setreg, s_sleep: full barriers
  * undecoded words (.long / .word / .inst / v_illegal) and the lines after them
    up to the longest encoding (4 dwords): opaque full barriers, emitted verbatim
  * SALU / SMEM among themselves (SCC / SGPR chains), LDS / VMEM / TDM among
    themselves (memory order and counter waits), WMMAs among themselves
  * VGPR RAW / WAR / WAW on physical registers, SGPR RAW / WAR / WAW between
    vector / memory ops and scalar ops, VCC / EXEC users after their writers
A move is accepted when the model's per-iteration cycles (loop mode) drop.
Moving VALUs changes distances, so check the result with the wait-alu checker
(Mode 2 WMMA / Trans rules) and measure it with replay.py before adopting it.
"""
from __future__ import annotations

import argparse
import random
import re
from typing import Dict, List, Optional, Tuple

from . import model as M
from . import sim as S

_BAR = ("s_wait", "s_nop", "s_barrier", "s_cbranch", "s_branch", "s_setreg", "s_sleep", "s_endpgm",
        "s_setprio", "s_sendmsg", "s_trap", "s_waitcnt", "s_delay_alu")
_RAWDATA = re.compile(r"^(\.long|\.word|\.inst|\.4byte|v_illegal)\b")
_MAX_DWORDS = 4
_ENC = re.compile(r"//\s*[0-9A-Fa-f]+:((?:\s+[0-9A-Fa-f]{8})+)")
_SR = re.compile(r"(?<![\w/])s(?:\[(\d+):(\d+)\]|(\d+))(?![\w])")


def _sgprs(op: str) -> List[int]:
    m = _SR.search(op.split()[0] if op else "")
    if not m:
        return []
    lo = int(m.group(1) if m.group(1) is not None else m.group(3))
    hi = int(m.group(2)) if m.group(2) is not None else lo
    return list(range(lo, hi + 1))


def _known_mnemonic(text):
    # Unknown ISA semantics are opaque to reordering. The model's broad v_/s_
    # classification is useful for estimates but is not a safety contract.
    known = {half.strip().split()[0] for c in M.catalog.ALL.values()
             for line in c.render(0).splitlines() for half in line.split("::") if half.strip()}
    return all(re.sub(r"_e(?:32|64)$", "", half.strip().split()[0]) in known
               for half in text.split("::"))


class Ins:
    __slots__ = ("text", "raw", "msb", "kind", "vd", "vs", "sd", "ss", "spec", "orig")

    def __init__(self, text: str, msb: int, orig: int, raw: str = "", opaque: bool = False):
        self.text, self.msb, self.orig = text, msb, orig
        self.raw = raw.strip() or text
        if opaque:
            self.kind, self.spec = "bar", set()
            self.vd, self.vs, self.sd, self.ss = set(), set(), set(), set()
            return
        a = M.attrs("", text)
        mn = text.split()[0]
        u = a["unit"]
        self.kind = ("bar" if mn.startswith(_BAR + ("v_cmpx", "global_atomic", "buffer_atomic")) or
                     not _known_mnemonic(text) or u in ("seq", "waitalu", "branch", "other") else
                     "scalar" if u in ("salu", "smem") else
                     "mem" if u in ("lds", "vmem", "tdm") else u)
        self.vd, self.vs = (set(x) for x in M.vregs(text, msb)) if u in ("valu", "wmma", "lds", "vmem") \
            else (set(), set())
        ops = M._operands(text)
        self.sd, self.ss = set(), set()
        if self.kind == "scalar":
            writes = not mn.startswith(("s_cmp", "s_bitcmp"))
            for i, o in enumerate(ops):
                (self.sd if (i == 0 and writes) else self.ss).update(_sgprs(o))
        else:
            sdst = mn.startswith(("v_cmp", "v_readfirstlane", "v_readlane"))
            for i, o in enumerate(ops):
                (self.sd if (i == 0 and sdst) else self.ss).update(_sgprs(o))
        low = text.lower()
        self.spec = {k for k in ("vcc", "exec", "m0", "scc") if re.search(r"\b" + k, low)}
        if u in ("valu", "wmma", "lds", "vmem"):
            self.spec.add("exec")  # implicit lane mask read
        if u == "lds":
            self.spec.add("m0")
        if self.kind == "scalar":
            self.spec.add("scc")  # conservative implicit scalar condition-code effects
        if mn.startswith("v_cmp"):
            self.spec.add("vcc_w")


def parse(src: str, msb0: int = 0) -> Tuple[List[Ins], int, int]:
    """(instructions, MSB at entry, MSB at exit); msb0 = MSB in effect before the block."""
    if msb0 or "s_set_vgpr_msb" in src:
        raise ValueError("gfx1100 does not support s_set_vgpr_msb")
    msb, entry, out, shadow = msb0, None, [], 0
    for raw in src.splitlines():
        line = re.sub(r"/\*.*?\*/", "", raw)
        enc = _ENC.search(line)
        line = re.sub(r"(//|;).*$", "", line).strip()
        line = re.sub(r"\s+,", ",", line)
        if _RAWDATA.match(line):
            out.append(Ins(line, msb, len(out), raw, opaque=True))
            shadow = shadow - 1 if line.startswith("v_illegal") and shadow > 0 else _MAX_DWORDS - 1
            continue
        if not line or line.endswith(":") or line.startswith("."):
            continue
        if shadow > 0:
            shadow -= len(enc.group(1).split()) if enc else 1
            out.append(Ins(line, msb, len(out), raw, opaque=True))
            m = re.match(r"s_set_vgpr_msb\s+(0x[0-9a-fA-F]+|\d+)", line)
            if m:
                msb = int(m.group(1), 0) & 0xff
            continue
        m = re.match(r"s_set_vgpr_msb\s+(0x[0-9a-fA-F]+|\d+)", line)
        if m:
            msb = int(m.group(1), 0) & 0xff
            if entry is None and not out:
                entry = msb
            continue
        out.append(Ins(line, msb, len(out), raw))
    return out, (entry if entry is not None else msb0), msb


def must_order(a: Ins, b: Ins) -> bool:
    """a precedes b in program order; True if they may not swap."""
    if a.kind == "bar" or b.kind == "bar":
        return True
    if a.kind == b.kind and a.kind in ("scalar", "mem", "wmma"):
        return True
    if a.vd & (b.vs | b.vd) or b.vd & a.vs:
        return True
    if a.sd & (b.ss | b.sd) or b.sd & a.ss:
        return True
    if (a.kind == "scalar" or b.kind == "scalar") and (a.spec & b.spec):
        return True
    if ("vcc_w" in a.spec and "vcc" in b.spec) or ("vcc_w" in b.spec and "vcc" in a.spec):
        return True
    return False


def emit(order: List[Ins], entry: int, exit_: int, with_msb: bool = True) -> List[str]:
    with_msb = False  # gfx1100 has no VGPR pages.
    out, cur = (["s_set_vgpr_msb 0x{:x}".format(entry)] if with_msb else []), entry
    for x in order:
        need = x.vd or x.vs
        if with_msb and need and x.msb != cur:
            out.append("s_set_vgpr_msb 0x{:x}".format((cur << 8) | x.msb))
            cur = x.msb
        out.append(x.raw)
        m = re.match(r"s_set_vgpr_msb\s+(0x[0-9a-fA-F]+|\d+)", x.text) if x.kind == "bar" else None
        if m:
            cur = int(m.group(1), 0) & 0xff
    if with_msb and cur != exit_:
        out.append("s_set_vgpr_msb 0x{:x}".format((cur << 8) | exit_))
    return out


def cost(order, entry, exit_, loop=True, params=None) -> float:
    seq = S.parse_asm("\n".join(emit(order, entry, exit_)))
    out, why, per = S.timeline(seq, loop=loop, params=params)
    if loop and per:
        return per
    vis = [p for p in out if p is not None]
    return (max(vis) - min(vis)) if vis else 0


def _pipe(x: Ins) -> str:
    return "valu" if x.kind == "valu" else x.kind


def _conflict(a: Ins, b: Ins) -> bool:
    return bool(a.vd & (b.vs | b.vd) or b.vd & a.vs or a.sd & (b.ss | b.sd) or b.sd & a.ss)


def cross_pairs(order: List[Ins]) -> List[Tuple[int, int, int]]:
    """(orig a, orig b, VALUs strictly between) for every register dependency that
    crosses pipes (VALU <-> memory / scalar / WMMA, WMMA <-> memory): in Mode 2 these
    are covered by s_wait_alu va_vdst(N) counts or VALU spacing, so the number of
    VALUs between them must not shrink."""
    out = []
    for i, a in enumerate(order):
        if a.kind == "bar":
            continue
        n = 0
        for j in range(i + 1, len(order)):
            b = order[j]
            if _pipe(a) != _pipe(b) and "valu" in (_pipe(a), _pipe(b)) or {a.kind, b.kind} == {"wmma", "mem"}:
                if _conflict(a, b):
                    out.append((a.orig, b.orig, n))
            if b.kind == "valu":
                n += 1
    return out


def _spacing_ok(order: List[Ins], pairs) -> bool:
    if not pairs:
        return True
    pos = {x.orig: p for p, x in enumerate(order)}
    vcount = [0] * (len(order) + 1)
    for p, x in enumerate(order):
        vcount[p + 1] = vcount[p] + (x.kind == "valu")
    for a, b, n in pairs:
        pa, pb = pos[a], pos[b]
        if pb <= pa or vcount[pb] - vcount[pa + 1] < n:
            return False
    return True


def _can_move(order, i, k) -> bool:
    x = order[i]
    if k < i:
        return not any(must_order(order[j], x) for j in range(k, i))
    return not any(must_order(x, order[j]) for j in range(i + 1, k + 1))


def optimize(order: List[Ins], entry: int, exit_: int, window: int = 12, rounds: int = 6, loop: bool = True,
             seed: int = 1, log=print):
    rng = random.Random(seed)
    pairs = cross_pairs(order)
    best = cost(order, entry, exit_, loop)
    log("start: {} cycles".format(best))
    for rd in range(rounds):
        improved = False
        idx = [i for i, x in enumerate(order) if x.kind not in ("bar", "wmma")]
        rng.shuffle(idx)
        for oi in idx:
            x = order[oi] if oi < len(order) else None
            i = order.index(x) if x is not None else None
            if i is None:
                continue
            cand = None
            for k in range(max(0, i - window), min(len(order), i + window + 1)):
                if k == i or not _can_move(order, i, k):
                    continue
                trial = order[:i] + order[i + 1:]
                trial.insert(k, x)
                if not _spacing_ok(trial, pairs):
                    continue
                c = cost(trial, entry, exit_, loop)
                if c < best - 1e-9:
                    best, cand = c, trial
            if cand is not None:
                order, improved = cand, True
                log("  round {}: {} cycles (moved: {})".format(rd, best, x.text[:60]))
        if not improved:
            break
    return order, best


def _identify(orig: List[Ins], new: List[Ins]) -> List[int]:
    """index into orig of every instruction of new (k-th (text, msb) occurrence -> k-th)."""
    occ: Dict[tuple, List[int]] = {}
    for i, x in enumerate(orig):
        occ.setdefault((x.text, x.msb if x.vd or x.vs else None), []).append(i)
    used: Dict[tuple, int] = {}
    out = []
    for x in new:
        key = (x.text, x.msb if x.vd or x.vs else None)
        k = used.get(key, 0)
        if key not in occ or k >= len(occ[key]):
            raise ValueError("instruction not in the original block: " + x.text)
        out.append(occ[key][k])
        used[key] = k + 1
    if len(out) != len(orig):
        raise ValueError("instruction count differs: {} vs {}".format(len(new), len(orig)))
    return out


def _res(x: Ins):
    w = {("v", r) for r in x.vd} | {("s", r) for r in x.sd}
    r = {("v", q) for q in x.vs} | {("s", q) for q in x.ss}
    if x.kind == "scalar" or "vcc_w" in x.spec:
        w |= {("x", k) for k in x.spec if k != "vcc_w"} | ({("x", "vcc")} if "vcc_w" in x.spec else set())
    r |= {("x", k) for k in x.spec if k != "vcc_w"}
    return w, r


def _dataflow(seq: List[Ins], ids: List[int]):
    last, reads = {}, []
    for x, i in zip(seq, ids):
        w, r = _res(x)
        reads.append((i, tuple(sorted((q, last.get(q)) for q in r))))
        for q in w:
            last[q] = i
    return sorted(reads), last


def check(orig: List[Ins], new: List[Ins]) -> List[str]:
    """Problems that make `new` not equivalent to `orig` (empty list = safe):
    same instructions, every operand read sees the same producer, the same final
    writers (loop-carried values), nothing crosses an s_wait / barrier, scalar /
    memory / WMMA order kept, and no cross-pipe dependency got fewer VALUs between."""
    errs = []
    try:
        ids = _identify(orig, new)
    except ValueError as e:
        return [str(e)]
    r0, l0 = _dataflow(orig, list(range(len(orig))))
    r1, l1 = _dataflow(new, ids)
    for (i, a), (_, b) in zip(r0, r1):
        if a != b:
            errs.append("operand producer changed: " + orig[i].text)
    for q in set(l0) | set(l1):
        if l0.get(q) != l1.get(q):
            errs.append("final writer of {}{} changed".format(*q))

    b0 = [i for i, x in enumerate(orig) if x.kind == "bar"]
    region = {}
    for i in range(len(orig)):
        region[i] = sum(1 for b in b0 if b <= i)
    reg_new, cur = {}, 0
    for x, i in zip(new, ids):
        if x.kind == "bar":
            cur = region[i]
        reg_new[i] = cur
    for i in range(len(orig)):
        if region[i] != reg_new[i]:
            errs.append("crosses an s_wait / barrier: " + orig[i].text)
    for kind in ("scalar", "mem", "wmma", "bar"):
        if [i for x, i in zip(new, ids) if x.kind == kind] != [i for i, x in enumerate(orig) if x.kind == kind]:
            errs.append("{} order changed".format(kind))
    pos = {i: p for p, i in enumerate(ids)}
    vc = [0] * (len(new) + 1)
    for p, x in enumerate(new):
        vc[p + 1] = vc[p] + (x.kind == "valu")
    for a, b, n in cross_pairs(orig):
        pa, pb = pos[a], pos[b]
        if pb <= pa or vc[pb] - vc[pa + 1] < n:
            errs.append("cross-pipe spacing shrank: {} -> {}".format(orig[a].text[:40], orig[b].text[:40]))
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    ap.add_argument("--check", metavar="NEW", help="only verify that NEW is an equivalent reordering of file")
    ap.add_argument("--window", type=int, default=12, help="max distance (instructions) of one move")
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--no-loop", action="store_true", help="straight-line block instead of a loop body")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    ins, entry, exit_ = parse(open(a.file).read())
    if a.check:
        new, e2, x2 = parse(open(a.check).read(), entry)
        errs = check(ins, new) + (["exit MSB differs"] if x2 != exit_ else [])
        print("\n".join(errs) if errs else "OK: modeled dependency checks passed")
        return 1 if errs else 0
    order, best = optimize(ins, entry, exit_, a.window, a.rounds, not a.no_loop, a.seed)
    text = "\n".join("\t" + l for l in emit(order, entry, exit_)) + "\n"
    if a.out:
        open(a.out, "w").write(text)
        print("wrote", a.out)
    else:
        print(text)
    moved = sum(1 for p, x in enumerate(order) if x.orig != p)
    print("model: {} cycles / iteration, {} instructions changed position".format(best, moved))


if __name__ == "__main__":
    main()
