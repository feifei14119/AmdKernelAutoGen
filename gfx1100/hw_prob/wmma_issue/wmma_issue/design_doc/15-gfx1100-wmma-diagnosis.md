# GFX11 手册复核与 WMMA 低命中率诊断（2026-10-13）

下文保留修复前的诊断与 13.75% 基线。后续已接入共享队列模型，同一旧数据集达到 39.71%；修复内容、新实验与剩余限制见 [发射队列修复](16-gfx1100-issue-queue-fix.md)。

完整模型的低命中率主要来自模型结构与 gfx1100 不匹配。当前固定槽位模型把较早的 ATT 发射位置解释成免费穿插，遗漏 WMMA/VALU 共享执行资源的代价与队列回压；跨管线保守互锁也尚未建模。样本数已足以给出稳定反例，增加同类重复测量不能解决这些问题。

本轮整理了 [theory](../theory/README.md)，新增手册来源、页码及逐条证据，另写 [diagnose.py](../selfstudy/diagnose.py) 复核已有数据。没有修改完整模型或其参数来抬高评分。原有 raw、hardware 和 hazard 测量保持不变；新增两条 correctness claim 测试。

## 1. “置信数量”对应哪些数字

| 指标 | 数量 | 含义 |
|---|---:|---|
| 全部有效 timing 用例 | 5,990 | 29 个有数据的实验族，无采集错误、无评分异常 |
| 完整模型 exact rows | 22,785 / 165,657 = **13.75%** | 相对于基准 WMMA/首指令的逐行发射拍完全相等 |
| wmma 短序列 exact rows | 1,150 / 6,132 = 18.75% | 含初始/过渡窗口 |
| wmma_steady exact rows | 1,508 / 21,492 = 7.02% | 长序列中，错误间隔会逐窗口累计偏差 |
| wmma_convergence_v2 exact rows | 2,273 / 27,960 = 8.13% | 跨长度及重复采集，完整模型仍不准确 |
| 稳态吞吐模型留出组合 | **84 / 84** | 同一种 WMMA + 独立 v_add_f32，0..16 条范围内，预测尾部间隔 |
| 理论结论 | 46 | derived 20、confirmed 18（汇编 8、硬件 10）、contradicted 1、unverified 7 |

旧 theory 只有 9 条，其中 confirmed 主要是汇编语法检查。理论确认条数偏少，是因为此前没有读到手册，很多已有 hazard 数据也没有接到 claims。这个问题与完整模型的低逐拍精度是两个问题。

以上均不是统计置信区间。各迭代通常来自同一 wave，不能把行数当作独立样本数计算“95% 置信度”。84/84 只验证限定场景的稳态间隔，不证明逐条发射时间或任意混排正确。

## 2. 主因：固定窗口无法描述共享执行资源与回压

手册 §1.4.1（PDF pp.31–32）说明 SQ 发射之后还有读取 FIFO 和 operand gathering。§4.6.9（PDF p.120）把 WMMA 归入 VALU/DOT 数学资源，并限制其与其他 VALU 运算共执行。

```mermaid
flowchart LR
    SQ["SQ 仲裁 / ATT successful issue"] --> FIFO["读取 FIFO / operand gathering"]
    FIFO --> ALU["VALU 执行资源：WMMA、普通 VALU、TRANS"]
    ALU --> WB["写回 / 计数器递减"]
    FIFO -. "队列满时回压" .-> SQ
    WB -. "跨管线互锁放行" .-> SQ
```

这是层次关系示意，未声称已经识别内部队列深度。VALU 能在 WMMA 后一拍被 SQ 接收，不代表它在这一拍完成，也不代表下一 WMMA 没有代价。

当前 F32/F16 WMMA 参数为 `interval=17, valu_slots=[], valu_free=1, latency=35`。`wmmafit.derive()` 从第一个可见 VALU 的相对位置得到 `valu_free=1`；`fit.learn_wmma()` 将该值送入完整模型。模型在 `simulate()` 中只要求 `rel >= valu_free` 就允许后续 VALU 连续发射，而 `dep.on=false`、`queues={}` 没有补上执行队列的限制。`wmmafit` 虽提取了 `overflow`，完整模型没有用它支付逐条混入 VALU 的稳态吞吐代价。

