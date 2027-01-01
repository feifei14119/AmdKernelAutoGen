"""Claim tests: hardware tests the agent writes for theory claims it cannot settle
from the prior material, run during the self-study and judged automatically.

    python3 -m selfstudy.claimtest list              # claims with a test and their state
    python3 -m selfstudy.claimtest run [ID ...] [--force] [--dry]   # GPU; --dry assembles every case
    python3 -m selfstudy.claimtest judge             # re-judge stored data (no GPU)

run measures the tests without data; ID / --force re-measure, which in the bundled
results needs a copy (SELFSTUDY_RESULTS=/tmp/...) or SELFSTUDY_OVERWRITE=1 (append-only).

A claim (theory/claims.json, verify = "hw") carries the test in "test".
Two kinds:

timing - issue cycles from the ATT trace (study.py machinery, raw family "claims"):

  "test": {"kind": "timing",
    "reset": ["raw line", ...],       optional: run before every claim case (undo a setup of another case)
    "cases": {
      "direct": {"groups": [["v_add_f32", "ds_store_b32", "s_set_vgpr_msb_dst", "v_add_f32"]]},
      "burst":  {"stream": ["wmma_f32_16x16x32_f16", ...], "setup": ["s_setreg_imm32_b32 ..."]}},
    "expect": [{"lhs": {"case": "direct", "span": [1, 3]}, "op": ">=",
                "rhs": {"case": "noset", "span": [1, 2]}, "plus": 2, "note": "..."}]}

  case fields: groups (items after each measured WMMA; one group is repeated 4 times),
  stream (no WMMA), wmma (class, default the reference WMMA), pre, setup, acc_period,
  warmup (WMMAs before the measured groups, default 2; 0 = group 0 starts right after the loop back edge),
  threads (launch block size, default 32 = one wave; 64 / 96 / 128 put copies of the case on the
  other SIMDs of the WGP, the trace follows the wave on SIMD 0; such cases never enter the fit).
  Items are catalog classes or "!raw assembly".
  Metrics: {"case", "at": i} issue cycle of item i (groups: steady group, relative to its WMMA;
  stream: relative to the first item); {"case", "span": [i, j]} = at j - at i;
  {"case", "gap": true} steady WMMA-to-WMMA gap; {"case", "gaps": "min" | "max"};
  "group": g picks measured group g instead of the steady group 1 (at / span / gap).
  Untraced items (s_set_vgpr_msb, s_nop) have no cycle: measure around them.

correctness - results compared bit for bit (hazard.py machinery):

  "test": {"kind": "correctness", "mode": 2, "fillers": ["v_nop"], "ks": [0, 1, 2],
    "cases": {"raw": {"wmma": "<class for register init>", "pre": [...],
                      "producer": ["v_exp_f32 v200, v202"], "consumer": ["v_add_f32 v201, v200, v202"],
                      "result": [201, 201], "stale": "drop" | "swap" | [lines], "ref": [lines]}},
    "expect": [{"lhs": {"case": "raw", "filler": "v_nop", "k": 0}, "op": "!=", "rhs": "ok"},
               {"lhs": {"case": "raw", "filler": "v_nop", "min_safe": true}, "op": "<=", "rhs": 1}]}

  block = pre + producer + filler * k + consumer; ref (default: filler -> s_wait_alu 0 + 4 x s_nop 7)
  and stale ("drop": producer removed; "swap": consumer, s_wait_alu 0, producer; or explicit lines)
  are the two answers the result is compared with; a case whose ref == stale is not sensitive and
  its checks are inconclusive.  Placeholders: {W} / {W2} = the WMMA writing D1 / D2, {D1} {D2} {NEW}.
  Register map (hazard._init): A v8.., B v24.., scale / index v40..47, D1 v64.., D2 v96.., v200 = 0,
  fillers write v232..239; everything else is uninitialised - set it in pre.
  Fillers: v_nop, v_add, v_exp, s_nop or custom {"name": {"before": [...], "item": "... v{r} ...",
  "after": [...]}} ({r} = 232 + i % 8, {i} = index).  Verdicts: ok, flaky, stale, other;
  min_safe = smallest k from which every larger probed k is ok (None = never: compares as infinite).

Every check: lhs op rhs (+ plus), op in == != < <= > >=.  Claim status: all checks true ->
confirmed, any false -> contradicted, otherwise unverified (missing data / not sensitive).

"require": [checks or {"claim": "<id>", "status": "confirmed"}] - preconditions that make the
test meaningful (the setup took effect, the control behaves as assumed, another claim holds).
Any requirement not met -> unverified (the test cannot decide), never contradicted: then fix
the test or record what blocks it in evidence.note.
Results: results/claim_tests.json; theory verify takes the status from there (evidence.override
still wins) and the skill lists the claims as hardware-confirmed experience.
"""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Dict, List, Optional, Tuple

