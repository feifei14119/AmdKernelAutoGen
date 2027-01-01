# WMMA 指令排布图样（自学生成，gfx1100）

> 本文件由 `scripts/selfstudy/gfx1100/patterns.py` 从实测数据自动生成，请勿手改；机器可读版本为同目录 `wmma-patterns.json`（schema `wmma-patterns/1`）。

**状态：experimental**。这些表是探针摘要；任意混排的逐拍规则尚未通过验收。

**前提**：wave32, one wave per workgroup, 64 KiB LDS per workgroup；cache 热；时序在 `RDNA3 launch default (SCHED_MODE was not sampled in historical captures)` 下测得；正确性探针在 launch 下各测 3 次（模式标记=None，0xffffffff 表示无该寄存器）。

**记号**：c = 该指令发射拍 − 前一条 WMMA 的发射拍。scale WMMA 以其 `WMMA_LD_SCALE` 前缀为基准（WMMA 本体在 c=1）。图中 `W` 为 WMMA，`L` 为 scale WMMA 的 LD_SCALE 前缀，`W'` 为不受阻时下一条 WMMA（scale 组为下一条的前缀）的位置，`V` 为不推迟下一条 WMMA 的 VALU 槽，`v` 为越过间隔后的单个额外槽（用它会把下一条 WMMA 推到 valu_free；`W'v` 表示与 W' 同拍），`V+` 为连续可发 VALU 的区域，`·` 为只能发非 VALU 的拍。

**类名**：去掉 `v_` 的 opcode，后接修饰符标签：`__fp6_fp6/__fp4_fp4/__fp8_fp4/__fp4_fp8`（A/B 格式）、`__reuse`、`__c0`（C 为内联常数）、`__sscale`（SGPR scale）。带多个修饰符时用格式标签对应的类。

## 1. 静态分析步骤

1. 按类名规则把每条 WMMA 归类，查第 3 节的类型表得到所属**窗口组**、间隔、槽位、延迟与累加链。
2. **先查正确性**（第 6 节）：对每条 WMMA 及其后读写同一寄存器的指令，数两者之间独立 VALU（或 `v_nop`）的条数，少于表中 VALU 列即为错误，除非中间有 `s_wait_alu va_vdst(0)`。trans 按 trans 列计；SALU、`s_nop` 只能按 s_nop 列计（按时间计）。`-` 表示未能测出，沿用 ISA 要求。
3. **WMMA→WMMA 间隔**：同组取前一条的间隔；不同组查第 5 节切换表（行为前一条的组，列为后一条的组）。后一条的 C 读前一条（同类）D 时取 max(间隔, 累加链)。
4. **窗口内容**（第 4 节）：VALU 按程序顺序占 `V` 槽，其次 `v`，再从 valu_free 起每拍一条；任何越过间隔的 VALU 都把下一条 WMMA 推到 ≥ valu_free，之后每多一条 VALU 再加 overflow 拍。非 VALU 指令 X 查该组的容量表：容量内不推迟 WMMA，超出后每条加“每多一条”拍；VALU 槽已满时，X 放在 VALU 之后加“槽满后 +k”拍，放在之前加“放在 VALU 前”拍。
5. **scale WMMA**：`WMMA_LD_SCALE` 前缀像一条 VALU，落在前一条 WMMA 窗口的 VALU 槽或 valu_free 处；前一窗口 VALU 槽全满时它被推迟（切换表的“槽满”列）。前缀与 WMMA 必须相邻。
6. **优化机会**：每个窗口未用的 VALU 槽数 = 槽数 − 窗口内 VALU 数；未用的非 VALU 容量；内容超过间隔的窗口（把工作移到有余量的窗口，同时满足第 2 步的距离）；放在 VALU 之后代价更大的 X 改放到前面。
7. 混合窗口的逐拍预测可运行学习模型（`scripts/selfstudy/gfx1100` 的 `query.py` / `sim.py`），其 WMMA 参数与本文件同源。

## 2. 硬件不执行的 opcode

汇编器接受、但 GPU 执行时报 ILLEGAL_INSTRUCTION（`hwcheck.py` 逐条实测）。静态分析遇到它们应直接报错：

（无）

## 3. 类型表（12 个硬件可执行的类）

