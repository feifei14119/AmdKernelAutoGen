# 04 实验设计

## 1. 一个族回答一类问题

实验族是 `experiments.py` 里返回 `List[Case]` 的函数，登记在 `FAMILIES`。设计规则：

1. **单因素**：只改一个自变量（位置 k、数量 n、前驱类型、依赖距离 d、MSB 条数 m……），记进 `meta`。
2. **对照组**：同样结构但不含被测因素（例如 `wb_k4_m0` 对 `wb_k4_m2`；`td_tv_free` 对 `td_tv_waw`）。
3. **稳态**：被测窗口重复 n = 8 和 16 个，后面接 4~6 个“满 VALU”尾窗口（`tail`），
   用来暴露延迟兑现的代价（依赖滞后、队列积压常在几个窗口后才出现在 W 间隔上）。
4. **显式寄存器**：测依赖时只制造被测的那一种依赖。曾经的教训：生产者与消费者共用目的池，
   制造了意外的 WAW，误判出“trans 积压”（见 09）。
5. **小**：一个族几十到几百个用例；每 24 个一个 kernel，约 0.5 秒。

```python
def winbw() -> List[Case]:
    out, tail = [], [[V] * 4] * 4
    for k in (0, 2, 3, 4):                       # 每窗口 VALU 数
        for m in (0, 1, 2, 3, 4):                # 每窗口 MSB 数
            for n in (8, 16):                    # 窗口数
                g = [["!s_set_vgpr_msb 0"] * m + [_f(4 * i + j) for j in range(k)] for i in range(n)] + tail
                out.append(Case("wb_k{}_m{}_n{}".format(k, m, n), g, wmma=BF16, meta={"k": k, "m": m, "n": n}))
    return out
```

## 2. gfx1250 的全部族（按建议的测量顺序）

| 顺序 | 族 | 问题 | 得到的规则/参数 |
|---|---|---|---|
| 1 | wmma | 每种 WMMA 的间隔、VALU 共发射槽、依赖链 | `PARAMS["wmma"]`：interval、valu_slots、valu_free、latency |
| 2 | single | 某类指令放 n=1..8 条进 W 阴影 | 每类的发射占用、是否共发、单元归类 |
| 3 | phase | 一条指令放在 W 后第 k 拍 | 槽位集合、seq_after_w |
| 4 | pair | 两类指令相邻的代价 | 成对下界（seq、TDM→next、v_nop→SALU…） |
| 5 | stream | 同类长串 | 队列令牌桶 S/B、trans 速率 |
| 6 | special | MSB、s_nop N、s_wait_alu、v_nop | MSB 空洞、nop token、wait_alu 语义 |
| 7 | latency / alulat | 内存与 ALU 的结果延迟 | `PARAMS["mem"]`、ALU 延迟 |
| 8 | sgpr ×4 | SGPR 写者→读者的互锁、链式、在途 store/TDM | `sgpr_pair` 表（267 对）与修正 |
| 9 | order | 内存返回顺序 | tdm_block、vmem_after_store |
| 10 | fetch | 12 B 指令串与入口对齐 | 取指字节桶 rate/cap |
| 11 | vq | store 数据读与 VALU 争读口、wait→MSB 空洞 | store_read、msb_seq_hole |
| 12 | transrun / transdep | trans 串与混排；trans↔VALU 依赖 | trans 规则、waw_trans、trans_tail |
| 13 | dep | VALU 间 VGPR 依赖：无 W 流、窗口内 6 类生产者 × 位置、跨窗口、链、WAW/WAR、VALU↔store | `PARAMS["dep"]`（执行滞后模型） |
| 14 | storeread / storeread2 | store 数据读与槽位，不同数据寄存器，高页 | 窗口装填中 store 的代价 |
| 15 | winbw | 每窗口 VALU/MSB/SALU 条数与顺序；MSB 切换 VALU 自身页 | msb_w_hole、装填规则 |
| 16 | wmmawin | 每个窗口组 × 每类非 VALU 指令的窗口容量、与 VALU 槽的先后 | 图样的容量表（见 10） |
| 17 | wmmamix | 每对窗口组交替（裸 / 槽满） | `PARAMS["wmma_switch"]`、切换矩阵 |
| 18 | loophead | 回边后第一个窗口与稳态窗口（同组内容，有 / 无 warmup WMMA） | gfx1250：无差别；`backedge` 只在第一条 WMMA 之前 |
| — | claims | 理论阶段写的 claim 计时测试（`claimtest.py`），可带 `threads`（多 wave）与 `warmup` | 判定结果进 experience.md；多 wave 用例不进拟合 |
| — | hazard（`hazard.py`，非 ATT） | 依赖的安全距离（回读结果） | 图样的正确性表 |
| — | random | 随机混合，**留出** | 只验证 |
| — | verify | query 最优方案的上机复核 | 只验证 |

前 6 个族就能得到一个可用的初版模型（WMMA 节奏 + 槽位 + 主要成对代价）；
后面的族都是“发现偏差 → 定点补测”。

## 3. 从偏差到新族：真实例子

| 偏差 | 假设 | 新族 | 结果 |
|---|---|---|---|
| query 复核差 3 拍 | wait 后紧跟 MSB 会空几拍 | vq | `s_wait→MSB` 空 2/3/5 拍（随 MSB 条数） |
| 真实块 exp 后的 W 间隔偏大 | trans 有积压 | transrun | 积压是假象（共用目的池造成 WAW）；纯 trans 串免费 |
| 同上 | trans↔VALU 依赖 | transdep | RAW +3/+4、WAW +3、c6→c7 tail |
| 真实块依赖处模型偏快 | VALU 依赖有执行滞后 | dep | 代价 ≈ max(0, F − d)，延迟约 3 窗口兑现 |
| 真实块 store 多时偏差 | store 数据读口 | storeread2 | 每窗口 ≤ 5 项免费，6/7 项 10/11 拍 |
| W28→W29 恒为 13 拍 | 条数/槽位而非种类（消融得出） | winbw | W 后 ≥ 2 MSB 丢 c2/c3 槽 |

**消融方法**（在真实块上定位）：
- “删除”改变条数，“同条数替换成更便宜的指令”保持条数；
- 删除消失、替换不变 → 条数/槽位效应；替换也消失 → 种类效应；
- 每个变体一个文件，`replay a.s b.s c.s ...` 一次测完（同一 kernel、同一 CU，逐拍可比）。

## 4. 读结果的常用片段

```python
from selfstudy import analyze as A, model as M
for n, r in sorted(A.load("winbw").items()):
    pred, meas, rows = M.predict_case(r)
    w  = [m for m, x in zip(meas, rows) if x["role"] == "W"]
    wp = [p for p, x in zip(pred, rows) if x["role"] == "W"]
    print(n, [b - a for a, b in zip(w, w[1:])], "model", [b - a for a, b in zip(wp, wp[1:])])
```

逐条看某一组：打印 `x["text"]`、`m - W 发射拍`、`p - W 预测拍`，找第一条不一致的指令。