可复核反例，使用 `wmma_steady` 中 `w_f32_16x16x16_f16_v{k}_steady16`：

| 每窗口独立 v_add 数 | 实测稳态 WMMA 间隔 | 完整模型间隔 | 稳态 item 偏移示例（group 12） |
|---:|---:|---:|---|
| 0 | 17 | 17 | — |
| 1 | 19 | 17 | 1 |
| 2 | 20 | 17 | 1, 19 |
| 4 | 22 | 17 | 1, 2, 20, 21 |
| 8 | 26 | 17 | 1..7, 25 |
| 16 | 34 | 17 | 1..7, 25..33 |

v1 的稳态 VALU 位于 +1，但整个窗口仍多 2 拍。v2 的第二个 VALU 等到 +19。v4 的停顿又落到第三个 VALU，而 v8/v16 落到第八个。单个固定 `valu_free` 或与装填量无关的“免费槽位”无法同时解释这些现象。

限定吞吐模型用 `gap(0)=17`，`gap(k>0)=18+k` 描述这个类，能预测上述尾部间隔。但这个总量公式没有告诉模型将停顿放在哪条指令上，也不能解释进入混合流时的队列状态。

## 3. 瞬态误差与完整模型缺失的依赖机制

v1 用例的实测前几段间隔是 `16, 19, 35, 34, 19, 19, ...`。到 group 4，实测 WMMA 位于 104 拍，模型位于 68 拍；随后模型还以 17 而非 19 的斜率前进。两条 warmup WMMA 并没有让混合流从第一个窗口就处于稳态。

exact row 的严格口径会同时计入初始相位和错误斜率，但不能因此将低命中率归咎于评分太严格。即使诊断性地排除 warm 行，wmma_steady 也仅为 1,508 / 20,988 = 7.19%；它不是只错在几条热身指令。正式 ALL 分母仍保留原定义。

完整模型还缺少以下已由手册指出的机制：

- §5.4.1.3（PDF pp.216–217）：VMEM/FLAT、LDS indexed 的 VA_VDST 等保守检查，不比较具体寄存器编号。无显式 RAW 的 LDS 也会等待在途 VALU。
- §5.4.1（PDF p.215）：执行端 ALU forwarding/interlock；依赖的代价不一定全部表现为消费者的即时 SQ stall。
- §5.4.2（PDF pp.217–218）：bank 读取、source cache、前序指令复用。固定 A/B、轮转累加器和固定 VALU 源只覆盖特定读取历史。

这些机制说明 `dep`、`storeread`、`sgpr` 等族需要分别建模。将独立校准的吞吐或 wait-release 数字填入参数表，不会自动生成这些状态转换。

## 4. 抖动不是主要原因，隔离仍是限制

| 实验族 | jitter=0 用例 | 这些用例的 exact rows |
|---|---:|---:|
| wmma | 199 / 252 | 905 / 4,677 = 19.35% |
| wmma_steady | 190 / 252 | 1,187 / 15,466 = **7.67%** |
| wmma_convergence_v2 | 273 / 360 | 1,844 / 23,099 = **7.98%** |

这里的零抖动指记录中各次迭代的相对发射时间范围为零，不是全系统不存在扰动。这组诊断分母不替代 ALL。零抖动长序列仍明显预测失败，足以排除“主要因为随机噪声”的解释。

252 个长序列、360 个 convergence 用例的 WMMA 间隔尾部均能收敛；短序列只有 52/252 个满足当前尾部检查。可用的稳态观察数量已经不少。

默认 ATT 采集发射 1024 个 workgroup，失败时还可能增加。单 workgroup 一 wave 和 64 KiB LDS 不能证明目标 wave 独占 WGP/SIMD。此前单工作组对照未捕获 wave，见 `results/isolation_status_v2.json`。本轮没有重启这些已失败的隔离尝试，也未将争用认定为已经证实的主因。

## 5. 手册复核与本轮新增实验

**SCHED_MODE 旧结论错误。** PDF p.48/p.53 列出了编号 26 及低两位 DEP_MODE。LLVM 拒绝 `HW_REG_WAVE_SCHED_MODE` 助记名，仅是名称不被支持；数字编码可汇编。旧 `execution.no_sched_mode` 保留并改为 contradicted；没有把 `target.sched_mode` 改成 true 后自动跑 mode 2。