窗口组 = 间隔、VALU 槽、trans/SALU 位置都相同的类（组名取其中最短的类名）。latency = WMMA 发射到 `s_wait_alu va_vdst(0)` 放行的拍数 − 1；累加链 = 每条都把前一条的 D 当 C 时的稳态间隔；周期 p = 每 p 条复用一次累加器时的间隔。

| 类 | 组 | 间隔 | VALU 槽 | 额外槽 | valu_free | overflow | 累加链 | p=2/3/4 | latency | wait 后间隔 | trans c (k=1/2/4) | SALU c (k=2/4) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `wmma_bf16_16x16x16_bf16` | `wmma_f16_16x16x16_f16` | 17 | - | - | 1 | 1 | 18 | 17/17/17 | 35 | - | 1 · 1,5 · 1,20,24,28 | 15,16 · 13,14,15,16 |
| `wmma_bf16_16x16x16_bf16__c0` | `wmma_f16_16x16x16_f16__c0` | 16 | - | - | 1 | 1 | 16 | 16/16/16 | 34 | - | 1 · 1,5 · 1,20,24,28 | 14,15 · 12,13,14,15 |
| `wmma_f16_16x16x16_f16` | `wmma_f16_16x16x16_f16` | 17 | - | - | 1 | 1 | 18 | 17/17/17 | 35 | - | 1 · 1,5 · 1,20,24,28 | 15,16 · 13,14,15,16 |
| `wmma_f16_16x16x16_f16__c0` | `wmma_f16_16x16x16_f16__c0` | 16 | - | - | 1 | 1 | 16 | 16/16/16 | 34 | - | 1 · 1,5 · 1,20,24,28 | 14,15 · 12,13,14,15 |
| `wmma_f32_16x16x16_bf16` | `wmma_f16_16x16x16_f16` | 17 | - | - | 1 | 1 | 18 | 17/17/17 | 35 | - | 1 · 1,5 · 1,20,24,28 | 15,16 · 13,14,15,16 |
| `wmma_f32_16x16x16_bf16__c0` | `wmma_f16_16x16x16_f16__c0` | 16 | - | - | 1 | 1 | 16 | 16/16/16 | 34 | - | 1 · 1,5 · 1,20,24,28 | 14,15 · 12,13,14,15 |
| `wmma_f32_16x16x16_f16` | `wmma_f16_16x16x16_f16` | 17 | - | - | 1 | 1 | 18 | 17/17/17 | 35 | - | 1 · 1,5 · 1,20,24,28 | 15,16 · 13,14,15,16 |
| `wmma_f32_16x16x16_f16__c0` | `wmma_f16_16x16x16_f16__c0` | 16 | - | - | 1 | 1 | 16 | 16/16/16 | 34 | - | 1 · 1,5 · 1,20,24,28 | 14,15 · 12,13,14,15 |
| `wmma_i32_16x16x16_iu4` | `wmma_i32_16x16x16_iu4` | 18 | - | - | 1 | 1 | 19 | 18/18/18 | 19 | - | 1 · 1,5 · 1,4,8,12 | 16,17 · 14,15,16,17 |
| `wmma_i32_16x16x16_iu4__c0` | `wmma_i32_16x16x16_iu4__c0` | 17 | - | - | 1 | 1 | 17 | 17/17/17 | 18 | - | 1 · 1,5 · 1,4,8,12 | 15,16 · 13,14,15,16 |
| `wmma_i32_16x16x16_iu8` | `wmma_f16_16x16x16_f16` | 17 | - | - | 1 | 1 | 18 | 17/17/17 | 35 | - | 1 · 1,5 · 1,20,24,28 | 15,16 · 13,14,15,16 |
| `wmma_i32_16x16x16_iu8__c0` | `wmma_f16_16x16x16_f16__c0` | 16 | - | - | 1 | 1 | 16 | 16/16/16 | 34 | - | 1 · 1,5 · 1,20,24,28 | 14,15 · 12,13,14,15 |

## 4. 窗口图样（每组一张）

容量 = 一个窗口里放多少条 X 仍不推迟下一条 WMMA（由 8 条 X 的实际发射位置数出）；位置 = 8 条 X 时各条的 c；每多一条 = 超出容量后每条增加的拍数；槽满后 +k = VALU 槽全部占满后再放 k 条 X 增加的拍数；放在 VALU 前 = 1 条 X 放在全部槽位 VALU 之前增加的拍数。

