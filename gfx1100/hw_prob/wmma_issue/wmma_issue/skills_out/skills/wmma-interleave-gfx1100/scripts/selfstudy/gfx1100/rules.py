"""Per-class rules for every non-WMMA instruction, exported from the learned
model (knowledge.json) and the WMMA window measurements (wmma_patterns.json).

    python3 -m selfstudy.gfx1100.rules [--out DIR]

Outputs in DIR (default: results/):
  other_instructions.json   schema "wmma-other-rules/1"
  other_instructions.md     the same as a Chinese reference document
"""
from __future__ import annotations

import argparse
import json
import os
from typing import Dict, List

from . import catalog, model, paths

SCHEMA = "wmma-other-rules/1"
PKG = os.path.basename(paths.HERE)

UNIT_DOC = {
    "valu": "VALU：按子类的发射间隔 rate 连发；coexec=True 的子类可落在 WMMA 窗口的 VALU 槽里与 WMMA 并行",
    "salu": "SALU：每拍可发，部分慢 SALU 进 salu_slow 队列；写 SGPR 会武装 SGPR 联锁（见第 4 节）",
    "smem": "标量访存：受 in-flight 上限约束，读写 SGPR 联锁",
    "lds": "LDS：store / 原子类进写队列（S 拍服务一条、最多积压 B），load 不排队；完成延迟见 mem",
    "vmem": "向量访存：store / atomic 进写队列；读 SGPR 地址时受 SGPR 联锁",
    "tdm": "TDM（tensor DMA）：受 in-flight 上限与 tdm_* 规则约束，读 SGPR 描述符",
    "seq": "sequencer 指令（s_nop / s_wait_*cnt / s_barrier_wait）：WMMA 后 ≥ seq_after_w 拍，"
           "其他指令后 ≥ seq_after_x 拍，连续两条 ≥ seq_after_seq 拍",
    "waitalu": "s_wait_alu：等 VALU / SALU 结果，等待结束后下一条 WMMA ≥ 放行 + wmma_after_wait_alu",
    "msb": "s_set_vgpr_msb：通常免费，紧跟访存 / s_wait / WMMA 时有空洞（msb_* 参数）",
    "barrier": "s_barrier_signal：独立单元，两次 signal 间隔 ≥ barrier_period",
    "other": "未分类",
}

PARAM_DOC = {
    "wmma_after_wait_alu": "阻塞型 s_wait_alu 放行后，下一条 WMMA 最早在放行 + 该值（其他指令 + 1）",
    "valu": "VALU 子类：rate = 到下一条 VALU 的最小拍数，rate_in_window = 在 WMMA 窗口里的间隔，"
            "coexec = 能否与 WMMA 并行（False 则会推迟下一条 WMMA），lat = 结果延迟",
    "valu_lat_override": "个别 VALU 的结果延迟（覆盖子类默认值）",
    "trans_to_dp": "trans 之后的 DP VALU 至少隔这么多拍",
    "salu_lat": "SALU 结果被 s_wait_alu 看到的延迟",
    "seq_after_w": "WMMA 之后的 sequencer 指令最早拍",
    "seq_after_x": "非 WMMA 指令之后的 sequencer 指令最早拍",
    "seq_after_seq": "两条 sequencer 指令的最小间隔",
    "tdm_after": "TDM 之后下一条指令的最小间隔",
    "tdm_after_stall": "TDM in-flight 满后，下一条 TDM 的额外间隔",
    "tdm_block": "TDM 在途数 ≥ pending 时，VMEM 请求按第一条 TDM 完成 − offset 计；ahead_after / behind 为前后修正",
    "barrier_period": "两条 s_barrier_signal（或 s_barrier）的最小间隔",
    "sgpr_salu_to_mem": "SALU 写 SGPR → VMEM/SMEM/TDM 读该 SGPR 的最小距离（拍）",
    "sgpr_salu_to_mem_wide": "同上，消费者为 global_store* / atomic / tensor_*",
    "sgpr_valu_to_mem": "VALU（v_readfirstlane / v_cmp→VCC）写 SGPR → 访存读的最小距离",
    "sgpr_valu_to_mem_wide": "同上，宽消费者",
    "sgpr_valu_to_salu": "v_readfirstlane → SALU 读的最小距离",
    "sgpr_salu_to_vw": "SALU → v_readfirstlane / v_cmp 的最小距离",
    "sgpr_salu_base": "按生产者覆盖 sgpr_salu_to_mem",
    "sgpr_chain_occ": "这些 SALU 连续写 SGPR 时每条额外占用的拍数",
    "sgpr_pair": "生产者|消费者 对的实测最小距离（覆盖上面的通用值）",
    "sgpr_store_pending_extra": "有 store / atomic / TDM 在途时，SALU→访存联锁再加的拍数",
    "vmem_after_store": "store 之后的 VMEM 最小间隔",
    "vnop_to_salu": "v_nop → SALU/SMEM 的最小距离",
    "valu_sgpr_src_to_salu": "读 SGPR 的 VALU → SALU/SMEM 的最小距离",
    "backedge": "循环回跳 → 下一轮第一条指令的拍数",
    "wait_alu_after_seq": "紧跟 s_nop / s_wait_* 的空闲 s_wait_alu 也占一拍",
    "msb_hole": "访存后的下一条非 MSB 指令 ≥ mem + [1 条 MSB, ≥2 条 MSB]",
    "msb_seq_hole": "s_wait / s_nop 之后 1/2/3 条 MSB 时，下一条 ≥ seq + 值（再多每条 + 2）",
    "msb_w_hole": "WMMA 后跟 ≥ 2 条 MSB 时，下一条 ≥ W + 该值（失去 2/3 号 VALU 槽）",
    "msb_free_run": "连续这么多条 MSB 内不占拍",
    "msb_run_extra": "超出 msb_free_run 后每条额外拍数",
    "store_read": "store 数据从 VGPR 读口取：每窗口最多 cap 条不冲突，超出时每条偷 steal 拍",
    "fetch_rate": "取指令牌桶：每拍补充的字节数",
    "fetch_cap": "取指令牌桶容量（字节）",
    "queues": "队列：S = 每条服务拍数，B = 最大积压（拍），members = 成员",
    "inflight": "在途上限：N = 最多在途条数，release = 槽位释放延迟",
    "mem": "访存完成：[第一条完成延迟, 连续完成的最小间隔]",
    "dep": "VALU VGPR 依赖：执行拍 = 发射 + lag；消费者在生产者执行 + fwd[子类] 之前读时 lag 增加；"
           "lag 超过 backlog（trans 为 backlog_trans，WMMA 为 backlog_w）时停发；s_wait_alu va_vdst(0) 清零",
    "wmma": "每类 WMMA 的间隔 / VALU 槽 / valu_free / 延迟（详见 wmma-patterns）",
    "wmma_switch": "WMMA 组间切换间隔（详见 wmma-patterns 第 5 节）",
}