from . import paths, theory

FAMILY = "claims"
OUT = os.path.join(paths.RESULTS, "claim_tests.json")
KINDS = ("timing", "correctness")
OPS = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
       "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}
INF = 10 ** 6


def tested() -> List[Dict]:
    return [c for c in theory.claims() if c.get("test")]


def case_name(cid: str, case: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", cid) + "__" + case


# --- format ---------------------------------------------------------------------
def problems(c: Dict) -> List[str]:
    t, cid = c["test"], c.get("id", "?")
    errs = []
    if t.get("kind") not in KINDS:
        return ["{}: test.kind must be one of {}".format(cid, KINDS)]
    cases = t.get("cases") or {}
    if not cases:
        errs.append("{}: test has no cases".format(cid))
    if not t.get("expect"):
        errs.append("{}: test has no expect".format(cid))
    for name, cs in cases.items():
        if not re.fullmatch(r"[A-Za-z0-9_]+", name):
            errs.append("{}: case name {!r} must be [A-Za-z0-9_]+".format(cid, name))
        if cs.get("threads", 32) not in (32, 64, 96, 128):
            errs.append("{}: case {} threads must be 32 / 64 / 96 / 128".format(cid, name))
        if t["kind"] == "timing" and bool(cs.get("groups")) == bool(cs.get("stream")):
            errs.append("{}: timing case {} needs exactly one of groups / stream".format(cid, name))
        if t["kind"] == "correctness" and not (cs.get("producer") or cs.get("consumer")):
            errs.append("{}: correctness case {} needs producer / consumer".format(cid, name))
    ids = {x.get("id") for x in theory.claims()}
    for e in t.get("expect", []) + t.get("require", []):
        if "claim" in e:
            if e["claim"] not in ids:
                errs.append("{}: require refers to unknown claim {!r}".format(cid, e["claim"]))
            continue
        if e.get("op") not in OPS:
            errs.append("{}: expect op {!r} unknown".format(cid, e.get("op")))
        for side in ("lhs", "rhs"):
            m = e.get(side)
            if isinstance(m, dict) and m.get("case") not in cases:
                errs.append("{}: expect {} refers to unknown case {!r}".format(cid, side, m.get("case")))
        if not isinstance(e.get("lhs"), dict):
            errs.append("{}: expect lhs must be a metric".format(cid))
    return errs


# --- timing ---------------------------------------------------------------------
def timing_cases() -> list:
    """Cases of the study family "claims" (every timing test of claims.json)."""
    from .kernel import Case
    tests = [c for c in tested() if c["test"].get("kind") == "timing"]
    reset = list(dict.fromkeys(l for c in tests for l in c["test"].get("reset", [])))
    out = []
    for c in tests:
        for name, cs in c["test"]["cases"].items():
            kw = {k: cs[k] for k in ("wmma", "pre", "acc_period", "wmmas", "threads", "warmup") if k in cs}
            groups = cs.get("groups")
            if groups and len(groups) == 1:
                groups = groups * 4
            out.append(Case(case_name(c["id"], name), groups=groups or [], stream=cs.get("stream"),
                            setup=reset + list(cs.get("setup", [])),
                            meta={"claim": c["id"], "case": name}, **kw))
    return out


def _issue(r: Dict, stream: bool, group: int = 1) -> List:
    from . import analyze
    if stream:
        return [x for _c, x in analyze.stream_issue(r)]
    return [x for _c, x in analyze.steady(r, group)["c"]]


def timing_metric(m: Dict, cid: str, raw: Dict, spec: Dict):
    r = raw.get(case_name(cid, m["case"]))
    if not r or r.get("error"):
        return None
    stream = bool(spec["cases"][m["case"]].get("stream"))
    g = m.get("group", 1)
    if "gap" in m or "gaps" in m:
        from . import analyze
        gaps = [x for x in analyze.steady(r)["gaps"] if x is not None]
        if "gaps" in m:
            return (min if m["gaps"] == "min" else max)(gaps) if gaps else None
        return analyze.steady(r, g)["gap"]
    xs = _issue(r, stream, g)
    at = lambda i: xs[i] if 0 <= i < len(xs) else None
    if "at" in m:
        return at(m["at"])
    if "span" in m:
        a, b = at(m["span"][0]), at(m["span"][1])
        return None if a is None or b is None else b - a
    return None


# --- correctness ----------------------------------------------------------------
def _fill(f, k: int) -> List[str]:
    from . import hazard
    if isinstance(f, dict):
        body = [f["item"].format(i=i, r=232 + i % 8) for i in range(k)]
        return list(f.get("before", [])) + body + list(f.get("after", []))
    return [hazard.FILLERS[f](i) for i in range(k)]


def _subst(lines: List[str], w: str) -> List[str]:
    from . import catalog, hazard
    rep = {"{W}": catalog.wmma_text(w, hazard.D1), "{W2}": catalog.wmma_text(w, hazard.D2),
           "{D1}": str(hazard.D1), "{D2}": str(hazard.D2), "{NEW}": "0x{:x}".format(hazard.NEW)}
    out = []
    for l in lines:
        for k, v in rep.items():
            l = l.replace(k, v)
        out.append(l)
    return out


def mode_of(t: Dict) -> int:
    from . import hazard
    return t.get("mode", hazard.default_modes()[0])


def correctness_blocks(c: Dict) -> List[Tuple[str, List[Tuple[dict, List[str]]]]]:
    """[(wmma class, [(meta, lines)])] of one correctness claim, hazard.build format."""
    from . import catalog, hazard
    t = c["test"]
    fillers = t.get("fillers") or list(hazard.FILLERS)
    fillers = fillers if isinstance(fillers, dict) else {f: f for f in fillers}
    ks = t.get("ks") or list(hazard.KS)
    out = []
    for name, cs in t["cases"].items():
        w = cs.get("wmma") or catalog.REF_WMMA
        S = lambda key: _subst(cs.get(key, []), w)
        pre, prod, cons = S("pre"), S("producer"), S("consumer")
        ref = pre + _subst(cs["ref"], w) if "ref" in cs else pre + prod + ["s_wait_alu 0"] + ["s_nop 7"] * 4 + cons
        st = cs.get("stale", "drop")
        stale = pre + (_subst(st, w) if isinstance(st, list) else
                       cons + ["s_wait_alu 0"] + prod if st == "swap" else cons)
        res = tuple(cs.get("result", (200, 200)))
        bl = []
        for ds in hazard.DATASETS:
            meta = lambda f, k: {"cls": w, "test": "{}/{}".format(c["id"], name), "filler": f, "k": k,
                                 "res": res, "ds": ds}
            bl.append((meta("ref", None), ref))
            bl.append((meta("stale", None), stale))
            for fname, f in fillers.items():
                for k in ks:
                    bl.append((meta(fname, k), pre + prod + _fill(f, k) + cons))
        out.append((w, bl))
    return out


def run_correctness(cs: List[Dict], dry: bool = False) -> Dict:
    """{"<id>/<case>": verdict record} for the correctness claims cs (grouped by SCHED_MODE)."""
    from . import capture, hazard
    out = {}
    by_mode: Dict[int, list] = {}
    for c in cs:
        by_mode.setdefault(mode_of(c["test"]), []).extend(correctness_blocks(c))
    for mode, wbl in by_mode.items():
        batches, cur, n = [], [], 0
        for w, bl in wbl:
            if cur and n + len(bl) > hazard.MAX_BLOCKS:
                batches.append(cur)
                cur, n = [], 0
            cur.append((w, bl))
            n += len(bl)
        if cur:
            batches.append(cur)
        for b in batches:
            k, metas = hazard.build("claim_probe", b, mode if mode >= 0 else None)
            if dry:
                capture.assemble(k, os.path.join(paths.WORK, "claimtest"))
                print("  claim_probe assembled ({} blocks, SCHED_MODE {})".format(len(metas), mode), flush=True)
                continue
            _entry, res = hazard.judge(metas, [hazard.run(k) for _ in range(hazard.REPEAT)])
            for _w, tests in res.items():
                for tname, rec in tests.items():
                    out[tname] = dict(rec, mode=mode)
    return out


def correctness_metric(m: Dict, cid: str, raw: Dict):
    rec = raw.get("{}/{}".format(cid, m["case"]))
    if not rec or not rec.get("sensitive"):
        return None
    f = m.get("filler", "v_nop")
    if m.get("min_safe"):
        if f not in rec:
            return None
        v = rec.get(f + "_min_safe")
        return INF if v is None else v
    return rec.get(f, {}).get(str(m.get("k", 0)))


# --- judge ----------------------------------------------------------------------
def load(own: bool = False) -> Dict:
    """Results of the current results dir, else the bundled ones (readers);
    own=True: only the current results dir (what this run has measured)."""
    for p in (OUT,) if own else (OUT, os.path.join(paths.BUNDLED, "claim_tests.json")):
        if os.path.exists(p):
            with open(p) as f:
                return json.load(f)
    return {"raw": {}, "claims": {}}


def judge_claim(c: Dict, raw_t: Dict, raw_c: Dict, done: Dict) -> Dict:
    t = c["test"]
    if t["kind"] == "timing":
        val = lambda m: timing_metric(m, c["id"], raw_t, t)
    else:
        val = lambda m: correctness_metric(m, c["id"], raw_c)

    def check(e):
        if "claim" in e:
            got = done.get(e["claim"], {}).get("status")
            return {"expect": "claim {} is {}".format(e["claim"], e.get("status", "confirmed")), "lhs": got,
                    "rhs": e.get("status", "confirmed"), "ok": got == e.get("status", "confirmed"),
                    "note": e.get("note", "")}
        lhs = val(e["lhs"])
        rhs = val(e["rhs"]) if isinstance(e.get("rhs"), dict) else e.get("rhs")
        if isinstance(rhs, (int, float)) and e.get("plus"):
            rhs = rhs + e["plus"]
        ok = None if lhs is None or rhs is None else bool(OPS[e["op"]](lhs, rhs))
        return {"expect": describe(e), "lhs": lhs, "rhs": rhs, "ok": ok, "note": e.get("note", "")}
    require = [check(e) for e in t.get("require", [])]
    checks = [check(e) for e in t["expect"]]
    oks = [x["ok"] for x in checks]
    if not all(x["ok"] for x in require):
        status = "unverified"
    else:
        status = "contradicted" if False in oks else "confirmed" if oks and all(oks) else "unverified"
    data = {}
    for name in t["cases"]:
        if t["kind"] == "timing":
            r = raw_t.get(case_name(c["id"], name))
            if r and not r.get("error"):
                data[name] = _issue(r, bool(t["cases"][name].get("stream")))
        else:
            rec = raw_c.get("{}/{}".format(c["id"], name))
            if rec:
                data[name] = {k: v for k, v in rec.items() if k not in ("datasets", "ref_stable")}
    return {"kind": t["kind"], "status": status, "require": require, "checks": checks, "data": data}


def describe(e: Dict) -> str:
    def m(x):
        if not isinstance(x, dict):
            return json.dumps(x)
        if "span" in x:
            s = "{}[{}→{}]".format(x["case"], *x["span"])
        elif "at" in x:
            s = "{}[{}]".format(x["case"], x["at"])
        elif "gaps" in x:
            s = "{}.gaps.{}".format(x["case"], x["gaps"])
        elif "gap" in x:
            s = "{}.gap".format(x["case"])
        elif x.get("min_safe"):
            s = "{}.{}.min_safe".format(x["case"], x.get("filler", "v_nop"))
        else:
            s = "{}.{}@k={}".format(x["case"], x.get("filler", "v_nop"), x.get("k", 0))
        return s + ("@g{}".format(x["group"]) if "group" in x else "")
    return "{} {} {}{}".format(m(e["lhs"]), e["op"], m(e.get("rhs")),
                               " + {}".format(e["plus"]) if e.get("plus") else "")


def judge(save: bool = True) -> Dict:
    d = load(own=save)
    raw_t = paths.load_raw(FAMILY)
    done: Dict = {}
    for c in sorted(tested(), key=lambda c: any("claim" in e for e in c["test"].get("require", []))):
        done[c["id"]] = judge_claim(c, raw_t, d.get("raw", {}), done)
    d["claims"] = done
    if save:
        os.makedirs(paths.RESULTS, exist_ok=True)
        paths.save_measurements(OUT, d, raw_key="raw")
    return d


def run(ids: Optional[List[str]] = None, force: bool = False, dry: bool = False) -> Dict:
    from . import study
    cs = [c for c in tested() if not ids or c["id"] in ids]
    timing = [c for c in cs if c["test"]["kind"] == "timing"]
    if timing:
        names = {case_name(c["id"], n) for c in timing for n in c["test"]["cases"]}
        if ids or force:
            study.run_family(FAMILY, dry=dry, only=names)
        else:
            study.run_family(FAMILY, dry=dry)
    d = load(own=True)
    corr = [c for c in cs if c["test"]["kind"] == "correctness"]
    if not (force or ids or dry):
        corr = [c for c in corr if any("{}/{}".format(c["id"], n) not in d.get("raw", {})
                                       for n in c["test"]["cases"])]
    if corr and not dry:
        paths.guard_overwrite("claimtest", [k for c in corr for k in ("{}/{}".format(c["id"], n)
                                            for n in c["test"]["cases"]) if k in d.get("raw", {})])
    if corr:
        print("[claims] {} correctness tests".format(len(corr)), flush=True)
        res = run_correctness(corr, dry=dry)
        if not dry:
            d.setdefault("raw", {}).update(res)
            os.makedirs(paths.RESULTS, exist_ok=True)
            paths.save_measurements(OUT, d, raw_key="raw")
    return {} if dry else judge()


MEANING = {"confirmed": "资料的说法成立", "contradicted": "资料的说法不成立，**以实测为准**",
           "unverified": "测试判定不了（前提不成立或数据不足），见说明"}


def _case_lines(kind: str, cs: Dict, fillers) -> List[str]:
    if kind == "timing":
        L = ["setup: " + "; ".join(cs["setup"])] if cs.get("setup") else []
        if cs.get("threads", 32) != 32:
            L.append("threads: {}（{} 个 wave 同时跑本用例，计时取 SIMD 0 上的 wave）".format(cs["threads"], cs["threads"] // 32))
        if cs.get("stream"):
            n = len(cs["stream"])
            L += ["{:>2}  {}".format(i, x) for i, x in enumerate(cs["stream"])] if n <= 12 else \
                 ["{} 条：{}".format(n, ", ".join(cs["stream"]))]
        else:
            if cs.get("warmup", 2) != 2:
                L.append("warmup: {}{}".format(cs["warmup"], "（第 0 组紧跟循环回边）" if cs["warmup"] == 0 else ""))
            L += ["WMMA {} 后：".format(cs.get("wmma", "(参考 WMMA)"))]
            L += ["{:>2}  {}".format(i, x) for i, x in enumerate(cs["groups"][0])]
        return L
    from . import catalog
    w = cs.get("wmma") or catalog.REF_WMMA
    L = _subst(list(cs.get("pre", [])) + list(cs.get("producer", [])), w)
    L.append("<filler × k：{}>".format(", ".join(fillers)))
    L += _subst(list(cs.get("consumer", [])), w)
    L.append("// 比较 v{}..v{}；stale = {}".format(*cs.get("result", (200, 200)),
                                                   "显式程序" if isinstance(cs.get("stale"), list)
                                                   else cs.get("stale", "drop")))
    return L


def markdown(report: List[Dict]) -> str:
    """references/experience.md: every claim settled (or attempted) on the hardware."""
    d = load().get("claims", {})
    claims = {c["id"]: c for c in theory.claims()}
    by = {r["id"]: r for r in report}
    order = {"contradicted": 0, "confirmed": 1, "unverified": 2}
    ids = sorted((i for i in d if i in claims), key=lambda i: (order.get(by.get(i, {}).get("status"), 3), i))
    L = ["# 实测经验（{}）".format(paths.TARGET), "",
         "理论阶段从手册、设计方图表和已有经验推不出、或资料之间有冲突的结论，由 Agent 写成测试用例"
         "（claims.json 的 `test`），在自学阶段上机自动判定。本文件列出全部判定结果、用例和原始数据，"
         "是这些问题的可信结论；资料与本文件不一致时以本文件为准。", "",
         "状态：" + "；".join("{} = {}".format(k, v) for k, v in MEANING.items()) + "。", ""]
    cnt = {s: sum(1 for i in ids if by.get(i, {}).get("status") == s) for s in order}
    L += ["共 {} 条：contradicted {}，confirmed {}，unverified {}。".format(
        len(ids), cnt["contradicted"], cnt["confirmed"], cnt["unverified"]), ""]
    L += ["| 结论 | 状态 | 一句话 |", "|---|---|---|"]
    for i in ids:
        L.append("| [`{}`](#{}) | {} | {} |".format(i, re.sub(r"[^a-z0-9_-]", "", i.lower()),
                                                  by.get(i, {}).get("status", "-"), _gist(claims[i], by.get(i, {}))))
    L.append("")
    for i in ids:
        c, r, res = claims[i], by.get(i, {}), d[i]
        t = c["test"]
        L += ["## {}".format(i), "",
              "- 资料结论：{}".format(c["statement"]),
              "- 来源：{}".format("; ".join(theory._src(s) for s in c.get("sources", []))),
              "- 状态：**{}**（{}）".format(r.get("status", res["status"]), MEANING.get(r.get("status", res["status"]), ""))]
        if c.get("evidence", {}).get("note"):
            L.append("- 说明：{}".format(c["evidence"]["note"]))
        mode = "，SCHED_MODE {}".format(mode_of(t)) if t["kind"] == "correctness" else ""
        L += ["- 测试：{}{}".format({"timing": "发射时序（ATT）", "correctness": "结果逐位比对"}[t["kind"]], mode), ""]
        fillers = list(t.get("fillers") or ["v_nop", "v_add", "v_exp", "s_nop"])
        if isinstance(t.get("fillers"), dict):
            L += ["filler（k 条 item，前后各加 before / after）：", ""]
            L += ["- `{}`：{}".format(n, " ; ".join(f.get("before", []) + ["{} × k".format(f["item"])] + f.get("after", [])))
                  for n, f in t["fillers"].items()]
            L.append("")
        for name, cs in t["cases"].items():
            L += ["`{}`：".format(name), "", "```text"] + _case_lines(t["kind"], cs, fillers) + ["```", ""]
        rows = [("前提", x) for x in res.get("require", [])] + [("判定", x) for x in res["checks"]]
        L += ["| | 条件 | 实测 | 结果 | 含义 |", "|---|---|---|---|---|"]
        for tag, x in rows:
            L.append("| {} | `{}` | {} vs {} | {} | {} |".format(
                tag, x["expect"].replace("|", "\\|"), _v(x["lhs"]), _v(x["rhs"]),
                {True: "✓", False: "✗", None: "无数据"}[x["ok"]], x["note"]))
        L.append("")
        if res.get("data"):
            L += ["原始数据：", "", "```text"]
            for name, v in res["data"].items():
                if t["kind"] == "timing":
                    L.append("{:12s} 发射拍 {}".format(name, v))
                else:
                    fs = {k: v[k] for k in v if isinstance(v[k], dict)}
                    L.append("{:12s} sensitive={} {}".format(name, v.get("sensitive"), " ".join(
                        "{}:{}".format(f, ",".join("{}={}".format(k, s) for k, s in sorted(ks.items(), key=lambda x: int(x[0]))))
                        for f, ks in fs.items())))
            L += ["```", ""]
    return "\n".join(L) + "\n"


def _v(x):
    return "∞" if x == INF else "-" if x is None else x


def _gist(c: Dict, r: Dict) -> str:
    if c.get("evidence", {}).get("note") and r.get("status") != "confirmed":
        return c["evidence"]["note"].split("；")[0].split("（")[0]
    return ("不成立：" if r.get("status") == "contradicted" else "") + c["statement"]


def show(d: Dict) -> None:
    for c in tested():
        r = d.get("claims", {}).get(c["id"])
        print("  {:12s} {:11s} {}".format(r["status"] if r else "not run", c["test"]["kind"], c["id"]))
        for tag, key in (("require", "require"), ("expect", "checks")):
            for x in (r or {}).get(key, []):
                print("      {:7s} {:5s} {}  (lhs={}, rhs={}){}".format(
                    tag, {True: "ok", False: "FAIL", None: "n/a"}[x["ok"]], x["expect"], x["lhs"], x["rhs"],
                    "  " + x["note"] if x["note"] else ""))


def main(argv):
    if not argv or argv[0] in ("-h", "--help") or argv[0] not in ("list", "run", "judge"):
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    errs = [e for c in tested() for e in problems(c)]
    for e in errs:
        print("  error:", e)
    if errs:
        return 1
    flags = {a for a in argv[1:] if a.startswith("--")}
    ids = [a for a in argv[1:] if not a.startswith("--")]
    unknown = set(ids) - {c["id"] for c in tested()}
    if unknown:
        print("no test for:", " ".join(sorted(unknown)))
        return 2
    if argv[0] == "list":
        show(load())
        return 0
    if argv[0] == "judge":
        show(judge())
        return 0
    d = run(ids, force="--force" in flags, dry="--dry" in flags)
    if d:
        show(d)
        print("wrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