本轮 `execution.launch_mode_zero` 在 GPU 读取 `hwreg(26,0,2)`，与常量 0/3 两个不同参考比较，确认本次 launch 默认值为 0。历史 `wmma_hazard.json/entry_mode=0xffffffff` 是原代码写的占位数，不是实测模式；生成的 patterns 现在保留 raw 值并将未知模式表示为 null。

本轮 `operands.exec_forced` 用零 EXEC、半 EXEC 两个用例与全 EXEC 的 WMMA 参考结果比较，均通过。两项测试合计 3 个逻辑用例、36 个 ref/stale/filler 数据块，每个运行 3 次，使用三个初始化数据集，ref 稳定且对照敏感。只比较当前 F32/F16 指令的首末结果 DWORD，不扩大到所有输出与 opcode。

**现有 hazard 数据与手册关键要求相符。** D→A 的 12 类均需要 1 条 V_NOP/独立 VALU；D→B 的 12 类在当前布局下 0 条正确，但手册“1 条足够”仍成立，不能据此撤销任意重叠布局的保守要求。D→VALU 及 VALU→WMMA 的已测依赖可不插软件间隔，但可能发生硬件停顿。S_NOP 不可靠替代 VALU 间隔。

保留 7 条未确认项：WMMA 两组手册速率、F64 两处冲突速率、SMEM 两处冲突的 LGKM 增量、带内部追问的 S_DELAY_ALU 共发射例外。每条 claims 的 evidence 说明当前数据为什么判不了。尤其手册 WMMA 的 32/16 cycles 与当前 VGPR C 裸间隔 17/18 ATT cycles 不能在未对齐口径前直接判为硬件反例；C=0 变体又分别为 16/17。

## 6. 后续提高精度的顺序

1. 先建立 gfx1100 的 SQ 发射、有限容量队列、VALU 执行、写回/计数器四层状态；保留现有模型和数据作对照。以 v0/v1/v2/v4/v8 的逐组时间线同时约束模型，不能只拟合总间隔。
2. 独立改变 WMMA warmup 长度、累加器周期、VALU 数量与前序流，判断回压状态及转折位置；用未参与拟合的长度/装填量做留出验证。ATT 数据能约束模型，但未必唯一确定真实微架构队列深度。
3. 增加正常模式下无 RAW/有 RAW 的 WMMA→LDS/VMEM、SALU→SMEM 对照，识别保守计数器与执行依赖。研究其他 DEP_MODE 时先验证模式写入和数值正确性，不能直接沿用 mode 0 的规则。
4. 独立校准时间单位与隔离条件，再判断手册执行速率；最后覆盖缓存/bank、跨 wave 争用和随机混合族。

验收仍要求完整 ALL ≥90%，新增规则不得使既有各族下降超过 1 个百分点。当前成果是理论补全与原因定位，完整混排预测器仍未通过验收。

## 7. 复现

在工程根目录运行，前三项不启动 GPU：

```bash
python3 -B -m selfstudy.theory check
python3 -B -m selfstudy.diagnose --out /tmp/wmma-diagnosis.json
python3 -B -m selfstudy.claimtest list
python3 -B -m pytest -q -p no:cacheprovider tests/
```

诊断的结构化结果为 `selfstudy/results/wmma_diagnosis.json`，含 raw 输入哈希、分母、逐例预测/实测和 hazard 汇总。新增 correctness 原始结果在 `results/claim_tests.json`，完整结论核对在 `results/verification.json`。试跑或重测仍遵循 AGENTS.md，将结果指向 `/tmp` 副本。

本轮检查结果：

- `theory check` 通过，8 条 assembler claim 全部 confirmed，无 only-a-probe-plan 提示。
- 在 `/tmp` 结果副本运行全量 `pipeline --dry` 通过，包含新增 claim 的 36 个数据块。
- 全工程 CPU 回归 97 passed、3 skipped；跳过的是已有 gfx1250 环境依赖检查。gfx1100 严格验收运行的 41 项测试全部通过。
- `pipeline --from patterns --experimental` 完成，生成资料与 skill 已同步；模型验收仍为 experimental、13.75%。
- 31 个原有 timing/hardware/hazard 文件的 SHA-256 未变；claim raw 从 0 条追加到 3 条，未替换旧记录。生成 skill 不含 PDF 或抽取全文。