def _short(groups: Dict) -> List[str]:
    return sorted(groups, key=lambda g: (groups[g]["interval"], g))


def build(patterns: Dict = None) -> Dict:
    if patterns is None:
        with open(os.path.join(paths.RESULTS, "wmma_patterns.json")) as f:
            patterns = json.load(f)
    P = model.load_params()
    reps = _short(patterns["groups"])
    q_of = {m: q for q, v in P.get("queues", {}).items() for m in v.get("members", [])}
    inflight_of = {}
    for k, v in P.get("inflight", {}).items():
        for m in v.get("members", [k]):
            inflight_of[m] = k
    classes = {}
    names = [n for n, c in catalog.C.items() if c.family != "wmma"] + ["barrier"]
    for n in names:
        if n == "barrier":
            fam, text, a = "barrier", " ; ".join(catalog.get(x).render(0) for x in ("s_barrier_signal", "s_barrier_wait")
                                                 if x in catalog.C), {"unit": "barrier", "sub": "", "size": 8, "counter": ""}
        else:
            ic = catalog.get(n)
            fam, text, a = ic.family, ic.render(0), model.attrs(n)
        win = {}
        for g in reps:
            w = patterns["groups"][g]["window"].get(n)
            if w is not None:
                win[g] = {"capacity": w["capacity"], "extra_per_more": w["extra_per_more"],
                          "after_full_slots_extra": w["after_full_slots_extra"],
                          "before_slots_extra": w["before_slots_extra"]}
        sub = P["valu"].get(a["sub"], {}) if a["unit"] == "valu" else {}
        lat = (P.get("valu_lat_override", {}).get(n, sub.get("lat")) if a["unit"] == "valu"
               else P.get("salu_lat") if a["unit"] == "salu" else None)
        classes[n] = {
            "family": fam, "example": text, "unit": a["unit"], "sub": a.get("sub", ""), "bytes": a.get("size"),
            "counter": a.get("counter", ""), "valu": sub or None, "result_latency": lat,
            "memory": P.get("mem", {}).get(n), "queue": q_of.get(n), "inflight": inflight_of.get(n),
            "sgpr": {k: True for k in ("sgpr_w", "sgpr_r", "sgpr_vw", "wide", "sgpr_src") if a.get(k)},
            "window": win,
        }
    params = {k: v for k, v in P.items() if k not in ("wmma", "wmma_switch")}
    return {"schema": SCHEMA, "target": paths.TARGET, "groups": reps, "classes": classes, "params": params,
            "param_doc": {k: PARAM_DOC.get(k, "") for k in params}, "unit_doc": UNIT_DOC}


def _cell(w):
    if w is None:
        return "-"
    c = w["capacity"]
    if c == ">=8" or w["extra_per_more"] in (None, 0):
        return str(c)
    return "{}/+{}".format(c, w["extra_per_more"])