### `wmma_f16_16x16x16_f16__c0`（间隔 16，5 个成员）

成员：`wmma_bf16_16x16x16_bf16__c0`, `wmma_f16_16x16x16_f16__c0`, `wmma_f32_16x16x16_bf16__c0`, `wmma_f32_16x16x16_f16__c0`, `wmma_i32_16x16x16_iu8__c0`

```text
c :   0   1   2   3   4   5   6   7   8   9  10  11  12  13  14  15  16  17
      W           ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·  W'  V+
```

| 类别 | X | 容量 | 8 条时的 c | 每多一条 | 槽满后 +1 / +2 | 放在 VALU 前 |
|---|---|---|---|---|---|---|
| barrier | `barrier` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |
| nop | `s_nop0` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |
| nop | `s_nop3` | 3 | 6,10,14,18,22,26,30,34 | 0.5 | 0 / 0 | 0 |
| nop | `s_nop7` | 1 | 10,18,26,34,42,50,58,66 | 8 | 0 / 17 | 0 |
| wait | `s_wait_dscnt_idle` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |
| wait | `s_wait_kmcnt_idle` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |
| wait | `s_wait_loadcnt_idle` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |
| wait | `s_wait_storecnt_idle` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |

### `wmma_f16_16x16x16_f16`（间隔 17，5 个成员）

成员：`wmma_bf16_16x16x16_bf16`, `wmma_f16_16x16x16_f16`, `wmma_f32_16x16x16_bf16`, `wmma_f32_16x16x16_f16`, `wmma_i32_16x16x16_iu8`

```text
c :   0   1   2   3   4   5   6   7   8   9  10  11  12  13  14  15  16  17  18
      W           ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·  W'  V+
```

| 类别 | X | 容量 | 8 条时的 c | 每多一条 | 槽满后 +1 / +2 | 放在 VALU 前 |
|---|---|---|---|---|---|---|
| barrier | `barrier` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |
| lds | `ds_load_b64` | 0 | - | - | - / - | - |
| nop | `s_nop0` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |
| nop | `s_nop3` | 3 | 6,10,14,18,22,26,30,34 | 0.25 | 0 / 0 | 0 |
| nop | `s_nop7` | 1 | 10,18,26,34,42,50,58,66 | 8 | 0 / 17 | 0 |
| smem | `s_buffer_load_b32` | 0 | - | - | 17 / 17 | 17 |
| wait | `s_wait_dscnt_idle` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |
| wait | `s_wait_kmcnt_idle` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | - |
| wait | `s_wait_loadcnt_idle` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |
| wait | `s_wait_storecnt_idle` | >=8 | 3,4,5,6,7,8,9,10 | - | 0 / 0 | 0 |

### `wmma_i32_16x16x16_iu4__c0`（间隔 17，1 个成员）

成员：`wmma_i32_16x16x16_iu4__c0`

```text
c :   0   1   2   3   4   5   6   7   8   9  10  11  12  13  14  15  16  17  18
      W                       ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·  W'  V+
```

| 类别 | X | 容量 | 8 条时的 c | 每多一条 | 槽满后 +1 / +2 | 放在 VALU 前 |
|---|---|---|---|---|---|---|
| nop | `s_nop3` | 3 | 6,10,14,18,22,26,30,34 | 4 | - / - | - |
| nop | `s_nop7` | 1 | 10,18,26,34,42,50,58,66 | 8 | - / 2 | - |

### `wmma_i32_16x16x16_iu4`（间隔 18，1 个成员）

成员：`wmma_i32_16x16x16_iu4`

```text
c :   0   1   2   3   4   5   6   7   8   9  10  11  12  13  14  15  16  17  18  19
      W                       ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·   ·  W'  V+
```

| 类别 | X | 容量 | 8 条时的 c | 每多一条 | 槽满后 +1 / +2 | 放在 VALU 前 |
|---|---|---|---|---|---|---|
| nop | `s_nop3` | 3 | 6,10,14,18,22,26,30,34 | 4 | - / - | - |
| nop | `s_nop7` | 1 | 10,18,26,34,42,50,58,66 | 8 | - / 1 | - |
| salu | `s_mov_b64` | 4 | - | - | - / - | - |
| salu | `s_mov_s96` | 4 | - | - | - / - | - |
| salu | `s_mul_i32` | 4 | - | - | - / - | - |

