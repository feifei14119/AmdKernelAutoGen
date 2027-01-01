"""Generate the self-contained WMMA interleave skill for this target.

    python3 -m selfstudy.gfx1100.skill [--out DIR] [--no-example]

DIR defaults to $SELFSTUDY_SKILL_OUT, else <project>/skills_out/skills/wmma-interleave-<target>/.
DIR is deleted and rewritten from scratch; an existing DIR that is not a generated
skill (no SKILL.md) and not empty is refused.

  SKILL.md                         static analysis procedure + query usage (numbers filled in)
  references/wmma-patterns.{md,json}       every WMMA class: groups, windows, switches, hazards, priors
  references/other-instructions.{md,json}  every other class: window capacity per group, units, params
  references/verification.md       every theory claim with its status against the measurements
  references/experience.md         claims settled by claim tests: cases, checks, raw data (claimtest.py)
  references/theory/               the theory documents, claims.json and evidence/ (without sources/)
  assets/knowledge/                the entries of <project>/knowledge/<target>/ marked "yes" in SOURCES.md
                                   (priors.json among them; else it goes to references/priors.json)
  scripts/selfstudy/<pkg>/         the package code plus the results the tools read at run time
                                   (RUNTIME_RESULTS: fitted parameters, opcode forms, availability);
                                   raw measurements, hazard probes and the generated documents stay in
                                   the project - re-fitting / evaluating / regenerating runs there

Run patterns and rules first (pipeline.py does it).
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import sys
from typing import Dict, List

from . import acceptance, catalog, claimtest, paths, priors, query, rules, theory

PKG = os.path.basename(paths.HERE)
ROOT = os.path.dirname(os.path.dirname(paths.HERE))
DEFAULT_OUT = paths.SKILL_OUT or os.path.join(ROOT, "skills_out", "skills", "wmma-interleave-" + paths.TARGET)
SKIP = {"__pycache__"}
# results/ files that query / sim / optimize / replay read; everything else under results/
# (raw/, wmma_hazard.json, copies of the reference documents) is only needed to re-learn.
RUNTIME_RESULTS = ("knowledge.json", "sizes.json", "wmma_forms.json", "avail.json", "wmma_hw.json", "target.json", "port_status.json", "steady_throughput.json")


def _load(name: str) -> Dict:
    with open(os.path.join(paths.RESULTS, name)) as f:
        return json.load(f)


def accuracy() -> Dict[str, List]:
    from . import evaluate
    per, _ = evaluate.evaluate()
    out = {f: [v[0], round(100 * v[1] / max(v[0], 1), 1), round(100 * v[3] / max(v[2], 1), 1)]
           for f, v in per.items()}
    tot = [sum(v[i] for v in per.values()) for i in range(5)]
    out["ALL"] = [tot[0], round(100 * tot[1] / max(tot[0], 1), 1), round(100 * tot[3] / max(tot[2], 1), 1)]
    return out


def example_command(p: Dict) -> List[str]:
    """A mixed query that runs on this target: 8 + 4 WMMAs of two groups and a typical bag."""
    ref = catalog.REF_WMMA
    g_ref = p["classes"][ref]["group"] if ref in p["classes"] else None
    other = next((g for g in sorted(p["groups"], key=lambda g: p["groups"][g]["interval"])
                  if g != g_ref and not p["groups"][g]["scale_prefix"] and g.startswith("wmma_")), None)
    other = next((m for m in p["groups"][other]["members"] if "__" not in m), other) if other else None
    wmma = "{}*8,{}*4".format(ref, other) if other else "{}*12".format(ref)
    bag = []
    for item in ("salu*3", "valu*50", "ds_load*4", "tdm", "s_waitcnt*3", "barrier"):
        name = item.split("*")[0]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                query.parse_items([name])
            bag.append(item)
        except SystemExit:
            pass
    return ["--wmma", wmma] + bag


def run_example(args: List[str]) -> str:
    """query output with only the summary line of every block except best #1."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        query.main(args + ["--top", "3", "--iters", "1500", "--restarts", "2"])
    out, keep = [], True
    for line in buf.getvalue().splitlines():
        if line and not line.startswith(" "):
            keep = line.startswith("best #1")
            out.append(line)
        elif keep:
            out.append(line)
    return "\n".join(out)