def _j(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def markdown(r: Dict) -> str:
    L = []
    a = L.append
    reps = r["groups"]
    short = {g: "G{}".format(i + 1) for i, g in enumerate(reps)}
    a("# 非 WMMA 指令逐类规则（自学生成，{}）".format(r["target"]))
    a("")
    a("> 由 `scripts/selfstudy/{}/rules.py` 从学习模型（knowledge.json）与 WMMA 窗口实测自动生成，请勿手改；"
      "机器可读版本为同目录 `other-instructions.json`（schema `{}`）。".format(PKG, r["schema"]))
    a("")
    a("## 1. 每类指令放进 WMMA 窗口的容量（实测）")
    a("")
    a("行 = 指令类，列 = WMMA 窗口组（与 wmma-patterns 第 5 节代号一致）。格内 `容量/+每多一条的拍数`："
      "一个窗口里放这么多条不推迟下一条 WMMA，超出后每条把下一条 WMMA 推迟这么多拍。"
      "`0` = 一条都不能与 WMMA 并行；`>=8` = 放 8 条仍不推迟；`-` = 未测。"
      "VALU 类的容量指单独放该类时（与普通 VALU 槽规则相同时等于槽数）。"
      "容量对单一类成立；同一窗口里混放多类时不能简单相加，按 VALU 槽 + 第 2–4 节规则或用 query 模拟。"
      "有在途上限（第 2 节“在途”列）或队列的类，“每多一条”反映的是上限 / 队列满后的等待，"
      "取决于整段程序里的条数与间距，不能按窗口线性外推。")
    a("")
    a("组代号：" + "；".join("{} = `{}`".format(short[g], g) for g in reps))
    a("")
    a("| 类别 | 类 | " + " | ".join(short[g] for g in reps) + " |")
    a("|---|---|" + "---|" * len(reps))
    for n, c in sorted(r["classes"].items(), key=lambda t: (t[1]["family"], t[0])):
        if not c["window"]:
            continue
        a("| {} | `{}` | ".format(c["family"], n) + " | ".join(_cell(c["window"].get(g)) for g in reps) + " |")
    a("")
    a("## 2. 每类指令的发射与完成属性（学习模型）")
    a("")
    a("单元 = 模型中的发射单元（规则见第 3 节）；VALU 列为 rate / 能否与 WMMA 并行 / 结果延迟；"
      "访存列为 [第一条完成延迟, 连续完成间隔]；队列 / 在途见第 4 节参数。")
    a("")
    a("| 类 | 示例 | 单元 | 子类 | 字节 | 计数器 | VALU rate/并行/延迟 | 访存完成 | 队列 | 在途 | SGPR |")
    a("|---|---|---|---|---|---|---|---|---|---|---|")
    for n, c in sorted(r["classes"].items(), key=lambda t: (t[1]["unit"], t[0])):
        v = c["valu"]
        vs = "{}/{}/{}".format(v.get("rate"), "是" if v.get("coexec") else "否", c["result_latency"]) if v else (
            "延迟 {}".format(c["result_latency"]) if c["result_latency"] is not None else "-")
        a("| `{}` | `{}` | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            n, c["example"].replace("|", "\\|"), c["unit"], c["sub"] or "-", c["bytes"] or "-", c["counter"] or "-",
            vs, _j(c["memory"]) if c["memory"] else "-", c["queue"] or "-", c["inflight"] or "-",
            ",".join(c["sgpr"]) or "-"))
    a("")
    a("SGPR 列：sgpr_w = 写 SGPR（武装联锁），sgpr_r = 访存读 SGPR（受联锁），sgpr_vw = VALU 写 SGPR，"
      "wide = 宽消费者，sgpr_src = VALU 读 SGPR。")
    a("")
    a("## 3. 发射单元规则")
    a("")
    for u, d in r["unit_doc"].items():
        a("- `{}`：{}".format(u, d))
    a("")
    a("## 4. 模型参数（全部，单位：拍）")
    a("")
    a("| 参数 | 含义 | 值 |")
    a("|---|---|---|")
    for k, v in sorted(r["params"].items()):
        if k == "sgpr_pair":
            continue
        a("| `{}` | {} | `{}` |".format(k, r["param_doc"].get(k) or "（无说明）", _j(v)))
    a("")
    sp = r["params"].get("sgpr_pair", {})
    if sp:
        a("### 4.1 SGPR 联锁实测对（生产者 → 消费者 的最小距离）")
        a("")
        prods = sorted({k.split("|")[0] for k in sp})
        cons = sorted({k.split("|")[1] for k in sp})
        a("| 生产者 \\ 消费者 | " + " | ".join("`{}`".format(c) for c in cons) + " |")
        a("|---|" + "---|" * len(cons))
        for p in prods:
            a("| `{}` | ".format(p) + " | ".join(str(sp.get("{}|{}".format(p, c), "-")) for c in cons) + " |")
        a("")
    return "状态：experimental。以下模型参数尚未通过 gfx1100 逐拍精度验收；未标定的机制为关闭状态。\n\n" + "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=paths.RESULTS)
    a = ap.parse_args(argv)
    r = build()
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "other_instructions.json"), "w") as f:
        json.dump(r, f, indent=1, sort_keys=True, ensure_ascii=False)
    with open(os.path.join(a.out, "other_instructions.md"), "w") as f:
        f.write(markdown(r))
    print("{} classes x {} window groups -> {}".format(len(r["classes"]), len(r["groups"]), a.out))


if __name__ == "__main__":
    main()
