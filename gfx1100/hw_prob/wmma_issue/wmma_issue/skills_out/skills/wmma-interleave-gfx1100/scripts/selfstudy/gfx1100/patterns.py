"""Export every learned WMMA scheduling fact as a pattern catalogue that a static
analyser can use without running anything.

    python3 -m selfstudy.gfx1100.patterns [--out DIR]

Inputs (all produced by this package): the wmma / alulat / wmmawin / wmmamix
families (wmmafit.py), the correctness probes (hazard.py), the hardware
legality check (hwcheck.py) and the operand forms (isa.py).

Outputs in DIR (default: results/):
  wmma_patterns.json   machine-readable catalogue (schema "wmma-patterns/1")
  wmma_patterns.md     the same content as a Chinese reference document
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
from typing import Dict, List, Optional

from . import catalog, hazard, hwcheck, wmmafit, paths, priors

PKG = os.path.basename(paths.HERE)

SCHEMA = "wmma-patterns/1"
HAZARD_TESTS = {
    "d_valu0": "VALU 读前一 WMMA 的 D（第一个 DWORD）",
    "d_valuN": "VALU 读前一 WMMA 的 D（最后一个 DWORD）",
    "waw_d": "VALU 写前一 WMMA 的 D（WAW）",
    "war_a": "VALU 写前一 WMMA 的 A（WAR）",
    "war_b": "VALU 写前一 WMMA 的 B（WAR）",
    "da": "下一 WMMA 的 A 读前一 WMMA 的 D",
    "db": "下一 WMMA 的 B 读前一 WMMA 的 D",
    "dc": "下一 WMMA 的 C 读前一 WMMA 的 D（累加链；swmmac 为原位累加）",
    "va": "VALU 写 A，随后 WMMA 读 A",
    "vb": "VALU 写 B，随后 WMMA 读 B",
    "vc": "VALU 写 C，随后 WMMA 读 C",
    "vs": "VALU 写 scale VGPR，随后 scale WMMA 读",
    "ss": "SALU 写 scale SGPR，随后 scale WMMA 读",
    "vi": "VALU 写 sparse index，随后 swmmac 读",
}
X_NOTE = {"s_set_vgpr_msb_same": "无 ATT 记录，容量按间隔推断"}


def _r(x):
    return None if x is None else (int(x) if float(x).is_integer() else round(float(x), 2))


# --- hazard summary -----------------------------------------------------------
def hazard_summary(hz: Dict) -> Dict[str, Dict[str, Dict]]:
    """{class: {test: {valu, trans, s_nop, status}}}; the larger value of the
    probed SCHED_MODEs, VALU = max(v_nop, independent v_add).  status: "measured";
    "unmeasurable" (the result does not depend on the order, e.g. a D DWORD the
    instruction leaves unchanged; all counts None); counts that stay None under
    "measured" were not safe even at the largest probed distance (hazard.KS[-1])."""
    modes = [m for m in hz if m not in ("entry_mode",)]
    out: Dict[str, Dict[str, Dict]] = {}
    for m in modes:
        for w, ts in hz[m].items():
            for t, v in ts.items():
                cur = out.setdefault(w, {}).setdefault(t, {"valu": 0, "trans": 0, "s_nop": 0, "sensitive": True})
                cur["sensitive"] = cur["sensitive"] and v["sensitive"]
                vals = {"valu": [v.get("v_nop_min_safe"), v.get("v_add_min_safe")],
                        "trans": [v.get("v_exp_min_safe")], "s_nop": [v.get("s_nop_min_safe")]}
                for k, xs in vals.items():
                    if cur[k] is None or any(x is None for x in xs):
                        cur[k] = None
                    else:
                        cur[k] = max([cur[k]] + xs)
    for w, ts in out.items():
        for t, v in ts.items():
            v["status"] = "measured" if v.pop("sensitive") else "unmeasurable"
            if v["status"] == "unmeasurable":
                v["valu"] = v["trans"] = v["s_nop"] = None
    return out


def group_hazard(members: List[str], hs: Dict[str, Dict[str, Dict]]) -> Dict[str, Dict]:
    """Most conservative value over the members that have the test (unsafe beats any count)."""
    out: Dict[str, Dict] = {}
    for w in members:
        for t, v in hs.get(w, {}).items():
            if v["status"] != "measured":
                continue
            cur = out.setdefault(t, {"valu": 0, "trans": 0, "s_nop": 0, "status": "measured"})
            for k in ("valu", "trans", "s_nop"):
                cur[k] = None if cur[k] is None or v[k] is None else max(cur[k], v[k])
    return out


# --- window capacity per group ------------------------------------------------
def window_patterns(rep: str, d: Dict) -> Dict[str, Dict]:
    I = d["interval"]
    out = {}
    for x, v in wmmafit.derive_window(rep, I, len(d["valu_slots"])).items():
        c8 = [c for c in v["c"] if c is not None]
        if v["gap"].get(8) is not None and v["gap"][8] <= I:
            cap = ">=8"
        elif c8:
            cap = sum(1 for c in c8 if c <= I - 1)
        else:
            cap = v["fit"]
        ws = {k: (None if g is None else _r(g - I)) for k, g in v["with_slots"].items()}
        out[x] = {"capacity": cap, "issue_c_k8": c8, "gap": {k: _r(g) for k, g in v["gap"].items()},
                  "extra_per_more": _r(v["step"]), "after_full_slots_extra": ws,
                  "before_slots_extra": None if v["before_slots"] is None else _r(v["before_slots"] - I)}
        if x in X_NOTE:
            out[x]["note"] = X_NOTE[x]
    return out


def switch_rules(groups: Dict[str, List[str]], rows: Dict[str, Dict], mix: Dict[str, Dict]) -> Dict:
    """Per target group b: does gap(a -> b) follow one formula of a for every a?"""
    gap = {}
    for k, v in mix.items():
        a, b = k.split("|")
        ab, ba = v.get("bare", [None, None])
        gap[(a, b)], gap[(b, a)] = ab, ba
    forms = {"interval(a)": lambda a: rows[a]["interval"],
             "valu_free(a)": lambda a: rows[a]["valu_free"],
             "interval(a)-1": lambda a: rows[a]["interval"] - 1,
             "interval(a)+1": lambda a: rows[a]["interval"] + 1}
    out = {}
    for b in groups:
        cand = []
        for name, f in forms.items():
            pts = [(a, g) for (a, bb), g in gap.items() if bb == b and g is not None
                   and not rows[a].get("scale_prefix")]
            if pts and all(f(a) is not None and abs(f(a) - g) < 0.6 for a, g in pts):
                cand.append(name)
        out[b] = cand[0] if cand else None
    return out


# --- build --------------------------------------------------------------------
def build() -> Dict:
    rows = wmmafit.derive_all()
    groups = wmmafit.groups(rows)
    rep_of = {m: g for g, ms in groups.items() for m in ms}
    hz = hazard.load()
    hs = hazard_summary(hz) if hz else {}
    mix = wmmafit.derive_mix()
    hw = hwcheck.load()
    classes = {}
    for w, d in rows.items():
        opc, tag = catalog.WMMA_VARIANT[w]
        f = catalog.WMMA_FORMS[opc]
        d["scale_prefix"] = "scale" in f
        classes[w] = {
            "opcode": "v_" + opc, "variant": tag or "base", "operands": catalog.wmma_widths(w),
            "example": catalog.wmma_text(w, 64), "group": rep_of[w],
            "issue": {"interval": _r(d["interval"]), "valu_slots": d["valu_slots"], "valu_ext": d["valu_ext"],
                      "valu_free": d["valu_free"], "valu_overflow": _r(d["overflow"]),
                      "valu_gap_by_count": {k: _r(g) for k, g in d["valu_gaps"].items()},
                      "trans_c": d["trans_c"], "trans_gap": {k: _r(g) for k, g in d["trans_gaps"].items()},
                      "salu_c": d["salu_c"], "salu_gap": {k: _r(g) for k, g in d["salu_gaps"].items()},
                      "acc_chain": _r(d["acc_chain"]), "acc_chain_period": {p: _r(g) for p, g in d["chain"].items()},
                      "latency": _r(d.get("latency")), "wait_gap": _r(d.get("wait_gap")),
                      "scale_prefix": d["scale_prefix"]},
            "hazard": hs.get(w, {}),
        }
    gout = {}
    for g, ms in groups.items():
        d = rows[g]
        gout[g] = {"members": ms, "interval": _r(d["interval"]), "valu_slots": d["valu_slots"],
                   "valu_ext": d["valu_ext"], "valu_free": d["valu_free"],
                   "scale_prefix": d["scale_prefix"], "window": window_patterns(g, d),
                   "hazard": group_hazard(ms, hs)}
    sw = {}
    for k, v in mix.items():
        a, b = k.split("|")
        ab, ba = v.get("bare", [None, None])
        sab, sba = v.get("slots", [None, None])
        sw["{}|{}".format(a, b)] = {"gap": _r(ab), "gap_with_slots": _r(sab)}
        sw["{}|{}".format(b, a)] = {"gap": _r(ba), "gap_with_slots": _r(sba)}
    illegal = sorted(n for n, v in hw.items() if v != "ok")
    out = {
        "schema": SCHEMA, "target": paths.TARGET,
        "status": "experimental",
        "note": "Measured probe summaries; arbitrary mixed-stream slot rules are not validated on gfx1100.",
        "conditions": {"wave": "wave32, one wave per workgroup, 64 KiB LDS per workgroup", "cache": "warm",
                       "timing_mode": "RDNA3 launch default (SCHED_MODE was not sampled in historical captures)",
                       "hazard_modes": sorted(m for m in hz if m != "entry_mode"),
                       "entry_sched_mode": None if hz.get("entry_mode") == 0xffffffff else hz.get("entry_mode"),
                       "entry_sched_mode_raw": hz.get("entry_mode")},
        "cycle_convention": "c = issue cycle minus the issue cycle of the preceding WMMA; for a scale WMMA "
                            "the WMMA_LD_SCALE prefix is the reference (the WMMA itself issues at c=1)",
        "class_naming": "opcode without v_ + optional __<tag>: fp6_fp6 / fp4_fp4 / fp8_fp4 / fp4_fp8 "
                        "(matrix_a_fmt/matrix_b_fmt), reuse (matrix_a_reuse/matrix_b_reuse), c0 (inline C), "
                        "sscale (SGPR scales); several tags: use the format tag",
        "hazard_tests": HAZARD_TESTS, "hazard_kinds": {
            "valu": "independent VALU or v_nop between producer and consumer (max of both probes)",
            "trans": "independent v_exp_f32 between producer and consumer",
            "s_nop": "s_nop 0 between producer and consumer (time only)"},
        "illegal_opcodes": illegal,
        "classes": classes, "groups": gout, "switch": sw,
        "switch_rules": switch_rules(groups, rows, mix),
        "procedure": PROCEDURE,
    }
    out["priors"] = priors.check(out)
    out["notes"] = priors.notes()
    out["notes"].append("2026-10-13 更正上述历史先验：gfx1100 有 SCHED_MODE（hwreg 26）；"
                        "旧 LLVM 助记名被拒绝不代表硬件缺失。详见 theory/execution.md。")
    return out


PROCEDURE = [
    "classify every WMMA line: class = opcode (without v_) plus the __tag of its modifiers; look up classes[class]",
    "hazards first: for every WMMA producer and every later consumer listed in hazard_tests, count the "
    "independent VALUs (or v_nop) issued in between; if the count is below hazard[test].valu the program "
    "is wrong unless an s_wait_alu va_vdst(0) separates them; trans may be counted with hazard[test].trans, "
    "SALU / s_nop only by hazard[test].s_nop; groups[g].hazard is the conservative per-group value; "
    "status 'unmeasurable' = the result does not depend on the order (no constraint); a null count with "
    "status 'measured' = unsafe at every probed distance, an s_wait_alu va_vdst(0) is required",
    "WMMA -> WMMA gap: same group -> issue.interval of the first; different groups -> switch['a|b'].gap "
    "(a, b = group representatives), gap_with_slots when the first window's VALU slots are all used",
    "D -> C on the next WMMA of the same class: gap >= issue.acc_chain (when present; otherwise the interval)",
    "window content after a WMMA: VALUs take issue.valu_slots in program order, then valu_ext, then one per "
    "cycle from valu_free; any VALU past the interval delays the next WMMA to >= valu_free and +valu_overflow "
    "per further VALU; trans ops use issue.trans_c; SALUs issue.salu_c",
    "non-VALU X in the window: groups[g].window[X].capacity copies fit without delaying the next WMMA; "
    "each further copy costs extra_per_more; with all VALU slots used, X placed after the VALUs adds "
    "after_full_slots_extra[k] cycles, placed before them before_slots_extra",
    "scale WMMA: its WMMA_LD_SCALE prefix issues in the previous WMMA's window like a VALU (a VALU slot or "
    "valu_free), so a full previous window delays it; the prefix and the WMMA stay adjacent",
    "optimisation opportunities: unused VALU slots (len(valu_slots) minus VALUs in the window), unused non-VALU "
    "capacity, windows whose content exceeds the interval (move work to windows with spare capacity, respecting "
    "dependencies), X placed after full slots where before_slots_extra is smaller",
    "for an exact timeline of a mixed window run the learned model (scripts/selfstudy/<arch>, query.py / sim.py)",
]


# --- markdown -----------------------------------------------------------------
def _fmt(x):
    if x is None:
        return "-"
    if isinstance(x, list):
        return ",".join(map(str, x)) or "-"
    return str(x)


def x_family(x: str) -> str:
    c = catalog.ALL.get(x)
    return "barrier" if x == "barrier" else c.family if c else "?"


def _window_art(g: Dict, first_x: int) -> str:
    I, S, E, F = g["interval"], set(g["valu_slots"]), set(g["valu_ext"]), g["valu_free"]
    end = max(I, F or I) + 1
    head, body = [], []
    for c in range(0, end + 1):
        head.append("{:>4}".format(c))
        if c == 0:
            s = "L" if g["scale_prefix"] else "W"
        elif c == 1 and g["scale_prefix"]:
            s = "W"
        elif c == I:
            s = "W'v" if c in E else "W'"
        elif c in S:
            s = "V"
        elif c in E:
            s = "v"
        elif F is not None and c >= F and c > I:
            s = "V+"
        elif c < first_x:
            s = " "
        else:
            s = "·"
        body.append("{:>4}".format(s))
    return "c :" + "".join(head) + "\n   " + "".join(body)


def markdown(p: Dict) -> str:
    L = []
    a = L.append
    a("# WMMA 指令排布图样（自学生成，{}）".format(p["target"]))
    a("")
    a("> 本文件由 `scripts/selfstudy/{}/patterns.py` 从实测数据自动生成，请勿手改；机器可读版本为同目录 "
      "`wmma-patterns.json`（schema `{}`）。".format(PKG, p["schema"]))
    a("")
    a("**状态：experimental**。这些表是探针摘要；任意混排的逐拍规则尚未通过验收。")
    a("")
    c = p["conditions"]
    a("**前提**：{}；cache 热；时序在 `{}` 下测得；正确性探针在 {} 下各测 3 次（模式标记={}，0xffffffff 表示无该寄存器）。"
      .format(c["wave"], c["timing_mode"], " / ".join(c["hazard_modes"]), c["entry_sched_mode"]))
    a("")
    a("**记号**：c = 该指令发射拍 − 前一条 WMMA 的发射拍。scale WMMA 以其 `WMMA_LD_SCALE` 前缀为基准"
      "（WMMA 本体在 c=1）。图中 `W` 为 WMMA，`L` 为 scale WMMA 的 LD_SCALE 前缀，`W'` 为不受阻时下一条 WMMA"
      "（scale 组为下一条的前缀）的位置，`V` 为不推迟下一条 WMMA 的 VALU 槽，`v` 为越过间隔后的单个额外槽"
      "（用它会把下一条 WMMA 推到 valu_free；`W'v` 表示与 W' 同拍），`V+` 为连续可发 VALU 的区域，"
      "`·` 为只能发非 VALU 的拍。")
    a("")
    a("**类名**：{}".format("去掉 `v_` 的 opcode，后接修饰符标签：`__fp6_fp6/__fp4_fp4/__fp8_fp4/__fp4_fp8`"
                          "（A/B 格式）、`__reuse`、`__c0`（C 为内联常数）、`__sscale`（SGPR scale）。"
                          "带多个修饰符时用格式标签对应的类。"))
    a("")
    a("## 1. 静态分析步骤")
    a("")
    steps = [
        "按类名规则把每条 WMMA 归类，查第 3 节的类型表得到所属**窗口组**、间隔、槽位、延迟与累加链。",
        "**先查正确性**（第 6 节）：对每条 WMMA 及其后读写同一寄存器的指令，数两者之间独立 VALU（或 `v_nop`）"
        "的条数，少于表中 VALU 列即为错误，除非中间有 `s_wait_alu va_vdst(0)`。trans 按 trans 列计；"
        "SALU、`s_nop` 只能按 s_nop 列计（按时间计）。`-` 表示未能测出，沿用 ISA 要求。",
        "**WMMA→WMMA 间隔**：同组取前一条的间隔；不同组查第 5 节切换表（行为前一条的组，列为后一条的组）。"
        "后一条的 C 读前一条（同类）D 时取 max(间隔, 累加链)。",
        "**窗口内容**（第 4 节）：VALU 按程序顺序占 `V` 槽，其次 `v`，再从 valu_free 起每拍一条；"
        "任何越过间隔的 VALU 都把下一条 WMMA 推到 ≥ valu_free，之后每多一条 VALU 再加 overflow 拍。"
        "非 VALU 指令 X 查该组的容量表：容量内不推迟 WMMA，超出后每条加“每多一条”拍；"
        "VALU 槽已满时，X 放在 VALU 之后加“槽满后 +k”拍，放在之前加“放在 VALU 前”拍。",
        "**scale WMMA**：`WMMA_LD_SCALE` 前缀像一条 VALU，落在前一条 WMMA 窗口的 VALU 槽或 valu_free 处；"
        "前一窗口 VALU 槽全满时它被推迟（切换表的“槽满”列）。前缀与 WMMA 必须相邻。",
        "**优化机会**：每个窗口未用的 VALU 槽数 = 槽数 − 窗口内 VALU 数；未用的非 VALU 容量；"
        "内容超过间隔的窗口（把工作移到有余量的窗口，同时满足第 2 步的距离）；"
        "放在 VALU 之后代价更大的 X 改放到前面。",
        "混合窗口的逐拍预测可运行学习模型（`scripts/selfstudy/{}` 的 `query.py` / `sim.py`），".format(PKG) +
        "其 WMMA 参数与本文件同源。",
    ]
    for i, s in enumerate(steps, 1):
        a("{}. {}".format(i, s))
    a("")
    a("## 2. 硬件不执行的 opcode")
    a("")
    a("汇编器接受、但 GPU 执行时报 ILLEGAL_INSTRUCTION（`hwcheck.py` 逐条实测）。静态分析遇到它们应直接报错：")
    a("")
    a(", ".join("`v_{}`".format(n) for n in p["illegal_opcodes"]) or "（无）")
    a("")
    a("## 3. 类型表（{} 个硬件可执行的类）".format(len(p["classes"])))
    a("")
    a("窗口组 = 间隔、VALU 槽、trans/SALU 位置都相同的类（组名取其中最短的类名）。"
      "latency = WMMA 发射到 `s_wait_alu va_vdst(0)` 放行的拍数 − 1；累加链 = 每条都把前一条的 D 当 C 时的稳态间隔；"
      "周期 p = 每 p 条复用一次累加器时的间隔。")
    a("")
    a("| 类 | 组 | 间隔 | VALU 槽 | 额外槽 | valu_free | overflow | 累加链 | p=2/3/4 | latency | wait 后间隔 | trans c (k=1/2/4) | SALU c (k=2/4) |")
    a("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for w, v in sorted(p["classes"].items()):
        i = v["issue"]
        ch = i["acc_chain_period"]
        tc = i["trans_c"]
        sc = i["salu_c"]
        a("| `{}` | `{}` | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            w, v["group"], _fmt(i["interval"]), _fmt(i["valu_slots"]), _fmt(i["valu_ext"]), _fmt(i["valu_free"]),
            _fmt(i["valu_overflow"]), _fmt(i["acc_chain"]),
            "/".join(_fmt(ch.get(k)) for k in (2, 3, 4)), _fmt(i["latency"]), _fmt(i["wait_gap"]),
            " · ".join(_fmt(tc.get(k)) for k in (1, 2, 4)), " · ".join(_fmt(sc.get(k)) for k in (2, 4))))
    a("")
    a("## 4. 窗口图样（每组一张）")
    a("")
    a("容量 = 一个窗口里放多少条 X 仍不推迟下一条 WMMA（由 8 条 X 的实际发射位置数出）；"
      "位置 = 8 条 X 时各条的 c；每多一条 = 超出容量后每条增加的拍数；"
      "槽满后 +k = VALU 槽全部占满后再放 k 条 X 增加的拍数；放在 VALU 前 = 1 条 X 放在全部槽位 VALU 之前增加的拍数。")
    for g, v in sorted(p["groups"].items(), key=lambda x: (x[1]["interval"], x[0])):
        a("")
        a("### `{}`（间隔 {}，{} 个成员）".format(g, v["interval"], len(v["members"])))
        a("")
        a("成员：" + ", ".join("`{}`".format(m) for m in v["members"]))
        a("")
        first = min([x["issue_c_k8"][0] for x in v["window"].values() if x["issue_c_k8"]] or [1])
        a("```text")
        a(_window_art(v, first))
        a("```")
        a("")
        a("| 类别 | X | 容量 | 8 条时的 c | 每多一条 | 槽满后 +1 / +2 | 放在 VALU 前 |")
        a("|---|---|---|---|---|---|---|")
        for x, w in sorted(v["window"].items(), key=lambda t: (x_family(t[0]), t[0])):
            ws = w["after_full_slots_extra"]
            a("| {} | `{}` | {} | {} | {} | {} / {} | {} |".format(
                x_family(x), x, w["capacity"], _fmt(w["issue_c_k8"]), _fmt(w["extra_per_more"]),
                _fmt(ws.get(1)), _fmt(ws.get(2)), _fmt(w["before_slots_extra"])))
    a("")
    a("## 5. 类型切换")
    a("")
    reps = sorted(p["groups"], key=lambda g: (p["groups"][g]["interval"], g))
    short = {g: "G{}".format(i + 1) for i, g in enumerate(reps)}
    a("组代号：" + "；".join("{} = `{}`".format(short[g], g) for g in reps))
    a("")
    for key, title in (("gap", "前一条窗口为空"), ("gap_with_slots", "前一条窗口的 VALU 槽全满")):
        a("**{}**：行 = 前一条 WMMA 的组，列 = 后一条的组，值 = 两条 WMMA 的发射间隔（对角线为同组间隔）。".format(title))
        a("")
        a("| 前\\后 | " + " | ".join(short[g] for g in reps) + " |")
        a("|---" * (len(reps) + 1) + "|")
        for ga in reps:
            cells = []
            for gb in reps:
                if ga == gb:
                    cells.append("**{}**".format(p["groups"][ga]["interval"]))
                else:
                    cells.append(_fmt(p["switch"].get("{}|{}".format(ga, gb), {}).get(key)))
            a("| {} | ".format(short[ga]) + " | ".join(cells) + " |")
        a("")
    rules = {b: f for b, f in p["switch_rules"].items() if f}
    if rules:
        a("自动归纳出的切换公式（对所有非 scale 的前一组都成立）：")
        a("")
        for b, f in sorted(rules.items()):
            a("- 进入 `{}`：间隔 = {}".format(b, f))
        a("")
    a("前一条为 scale WMMA 时，它的基准是 LD_SCALE 前缀，所以到非 scale 类的间隔比表面多 1；"
      "进入 scale WMMA 时前缀提前 1 拍发射（占前一窗口的 VALU 槽）。")
    a("")
    a("## 6. 依赖的安全距离（正确性实测）")
    a("")
    a("每格为“生产者与消费者之间至少要隔多少条”，格式 `VALU / trans / s_nop`；`0` 表示硬件联锁，紧挨着也正确；"
      "`>{k}` 表示隔 {k} 条仍不正确（必须用 `s_wait_alu va_vdst(0)`）；`不可测` 表示结果与先后顺序无关"
      "（如该指令不改写的 D DWORD），不能据此推断无约束。在默认模式取 3 种寄存器数据、各 3 次运行中最保守的值。"
      .format(k=hazard.KS[-1]))
    a("")
    measured = lambda h, t: t in h and h[t]["status"] == "measured"
    tests = list(HAZARD_TESTS)
    always0 = [t for t in tests if all(v["hazard"][t]["valu"] == 0 and v["hazard"][t]["s_nop"] == 0
                                      for v in p["classes"].values() if measured(v["hazard"], t))
               and any(measured(v["hazard"], t) for v in p["classes"].values())]
    if always0:
        a("在所有类上都由硬件联锁（0 条即可）的关系：" + "，".join("{}（{}）".format(HAZARD_TESTS[t], t) for t in always0) + "。")
        a("")
    rest = [t for t in tests if t not in always0 and any(t in v["hazard"] for v in p["classes"].values())]
    def cell(h):
        if h is None:
            return "n/a"
        if h["status"] != "measured":
            return "不可测"
        return " / ".join(">{}".format(hazard.KS[-1]) if x is None else str(x)
                          for x in (h["valu"], h["trans"], h["s_nop"]))

    def table(rows):
        a("| {} | ".format(rows[0]) + " | ".join(rest) + " |")
        a("|---" * (len(rest) + 1) + "|")
        for label, hz in rows[1:]:
            a("| {} | ".format(label) + " | ".join(cell(hz.get(t)) for t in rest) + " |")
        a("")

    a("### 6.1 按窗口组（组内最保守值，静态分析可直接用）")
    a("")
    reps6 = sorted(p["groups"], key=lambda g: (p["groups"][g]["interval"], g))
    table(["组"] + [("`{}`".format(g), p["groups"][g]["hazard"]) for g in reps6])
    a("### 6.2 按类（精确值；安全距离完全相同的类合并为一行）")
    a("")
    sig: Dict[str, List[str]] = {}
    for w, v in p["classes"].items():
        sig.setdefault(json.dumps({t: v["hazard"].get(t) for t in rest}, sort_keys=True), []).append(w)
    table(["类"] + [("<br>".join("`{}`".format(w) for w in sorted(ws)), json.loads(k))
                   for k, ws in sorted(sig.items(), key=lambda x: sorted(x[1])[0])])
    a("列含义：" + "；".join("`{}` = {}".format(t, HAZARD_TESTS[t]) for t in rest) + "。n/a = 该类没有这种操作数。")
    a("")
    pairs = [(h["valu"], h["trans"]) for v in p["classes"].values() for h in v["hazard"].values()
             if h["valu"] and h["trans"] is not None]
    if pairs:
        le = sum(1 for x, y in pairs if y <= x)
        a("归纳：trans 的所需条数 ≤ 普通 VALU 的情形占 {}/{}（trans 每条占更多拍，按时间计更“值钱”）；"
          "`s_nop` 远不如 VALU，不能按条数替代。".format(le, len(pairs)))
        a("")
    L += priors.markdown(p.get("priors", []))
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=paths.RESULTS)
    a = ap.parse_args(argv)
    p = build()
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "wmma_patterns.json"), "w") as f:
        json.dump(p, f, indent=1, sort_keys=True)
    with open(os.path.join(a.out, "wmma_patterns.md"), "w") as f:
        f.write(markdown(p))
    print("{} classes, {} window groups, {} switch pairs -> {}".format(
        len(p["classes"]), len(p["groups"]), len(p["switch"]), a.out))


if __name__ == "__main__":
    main()
