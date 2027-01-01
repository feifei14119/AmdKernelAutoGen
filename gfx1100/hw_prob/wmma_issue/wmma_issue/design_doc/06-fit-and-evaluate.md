# 06 参数学习与评估

## 1. 学习（`fit.py`）

两步：

1. **直接读表**（专用族给出的“干净”数）：
   - `learn_sgpr`：sgpr / sgpr2 族中 j = 0 的用例，`X − P` 的发射距离 → `sgpr_pair["P|X"]`；
   - `learn_mem`：latency 族单条用例的“发射 → wait 放行”得首次完成延迟；16 条用例用
     `max(t + first, prev + spacing)` 反推完成间隔 → `mem[X] = [first, spacing]`；
   - `learn_alu`：alulat 族 → VALU 延迟覆盖表、WMMA latency。
2. **坐标下降**（`search_space`）：回边、每个队列的 S/B、每个在途上限的 N/释放、TDM 堵塞后间隔、
   取指 rate/cap。每个参数只在“用到相关指令类”的用例子集上评分（`_uses`），目标是 `score_case` 的
   逐拍绝对误差之和。random 族（`HOLDOUT`）永远不参与。
3. 写 `results/knowledge.json`（`{"params": P}`）。

经验：机制对了参数才有意义。坐标下降只用于“机制确定、数值不易直接读”的参数；
槽位、空洞、依赖的数字直接从对应族读出、写进 `PARAMS` 默认值并注释证据。

## 2. 指标

| 指标 | 定义 | 用途 |
|---|---|---|
| 用例全对比例 | 用例内所有 W/item/sentinel/warm 的预测 = 实测 | 族是否学全 |
| 逐拍准确率 rowex% | 所有行中预测 = 实测的比例 | 主指标 |
| abs/row | 平均绝对误差（拍/条） | 偏差大小 |
| 跨度误差（span） | \|预测(最后−第一) − 实测(最后−第一)\| | 有“延迟兑现”的族（dep）：总代价对不对 |
| W 间隔误差（wgap） | 逐个 W 间隔的绝对差之和 | 窗口装填、槽位族 |
| 留出族准确率 | random | 泛化能力 |
| 真实块差值 | 方案间模型差 vs 实测差 | 搜索是否可信 |

`evaluate.py` 对每个族输出用例数、全对比例、行数、逐拍准确率、abs/row，并列出最差的若干用例和
第一条偏差的指令（`--worst N`、`--grep`）。dep 类族逐拍低而 span 小是已知现象（代价兑现位置
有 ±3 窗口误差），不要为逐拍去写特判。

## 3. 防退步

- 每加一条规则：全量 `evaluate`，原有族 ALL 的逐拍准确率不降（允许 ±0.1%）。
- 新规则的单元测试：最小序列 + 期望发射拍（例：`[W, MSB, MSB, V]` → V 在 6）。
- 回归测试只用 CPU：`python3 -B -m pytest -q -p no:cacheprovider tests/`，
  包括：基本槽位、seq、MSB、store 读口、SGPR 互锁、留出族与 verify 族准确率阈值、汇编解析、
  query 约束、寄存器解析、optimize 往返与校验。

## 4. 调参小工具（模式）

```python
import copy
from selfstudy import model as M, analyze as A
def wgap_err(r, P):
    pred, meas, rows = M.predict_case(r, P)
    pw = [p for p, x in zip(pred, rows) if x["role"] == "W" and p is not None]
    mw = [m for m, x in zip(meas, rows) if x["role"] == "W" and m is not None]
    return sum(abs((b - a) - (d - c)) for a, b, c, d in zip(pw, pw[1:], mw, mw[1:]))
def score(P, fam, metric):
    return sum(metric(r, P) for r in A.load(fam).values() if r.get("rows") and not r.get("error"))
P = M.load_params()
for v in (3, 4, 5):
    Q = copy.deepcopy(P); Q["msb_w_hole"] = v
    print(v, score(Q, "winbw", wgap_err), score(Q, "special", lambda r, P: M.score_case(r, P)["abs"]))
```

对真实块：把 `replay --save` 的 JSON 当拟合集，扫参数看各变体的“残差 = 实测 − 模型 − 平均偏移”。