## 5. 类型切换

组代号：G1 = `wmma_f16_16x16x16_f16__c0`；G2 = `wmma_f16_16x16x16_f16`；G3 = `wmma_i32_16x16x16_iu4__c0`；G4 = `wmma_i32_16x16x16_iu4`

**前一条窗口为空**：行 = 前一条 WMMA 的组，列 = 后一条的组，值 = 两条 WMMA 的发射间隔（对角线为同组间隔）。

| 前\后 | G1 | G2 | G3 | G4 |
|---|---|---|---|---|
| G1 | **16** | 16 | 16 | 16 |
| G2 | 17 | **17** | 17 | 17 |
| G3 | 17 | 17 | **17** | 17 |
| G4 | 18 | 18 | 18 | **18** |

**前一条窗口的 VALU 槽全满**：行 = 前一条 WMMA 的组，列 = 后一条的组，值 = 两条 WMMA 的发射间隔（对角线为同组间隔）。

| 前\后 | G1 | G2 | G3 | G4 |
|---|---|---|---|---|
| G1 | **16** | 16 | 16 | 16 |
| G2 | 17 | **17** | 17 | 17 |
| G3 | 17 | 17 | **17** | 17 |
| G4 | 18 | 18 | 18 | **18** |

自动归纳出的切换公式（对所有非 scale 的前一组都成立）：

- 进入 `wmma_f16_16x16x16_f16`：间隔 = interval(a)
- 进入 `wmma_f16_16x16x16_f16__c0`：间隔 = interval(a)
- 进入 `wmma_i32_16x16x16_iu4`：间隔 = interval(a)
- 进入 `wmma_i32_16x16x16_iu4__c0`：间隔 = interval(a)

前一条为 scale WMMA 时，它的基准是 LD_SCALE 前缀，所以到非 scale 类的间隔比表面多 1；进入 scale WMMA 时前缀提前 1 拍发射（占前一窗口的 VALU 槽）。

## 6. 依赖的安全距离（正确性实测）

每格为“生产者与消费者之间至少要隔多少条”，格式 `VALU / trans / s_nop`；`0` 表示硬件联锁，紧挨着也正确；`>24` 表示隔 24 条仍不正确（必须用 `s_wait_alu va_vdst(0)`）；`不可测` 表示结果与先后顺序无关（如该指令不改写的 D DWORD），不能据此推断无约束。在默认模式取 3 种寄存器数据、各 3 次运行中最保守的值。

在所有类上都由硬件联锁（0 条即可）的关系：VALU 读前一 WMMA 的 D（第一个 DWORD）（d_valu0），VALU 读前一 WMMA 的 D（最后一个 DWORD）（d_valuN），VALU 写前一 WMMA 的 D（WAW）（waw_d），VALU 写前一 WMMA 的 A（WAR）（war_a），VALU 写前一 WMMA 的 B（WAR）（war_b），下一 WMMA 的 B 读前一 WMMA 的 D（db），下一 WMMA 的 C 读前一 WMMA 的 D（累加链；swmmac 为原位累加）（dc），VALU 写 A，随后 WMMA 读 A（va），VALU 写 B，随后 WMMA 读 B（vb），VALU 写 C，随后 WMMA 读 C（vc）。

### 6.1 按窗口组（组内最保守值，静态分析可直接用）

| 组 | da |
|---|---|
| `wmma_f16_16x16x16_f16__c0` | 1 / 1 / 16 |
| `wmma_f16_16x16x16_f16` | 1 / 1 / >24 |
| `wmma_i32_16x16x16_iu4__c0` | 1 / 1 / 16 |
| `wmma_i32_16x16x16_iu4` | 1 / 1 / 24 |

### 6.2 按类（精确值；安全距离完全相同的类合并为一行）

| 类 | da |
|---|---|
| `wmma_bf16_16x16x16_bf16`<br>`wmma_bf16_16x16x16_bf16__c0`<br>`wmma_f16_16x16x16_f16__c0`<br>`wmma_f32_16x16x16_bf16__c0`<br>`wmma_f32_16x16x16_f16__c0`<br>`wmma_i32_16x16x16_iu4__c0`<br>`wmma_i32_16x16x16_iu8__c0` | 1 / 1 / 16 |
| `wmma_f16_16x16x16_f16`<br>`wmma_f32_16x16x16_bf16`<br>`wmma_f32_16x16x16_f16`<br>`wmma_i32_16x16x16_iu8` | 1 / 1 / >24 |
| `wmma_i32_16x16x16_iu4` | 1 / 1 / 24 |

