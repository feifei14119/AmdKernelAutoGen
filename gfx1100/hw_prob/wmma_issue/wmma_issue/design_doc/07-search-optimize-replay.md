# 07 搜索、分析、等价重排与上机 A/B

## 1. 一袋指令 → 最优穿插（`query.py`）

- **问题表示**（`Problem`）：WMMA 类、条数 nw、一袋 item（目录类名）；解是 `groups`：
  第 g 个 W 之后的 item 列表。约束：`order`（所有 A 在所有 B 前）、`pins`（类 X 只能在某些窗口）。
- **目标函数** `cost(groups)`：
  - loop 模式：body 连续模拟 reps 轮（含 TDM/f64 时 10 轮，否则 4 轮），取后半段每轮平均周期；
  - once 模式：模拟 body + 一条 W，取到下一条 W 能发射的拍数；
  - 加取指惩罚：连续 ≥ 4 条 12 字节指令每条 +0.25（取指损失与对齐有关，模型里不确定，用惩罚规避）。
  - 以 groups 为键缓存。
- **搜索** `solve`：起点 = 贪心构造（逐窗口逐个追加使前缀最快的类）+ 平均分配 + 若干随机分配，
  不满足约束的先 `repair`；每个起点做模拟退火（邻域：移动一个 45%、交换两个 45%、移动 2~3 个的块 10%；
  温度线性下降）；所有候选去重后按 `tiebreak` 排序：周期 → 停顿条数 → 内存指令发射拍之和（越早越好，
  更多延迟隐藏）。
- **复核** `--verify`：把最优 groups 生成一个 `Case` 上机，与预测逐条对比，给出第一条不一致的指令。

## 2. 汇编分析（`sim.py`）

- `parse_asm`：去掉 `/* */`、`//`、`;` 注释与标签，规整逗号空格。
- `classify`：把真实指令映射到最接近的已测目录类（`~` 近似、`raw` 只用通用规则）；原文保留，
  模型对原文再做 `attrs`（寄存器、MSB、wait 计数）。
- `timeline(seq, loop)`：逐条预测发射拍与 reason、W 间隔、稳态每轮周期。
- `--suggest`：把块视为 `W g1 W g2 ...`，用 query 的搜索重排同一袋指令（**不检查数据依赖**，
  只适合探索；真实代码用 optimize）。

## 3. 保证等价的静态重排（`optimize.py`）

### 3.1 解析

`parse(src, msb0)`：逐行跟踪 `s_set_vgpr_msb` 的当前值，去掉所有 MSB 行；每条指令记录
`msb`、物理 VGPR 读写集 `vd/vs`（`model.vregs`）、SGPR 读写集 `sd/ss`、特殊资源 `spec`
（vcc / exec / m0 / scc；`v_cmp` 写 vcc），以及 `kind`：
`bar`（`s_wait_*`、`s_wait_alu`、`s_nop`、屏障、分支等不可跨越的点）、`scalar`、`mem`、`wmma`、`valu`。

### 3.2 依赖图（`must_order(a, b)`，a 在 b 之前时能否交换）

- 任一是 `bar` → 不可交换（没有指令能跨越等待/屏障）；
- 同为 scalar、同为 mem、同为 wmma → 保持原顺序（计数器语义、累加链、SALU 的 SCC 链最保守）；
- VGPR / SGPR 的 RAW、WAR、WAW；scalar 与任何指令共享特殊资源；vcc 的写读。

### 3.3 Mode 2 跨管线间隔（`cross_pairs`、`_spacing_ok`）

Mode 2 下只有 VALU→VALU 有硬件互锁。VALU→DS/VMEM 读、DS/VMEM 读→VALU 覆盖、VALU↔WMMA、
WMMA↔内存之间靠 `s_wait_alu va_vdst(N)` 的计数或原有的 VALU 间隔保证。重排可能让生产者落进
“最后 N 条 VALU”从而失去保护。规则：**每一对有寄存器关系的跨管线指令，中间的 VALU 条数不得少于原排布**
（v_nop 也算 VALU）。在 `optimize` 里作为搜索约束，在 `check` 里独立复查。

### 3.4 搜索与输出

- `optimize`：贪心爬山。每轮随机顺序遍历非 bar、非 wmma 指令，尝试移到 ±window 内每个合法位置
  （`_can_move` 检查被跨过的指令都可交换、`_spacing_ok`），取模型周期最小的；一轮无改进就停。
  不同 seed / window 落到不同局部最优，取若干次中最好的再上机。
- `cost`：loop 模式用 `sim.timeline` 的稳态每轮周期。
- `emit`：先写入口 MSB，再只在某条带 VGPR 操作数的指令需要的 MSB 与当前不同时插入
  `s_set_vgpr_msb (旧<<8)|新`，末尾恢复出口 MSB；输出原始行（保留编码注释，replay 需要）。

### 3.5 独立校验（`check(orig, new)`，`--check NEW`）

1. 按 `(文本, 有寄存器时的 msb)` 的第 k 次出现一一对应，指令多重集合必须相同；
2. 数据流：每条指令每个读资源的“最后写者”相同；每个资源的最终写者相同（循环携带值）；
3. 每条指令所在的“屏障区间”相同（没有跨越 bar）；
4. scalar / mem / wmma / bar 各自的顺序不变；
5. 跨管线依赖对之间的 VALU 条数不减少；出口 MSB 相同。

校验与搜索代码路径不同（数据流比对 vs 成对可交换判断），互相兜底。

## 4. 上机 A/B（`replay.py`）

- `replay a.s b.s ... [--no-fence] [--save x.json]`：每个文件是一个变体，在同一 kernel 中测量；
  输出逐条“实测 / 模型 / 差 / reason”、W 间隔对比、每轮周期。`--no-fence` 不在回边前清零计数器，
  更接近真实循环。
- `--load x.json`：只用 CPU 重新与当前模型对比（改模型后快速看效果）。
- 比较只看差值：模型绝对值有块相关的常数偏差（外壳循环开销、未建模细节）。

## 5. 推荐流程（真实代码）

```
sim 看 reason → optimize 多个 seed/window → --check 全部 → replay base + 候选（+ 手工方案）
→ 取实测最好 → 必要时消融定位残差 → 新探针族 → 改模型 → 再搜索
```
