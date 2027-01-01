"""Per-WMMA-class issue facts read straight off the probe timelines.

    python3 -m selfstudy.gfx1100.wmmafit [CLASS ...]      # print the derived table

derive(w) uses the wmma family (w_<t>_v<k>, _t<k>, _s<k>, _chain<p>) and
alulat (al_<w>_va0, al_calib, alw_<w>):

  interval    W -> W gap with nothing between (bare)
  valu_slots  issue offsets (c = cycles after W) of the VALUs in the fullest
              case that still keeps the bare interval
  valu_ext    extra single positions after the interval but before valu_free
              (scale WMMA: [8], then a hole); a VALU there still pushes the next W to valu_free
  valu_free   offset from which extra VALUs issue back to back (it pushes the next W)
  overflow    extra cycles per VALU beyond the slots (gap(k) - gap(k-1))
  acc_chain   W -> W gap when every W accumulates onto the previous one's D (D -> C)
  chain       {p: steady gap} with the accumulator reused every p-th WMMA
  latency     W issue -> s_wait_alu va_vdst(0) released, minus 1 (same definition as fit.learn_alu)
  wait_gap    W -> W gap when an s_wait_alu va_vdst(0) separates them
  trans_c     offsets of v_exp_f32 in the 1/2/4-trans windows; trans_gaps the W gaps
  salu_c      offsets of s_add in the 2/4-SALU windows;   salu_gaps the W gaps
"""
from __future__ import annotations

import statistics
import sys
from typing import Dict, List, Optional

from . import analyze, catalog, steady

KS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 16)


def _gap(r: Optional[dict]) -> Optional[float]:
    estimate = steady.window(r) if r else {}
    return estimate.get("value") if estimate.get("stable") else None


def _c(r: dict, g: int = 1) -> List[Optional[int]]:
    estimate = steady.window(r)
    if not estimate.get("stable"):
        return []
    groups = [analyze.steady(r, i)["c"] for i in range(estimate["start"], len(r["w_gaps"]))]
    values = [[c for _, c in group] for group in groups]
    # A constant WMMA gap alone does not establish stable item offsets.
    return values[0] if values and all(v == values[0] for v in values) else []


def _tag(w: str) -> str:
    return w.replace("wmma_", "", 1)


def derive(w: str, wm: Dict[str, dict] = None, al: Dict[str, dict] = None) -> Optional[Dict]:
    wm = analyze.load("wmma") if wm is None else wm
    al = analyze.load("alulat") if al is None else al
    t = _tag(w)
    case = lambda s: wm.get("w_{}_{}".format(t, s))
    base = _gap(case("v0"))
    if base is None:
        return None
    gaps = {k: _gap(case("v{}".format(k))) for k in KS if case("v{}".format(k))}
    fit = [k for k, g in gaps.items() if g is not None and g <= base]
    s = max(fit) if fit else 0
    slots = sorted(c for c in _c(case("v{}".format(s))) if c is not None) if s else []
    over = [k for k in sorted(gaps) if k > s and gaps[k] is not None]
    free = None
    if over:
        cs = [c for c in _c(case("v{}".format(over[0]))) if c is not None]
        free = cs[s] if len(cs) > s else None
    steps = [(gaps[b] - gaps[a]) / (b - a) for a, b in zip(over, over[1:])]
    # beyond the slots: discrete extra positions (valu_ext), then back-to-back from valu_free on
    ext = []
    if over:
        cs = sorted(c for c in _c(case("v{}".format(over[-1]))) if c is not None)
        i = len(cs) - 1
        while i > 0 and cs[i] - cs[i - 1] == 1:
            i -= 1
        if cs and len(cs) - i >= 3 and cs[i] <= base + 4:   # later holes are not window structure
            free = cs[i]
            ext = [c for c in cs[:i] if c not in slots]
    out = {"interval": base, "valu_slots": slots, "valu_ext": ext, "valu_free": free,
           "overflow": statistics.median(steps) if steps else None,
           "valu_gaps": {k: g for k, g in gaps.items()}}
    ch = {p: _gap(case("chain{}".format(p))) for p in (1, 2, 3, 4) if case("chain{}".format(p))}
    out["chain"] = ch
    out["acc_chain"] = ch.get(1)
    r0 = al.get("al_{}_va0".format(w))
    if r0 and not r0.get("error"):
        s = [v for _c, v in analyze.stream_issue(r0)]
        if s and s[0] is not None and s[-1] is not None:
            out["latency"] = s[-1] - s[0] - 1
    out["wait_gap"] = _gap(al.get("alw_{}".format(w)))
    for kind, key in (("t", "trans"), ("s", "salu")):
        rs = {k: case("{}{}".format(kind, k)) for k in (1, 2, 4)}
        out[key + "_c"] = {k: _c(r) for k, r in rs.items() if r and not r.get("error")}
        out[key + "_gaps"] = {k: _gap(r) for k, r in rs.items() if r and not r.get("error")}
    return out