def distributable() -> List[str]:
    """Paths (relative to knowledge/<target>/) registered with distribute = yes in SOURCES.md.
    Without SOURCES.md everything except PDFs is distributable."""
    src = os.path.join(priors.DIR, "SOURCES.md")
    if not os.path.exists(src):
        return [f for f in sorted(os.listdir(priors.DIR)) if not f.lower().endswith(".pdf")] \
            if os.path.isdir(priors.DIR) else []
    out = ["SOURCES.md"]
    with open(src) as f:
        for line in f:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            m = re.fullmatch(r"`([^`]+)`", cells[0]) if len(cells) > 2 else None
            if m and cells[-1].lower() == "yes":
                out.append(m.group(1).rstrip("/"))
    return out


TOPIC_TITLE = {"operands": "操作数", "scale": "带 scale 的 WMMA", "msb": "VGPR MSB", "dep": "依赖与等待",
               "method": "重排正确性方法"}


def correctness_md(rep: List[Dict]) -> List[str]:
    """Section of SKILL.md built from the theory verification report."""
    if not rep:
        return []
    s = theory.summary(rep)
    L = ["## 4. 正确性：硬件规则（理论推导 + 实测核对）", "",
         "理论阶段从编程手册、设计方图表与经验推出 {} 条结论，逐条与实测核对：derived {}（定义 / 方法）、confirmed {}、"
         "contradicted {}、unverified {}。全表与来源页码见 `references/verification.md`，推导过程见 `references/theory/`。"
         .format(len(rep), s["derived"], s["confirmed"], s["contradicted"], s["unverified"]), ""]
    claims = {c["id"]: c for c in theory.claims()}
    hz = [r for r in rep if claims.get(r["id"], {}).get("fact", {}).get("kind") == "hazard"
          and "max" in claims[r["id"]]["fact"]]
    if hz:
        L += ["### 4.1 WMMA hazard：手册要求与实测", "",
              "手册值是“放够一定正确”的要求；实测更小说明手册偏保守，实测更大时**按实测**。"
              "条数指 `v_nop` 或无关 VALU（SALU / DS / s_nop / wait 不算）。", "",
              "| WMMA | 测试 | 手册 | 实测 | 状态 |", "|---|---|---|---|---|"]
        notes = []
        for r in hz:
            f = claims[r["id"]]["fact"]
            got = sorted({v for k, v in r["measured"].items() if k != "note"})
            mark = ""
            if r["measured"].get("note"):
                notes.append("`{}`：{}".format(r["id"], r["measured"]["note"]))
                mark = " [{}]".format(len(notes))
            L.append("| `{}` | {} | {} | {} | {}{} |".format(f["wmma"], f["test"], f["max"], _fmt(got), r["status"], mark))
        L.append("")
        L += ["[{}] {}".format(i, n) for i, n in enumerate(notes, 1)]
        if notes:
            L.append("")
    bad = [r for r in rep if r["status"] == "contradicted"]
    if bad:
        L += ["### 4.2 与实测不符的资料结论（不要按这些排）", ""]
        L += ["- `{}`：{}（实测：{}）".format(r["id"], r["statement"], theory._measured(r)) for r in bad]
        L.append("")
    L += ["### 4.3 必守规则", ""]
    for topic in ("operands", "scale", "msb", "dep", "method"):
        rs = [r for r in rep if r["topic"] == topic and r["status"] in ("derived", "confirmed")]
        if rs:
            L.append("**{}**".format(TOPIC_TITLE.get(topic, topic)))
            L.append("")
            L += ["- {}".format(r["statement"]) for r in rs]
            L.append("")
    todo = [r for r in rep if r["status"] == "unverified"]
    if todo:
        L += ["### 4.4 尚未确认（按保守方向处理，必要时上机）", ""]
        for r in todo:
            note = r["measured"].get("note")
            L.append("- `{}`：{}{}".format(r["id"], r["statement"], "。实测情况：" + note if note else
                                          "。测法：" + r["probe"] if r["probe"] else ""))
        L.append("")
    tested = [r for r in rep if claims.get(r["id"], {}).get("test")]
    if tested:
        L += ["### 4.5 上机判定的经验", "",
              "以下问题资料推不出或说法有疑问，已写成测试用例在真机上判定；用例、条件与原始数据见 "
              "`references/experience.md`。", ""]
        L += ["- `{}`（{}）：{}".format(r["id"], r["status"], claimtest._gist(claims[r["id"]], r)) for r in tested]
        L.append("")
    return L


