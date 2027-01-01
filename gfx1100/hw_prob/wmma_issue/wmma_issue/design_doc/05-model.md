# 05 发射模型（`model.py`）

## 1. 算法

单 wave 顺序发射的**贪心最早时间**模拟：

```
for 每条指令 x:
    a = attrs(x)                                   # 单元 unit、子类 sub、大小、计数器、SGPR 读写……
    if a 是 MSB / s_wait_alu: 只更新状态（MSB 值、MSB 连串；wait_alu 设下一条的下界），不占拍
    t = max(上一条 + 1, next_min)
    t = up(t, 各成对下界, reason)                  # MSB 空洞、seq 间隔、SGPR 互锁、WMMA 间隔、v_nop→SALU……
    t = up(t, 依赖滞后下界, reason)                # VGPR 依赖（mode "lag"）
    while 不满足集合/资源约束: t += 1              # VALU 槽位窗口、trans 速率、队列令牌、在途上限、取指字节
    发射在 t；更新状态（last_w、队列、在途、取指桶、ALU 完成时间、内存完成时间、SGPR 生产者……）
    s_wait_*cnt：实际“发射拍”= 等到计数满足的拍
```

`up(t, v, reason)`：若 v > t 则 t = v 并记录 reason。`simulate(seq, explain=True)` 返回每条的发射拍
和最后起作用的 reason，因此每个预测都可解释。

循环稳态：`predict_case` 把一轮 body 连续模拟两次，只取第二轮（覆盖跨回边的状态：在途 TDM/store、
队列、滞后）。`sim.timeline(loop=True)` / `query` 用多轮取后半平均。

## 2. 约束类别（新规则先归到其中一类）

| 类别 | 例子 | 实现位置 |
|---|---|---|
| 成对下界 X→Y ≥ d | seq_after_x、TDM→next、v_nop→SALU、SGPR 互锁、WMMA 间隔 | `up(t, prev_t + d, ...)` |
| 集合约束 | VALU 只能在最近 W 后的 `valu_slots`（c < valu_free 时） | 发射搜索循环 |
| 速率 | trans 窗口内 3 拍一条、f64/mul_lo 占 VALU | `last_trans`、`valu_next` |
| 令牌桶队列 | store、慢 SALU：每条服务 S 拍、积压上限 B | `queues` |
| 在途上限 | TDM 3 条/83 拍释放、s_load_b128、v_cmp(VCC) | `inflight` |
| 取指字节桶 | rate 9.6 B/拍、cap 20 B | `fetch_level` |
| 读口 | store 数据在无 VALU/WMMA 读的拍读出，积压抢 VALU 槽 | `sdr`、`rbusy` |
| 完成时间 | 计数器延迟与返回顺序，供 `s_wait_*cnt` | `outstanding`、`mem` |
| 执行滞后 | VGPR 依赖使执行晚于发射；滞后超阈值才阻塞发射 | `_lag()`、`dep` |
| MSB 连串效应 | 紧跟内存/seq/WMMA 的 MSB 连串造成空洞 | `msb_after_*` |

## 3. 执行滞后模型（VGPR 依赖）

```
每条 ALU 指令在 e = t + lag 执行
对每个源 VGPR r：e = max(e, ready[r])          # ready[r] = 生产者执行拍 + fwd[生产者子类]
trans 结果被覆盖（WAW）：e ≥ trans_ready − waw_trans
trans 在 W+6、下一条 VALU 在 W+7：e ≥ trans_e + gap   （trans_tail）
lag = e − t；ready[dst] = e + fwd
发射前：若 lag > backlog（W 4 / trans 13 / 其它 20）：t += lag − backlog，lag = backlog
s_wait_alu va_vdst(0)：lag = 0
```

这样“代价被前端吸收、几个窗口后才在 W 间隔上兑现”的现象用一个状态量就能表达；总代价准确，
具体落在哪个窗口有 ±3 窗口误差。寄存器按 `s_set_vgpr_msb` 低字节换算成物理号
（[1:0] src0、[3:2] src1、[5:4] src2、[7:6] dst，物理 = 256 × 页 + v，`vregs()`）。

## 4. 参数

- `PARAMS` 是带注释的默认值（来自对应族的直接读数）；`knowledge.json` 逐键覆盖。
- 拟合会改的：回边、队列 S/B、在途 N/释放、TDM 堵塞后间隔、取指 rate/cap；
  直接读表的：`sgpr_pair`、`mem`、ALU 延迟。其它（槽位、空洞、依赖）手工从族中读出。

## 5. 写规则的规范

1. 数值进 `PARAMS` 并注释含义和证据族；逻辑进 `simulate()`，用 `up(..., "reason")` 施加。
2. 跨指令的状态加到 `State`，在合适位置重置（MSB 连串在每条非 MSB 指令后清零）。
3. 写成机制，不写 case 特判；新规则后跑全量 `evaluate`，原有族不允许退步。
4. reason 字符串要能指导改法（SKILL.md 的 reason 表与之对应）。
5. 给新规则加单元测试：最小序列 + 期望发射拍（`tests/test_selfstudy_gfx1250.py`）。

## 6. 指令归类（`attrs`）

目录类直接查家族；原始文本按前缀：`v_wmma` → wmma；`v_exp/rcp/sqrt/log/rsq/sin/cos` → trans；
`_f64` → dp；`v_mul_lo_u32` → quarter；`s_wait_alu` → waitalu；`s_wait_*`、`s_nop` → seq；
`s_load/s_buffer_load` → smem；`ds_` → lds；`global_/buffer_` → vmem（store/atomic 为 wide）；
其余 `s_` → salu，`v_` → valu core。`sim.classify` 再把真实汇编映射到最接近的已测类（`~` 表示近似）。