def derive_all(classes: List[str] = None) -> Dict[str, Dict]:
    wm, al = analyze.load("wmma"), analyze.load("alulat")
    wm = dict(wm)
    wm.update({n.removesuffix("_steady16"): r for n, r in analyze.load("wmma_steady").items()
               if not r.get("error")})
    out = {}
    for w in classes or catalog.names("wmma"):
        d = derive(w, wm, al)
        if d:
            out[w] = d
    return out


def fingerprint(d: Dict) -> tuple:
    """Behaviour key: classes with equal keys schedule identically in the wmma family."""
    return (d["interval"], tuple(d["valu_slots"]), d["valu_free"], d["overflow"], d["acc_chain"],
            d.get("latency"), d.get("wait_gap"),
            tuple(sorted((k, tuple(v)) for k, v in d["trans_c"].items())),
            tuple(sorted((k, tuple(v)) for k, v in d["salu_c"].items())))


def derive_window(w: str, interval: float, nslots: int, ww: Dict[str, dict] = None) -> Dict[str, Dict]:
    """wmmawin facts for representative w: per class X
      gap {k: W gap}       X*k alone in each window
      fit                  largest k (1/2/4/8) that keeps the bare interval (0: even one X stretches it)
      c                    issue offsets of the X's in the k = 8 window (where the hardware put them)
      step                 extra cycles per X beyond the fit (gap(8)-gap(4))/4 or (gap(4)-gap(2))/2
      with_slots {k: gap}  slot VALUs first, then X*k
      before_slots         gap with one X ahead of the slot VALUs"""
    ww = analyze.load("wmmawin") if ww is None else ww
    t = _tag(w)
    out = {}
    for x in sorted({r["meta"]["x"] for n, r in ww.items() if r.get("meta", {}).get("wmma") == w}):
        case = lambda s: ww.get("ww_{}__{}_{}".format(t, x, s))
        gap = {k: _gap(case(str(k))) for k in (1, 2, 4, 8)}
        gap = {k: g for k, g in gap.items() if g is not None}
        if not gap:
            continue
        fit = max([k for k, g in gap.items() if g <= interval] or [0])
        step = None
        for a, b in ((4, 8), (2, 4), (1, 2)):
            if a in gap and b in gap and gap[b] > interval:
                step = (gap[b] - max(gap[a], interval)) / (b - max(a, fit))
                break
        r8 = case("8")
        out[x] = {"gap": gap, "fit": fit, "step": step,
                  "c": _c(r8) if r8 and not r8.get("error") else [],
                  "with_slots": {k: _gap(case("v{}_{}".format(nslots, k))) for k in (1, 2)},
                  "before_slots": _gap(case("1_v{}".format(nslots)))}
    return out


def derive_mix(mx: Dict[str, dict] = None) -> Dict[str, Dict]:
    """wmmamix facts: {"a|b": {"bare": [gap a->b, gap b->a], "slots": [...]}} (steady medians)."""
    mx = analyze.load("wmmamix") if mx is None else mx
    out = {}
    for n, r in mx.items():
        if r.get("error") or not r.get("w_gaps"):
            continue
        m = r["meta"]
        g = r["w_gaps"]          # g[i] = W(group i+1) - W(group i); even groups are a
        ab = statistics.median(g[2:-1:2]) if g[2:-1:2] else None
        ba = statistics.median(g[1:-1:2]) if g[1:-1:2] else None
        out.setdefault("{}|{}".format(m["a"], m["b"]), {})["bare" if m["v"] == 0 else "slots"] = [ab, ba]
    return out


def window_key(d: Dict) -> tuple:
    """Issue-window key: classes with equal keys leave the same holes between WMMAs."""
    return (d["interval"], tuple(d["valu_slots"]), d["valu_free"],
            tuple(sorted((k, tuple(v)) for k, v in d["trans_c"].items())),
            tuple(sorted((k, tuple(v)) for k, v in d["salu_c"].items())))


def groups(rows: Dict[str, Dict], key=window_key) -> Dict[str, List[str]]:
    """{representative: members}; the representative is the shortest (base) name."""
    by: Dict[tuple, List[str]] = {}
    for w, d in rows.items():
        by.setdefault(key(d), []).append(w)
    return {min(ws, key=lambda w: (len(w), w)): sorted(ws) for ws in by.values()}


def main(argv):
    rows = derive_all(argv or None)
    print("{:46s} {:>4s} {:18s} {:>4s} {:>4s} {:>5s} {:>4s} {:>4s}".format(
        "class", "int", "valu slots", "free", "ovf", "chain", "lat", "wait"))
    for w, d in rows.items():
        f = lambda x: "-" if x is None else "{:g}".format(x)
        print("{:46s} {:>4s} {:18s} {:>4s} {:>4s} {:>5s} {:>4s} {:>4s}".format(
            w, f(d["interval"]), ",".join(map(str, d["valu_slots"])) or "-", f(d["valu_free"]), f(d["overflow"]),
            f(d["acc_chain"]), f(d.get("latency")), f(d.get("wait_gap"))))


if __name__ == "__main__":
    main(sys.argv[1:])