def _fmt(x):
    if x is None:
        return "-"
    if isinstance(x, list):
        return ",".join(map(str, x)) or "-"
    return str(x)


def skill_md(p, r, acc, ex_args, ex_out, vrep=()):
    total = acc.get("ALL", [0, 0, 0])
    random = acc.get("random", [0, 0, 0])
    return """---
name: wmma-interleave-gfx1100
description: gfx1100 RDNA3 WMMA 实验采集、原始数据分析与实验性模型；性能预测尚未通过验收。
---

# gfx1100 WMMA 本机实验

适用 gfx1100 / RX 7900 XTX、wave32、launch 默认调度模式。无 VGPR MSB 分页或 TDM。
SCHED_MODE 存在（hwreg 26）；旧 LLVM 助记名探测不等于硬件支持探测，详见 references/theory/execution.md。

## 验收状态

本次有效计时用例 {cases}；逐拍一致率 {exact:.1f}%，随机留出集 {random:.1f}%。
模型仍为 experimental，未达到 90% 的项目验收线。独立 WMMA/v_add_f32 已接入共享队列；
IU4 入口相位、依赖 VALU 和内存混排仍不准确。query / sim / optimize 仅用于研究候选，
不能据此宣称最优或预测实际收益。优先分析原始 trace，再用 replay 实测对比。

## 资料与实测

- references/wmma-patterns.md / .json：WMMA 数据与正确性距离。窗口容量有具体探针上下文，不代表任意混排。
- references/verification.md：理论和汇编检查结果。
- references/theory/：操作数、lane 复制和等待方法。
- references/other-instructions.md：实验性模型参数，未标定的机制已关闭。

WMMA 支持 6 种基础 16×16×16 指令，当前包含默认修饰符与 C=0，共 12 类。
wave32 的 A/B 需要在两个 16-lane 半波间复制；FP16/BF16 各 8 VGPR，IU8 各 4，IU4 各 2；C/D 各 8。

## 用法

在自学工程根目录运行（本 skill 的 scripts 只带运行时参数，不带完整 raw）：

```bash
python3 -B -m selfstudy.gfx1100.pipeline --dry
python3 -B -m selfstudy.gfx1100.smoke
python3 -B -m selfstudy.gfx1100.study
python3 -B -m selfstudy.gfx1100.analyze wmma_steady
python3 -B -m selfstudy.gfx1100.evaluate --worst 10
python3 -B -m selfstudy.gfx1100.replay base.s candidate.s --save /tmp/gfx1100-ab.json
```

CPU 工具可通过 `PYTHONPATH=<本 skill>/scripts` 使用：

```bash
python3 -B -m selfstudy.gfx1100.query --wmma f16 --nw 4 'salu*4' 'valu*8' --asm
python3 -B -m selfstudy.gfx1100.sim block.s --loop
python3 -B -m selfstudy.gfx1100.optimize block.s -o /tmp/candidate.s
python3 -B -m selfstudy.gfx1100.optimize block.s --check /tmp/candidate.s
```

优化校验只覆盖解析器建模的依赖，采用候选前还需实际程序的数值正确性测试。
重测使用 SELFSTUDY_RESULTS 指向副本；一次只运行一个 GPU 任务。修改代码和参数后从自学工程重新打包。
""".format(cases=total[0], exact=total[2], random=random[2])


def _copytree(src: str, dst: str) -> None:
    shutil.copytree(src, dst, ignore=lambda d, fs: [f for f in fs if f in SKIP or f.endswith(".pyc")])