列含义：`da` = 下一 WMMA 的 A 读前一 WMMA 的 D。n/a = 该类没有这种操作数。

归纳：trans 的所需条数 ≤ 普通 VALU 的情形占 12/12（trans 每条占更多拍，按时间计更“值钱”）；`s_nop` 远不如 VALU，不能按条数替代。

## 7. 先验知识核对

来自 `knowledge/gfx1100/priors.json` 与 `theory/gfx1100/claims.json`（来源列为 claim id）。实测优先：confirmed = 与实测一致；contradicted = 与实测不符（按实测排布，并复查先验来源）；unverified = 没有对应的测量，只能作为参考。claim 的 evidence 复核过（override）时以复核结论为准，括号里是自动核对的结果。

| 来源 | 先验 | 结论 | 实测 |
|---|---|---|---|
| `dep.wmma_da` | `{"kind": "hazard", "wmma": "*", "test": "da", "max": 1}` | confirmed | wmma_bf16_16x16x16_bf16=1, wmma_bf16_16x16x16_bf16__c0=1, wmma_f16_16x16x16_f16=1, wmma_f16_16x16x16_f16__c0=1, wmma_f32_16x16x16_bf16=1, wmma_f32_16x16x16_bf16__c0=1 …（共 12 项） |
| `dep.wmma_db` | `{"kind": "hazard", "wmma": "*", "test": "db", "max": 1}` | confirmed | wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0, wmma_f16_16x16x16_f16__c0=0, wmma_f32_16x16x16_bf16=0, wmma_f32_16x16x16_bf16__c0=0 …（共 12 项） |
| `dep.wmma_dc` | `{"kind": "hazard", "wmma": "*", "test": "dc", "max": 0}` | confirmed | wmma_bf16_16x16x16_bf16=0, wmma_f16_16x16x16_f16=0, wmma_f32_16x16x16_bf16=0, wmma_f32_16x16x16_f16=0, wmma_i32_16x16x16_iu4=0, wmma_i32_16x16x16_iu8=0 |
| `dep.wmma_d_valu0` | `{"kind": "hazard", "wmma": "*", "test": "d_valu0", "max": 0}` | confirmed | wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0, wmma_f16_16x16x16_f16__c0=0, wmma_f32_16x16x16_bf16=0, wmma_f32_16x16x16_bf16__c0=0 …（共 12 项） |
| `dep.wmma_d_valun` | `{"kind": "hazard", "wmma": "*", "test": "d_valuN", "max": 0}` | confirmed | wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0, wmma_f16_16x16x16_f16__c0=0, wmma_f32_16x16x16_bf16=0, wmma_f32_16x16x16_bf16__c0=0 …（共 12 项） |
| `dep.wmma_va` | `{"kind": "hazard", "wmma": "*", "test": "va", "max": 0}` | confirmed | wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0, wmma_f16_16x16x16_f16__c0=0, wmma_f32_16x16x16_bf16=0, wmma_f32_16x16x16_bf16__c0=0 …（共 12 项） |
| `dep.wmma_vb` | `{"kind": "hazard", "wmma": "*", "test": "vb", "max": 0}` | confirmed | wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0, wmma_f16_16x16x16_f16__c0=0, wmma_f32_16x16x16_bf16=0, wmma_f32_16x16x16_bf16__c0=0 …（共 12 项） |
| `dep.wmma_vc` | `{"kind": "hazard", "wmma": "*", "test": "vc", "max": 0}` | confirmed | wmma_bf16_16x16x16_bf16=0, wmma_f16_16x16x16_f16=0, wmma_f32_16x16x16_bf16=0, wmma_f32_16x16x16_f16=0, wmma_i32_16x16x16_iu4=0, wmma_i32_16x16x16_iu8=0 |

- gfx1100 / RDNA3 / wave32 / 默认调度模式；无 WAVE_SCHED_MODE、VGPR MSB 分页或 TDM。
- gfx1250 的槽位和延迟数字不适用于本架构；模型仍需查看 evaluate 报告。