def build(out: str = DEFAULT_OUT, example: bool = False, experimental: bool = False) -> str:
    validation = acceptance.assess()
    if not validation["passed"] and not experimental:
        raise SystemExit("skill release gate failed: " + "; ".join(validation["reasons"]) +
                         ". Use --experimental for a clearly marked development package.")

    p = _load("wmma_patterns.json")
    r = rules.build(p)
    acc = accuracy()
    args = example_command(p)
    ex_out = run_example(args) if example else ""
    vrep = theory.verify(p)
    if os.path.isdir(out):
        if os.listdir(out) and not os.path.exists(os.path.join(out, "SKILL.md")):
            raise SystemExit("skill: {} exists and is not a generated skill (no SKILL.md); "
                             "refusing to delete it - pick another --out".format(out))
        shutil.rmtree(out)
    ref = os.path.join(out, "references")
    os.makedirs(ref)
    with open(os.path.join(out, "SKILL.md"), "w") as f:
        content = skill_md(p, r, acc, args, ex_out, vrep)
        end = content.find("\n---", content.find("---") + 3)
        marker = "\n\nValidation status: **{}**. See references/acceptance.json.\n".format(validation["status"])
        if end >= 0:
            content = content[:end+4] + marker + content[end+4:]
        else:
            content = marker + content
        f.write(content)
    paths.atomic_json(os.path.join(ref, "acceptance.json"), validation)
    if vrep:
        with open(os.path.join(ref, "verification.md"), "w") as f:
            f.write(theory.markdown(vrep))
        if claimtest.load().get("claims"):
            with open(os.path.join(ref, "experience.md"), "w") as f:
                f.write(claimtest.markdown(vrep))
        os.makedirs(os.path.join(ref, "theory"))
        for name in theory.docs() + [os.path.basename(theory.FILE)]:
            shutil.copy(os.path.join(theory.DIR, name), os.path.join(ref, "theory", name))
        if os.path.isdir(os.path.join(theory.DIR, "evidence")):
            _copytree(os.path.join(theory.DIR, "evidence"), os.path.join(ref, "theory", "evidence"))
    shutil.copy(os.path.join(paths.RESULTS, "wmma_patterns.md"), os.path.join(ref, "wmma-patterns.md"))
    shutil.copy(os.path.join(paths.RESULTS, "wmma_patterns.json"), os.path.join(ref, "wmma-patterns.json"))
    with open(os.path.join(ref, "other-instructions.json"), "w") as f:
        json.dump(r, f, indent=1, sort_keys=True, ensure_ascii=False)
    with open(os.path.join(ref, "other-instructions.md"), "w") as f:
        f.write(rules.markdown(r))
    if os.path.exists(priors.FILE) and "priors.json" not in distributable():
        shutil.copy(priors.FILE, os.path.join(ref, "priors.json"))
    for rel in distributable():
        src, dst = os.path.join(priors.DIR, rel), os.path.join(out, "assets", "knowledge", rel)
        if os.path.isdir(src):
            _copytree(src, dst)
        elif os.path.exists(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy(src, dst)
    scripts = os.path.join(out, "scripts", "selfstudy")
    os.makedirs(scripts)
    shutil.copy(os.path.join(os.path.dirname(paths.HERE), "__init__.py"), scripts)
    pkg = os.path.join(scripts, PKG)
    shutil.copytree(paths.HERE, pkg, ignore=lambda d, fs: [
        f for f in fs if f in SKIP or f.endswith(".pyc") or (d == paths.HERE and f == "results")])
    os.makedirs(os.path.join(pkg, "results"))
    for name in RUNTIME_RESULTS:
        src = os.path.join(paths.RESULTS, name)
        if not os.path.exists(src):
            src = os.path.join(paths.BUNDLED, name)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(pkg, "results", name))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=DEFAULT_OUT,
                    help="skill directory, deleted and rewritten (default %(default)s)")
    ap.add_argument("--no-example", action="store_true", help="skip running the example query")
    ap.add_argument("--experimental", action="store_true")
    a = ap.parse_args(argv)
    out = build(a.out, False, experimental=a.experimental)
    print("skill -> {}".format(out))


if __name__ == "__main__":
    sys.exit(main())
