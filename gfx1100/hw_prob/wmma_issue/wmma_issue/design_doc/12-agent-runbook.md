# 12. 由 Agent 执行的自学：先验 → 理论 → 实测 → 打包

> 移植第一步先做[时钟与排名校验](19-port-clock-check.md)。ATT 发射间隔更短的排列可能实际更慢。

执行手册是根目录的 [AGENTS.md](../AGENTS.md)。本篇讲设计：为什么分成理论和实测两段，二者怎样对账，理论决定不了的问题怎样变成测试和可信经验，以及 Agent 能自主做什么。

## 1. 为什么要理论阶段

只靠黑盒测量学不到三类知识（见 [11](11-new-arch-workflow.md) 的限制一节）：

1. **正确性契约**：
   - 测量只能看到"这样放没出错"，看不到"手册要求至少放几条"；
   - 也看不到资料里写明、但当前测量不敏感的规则，例如 scale 源忽略 MSB、VOP3PX2 clause 的 bug 规则、EXEC 必须全 1。
2. **方法**：怎样还原物理寄存器、重算等待、复核输出。这些与硬件数字无关。
3. **语义**：计数器的含义与顺序、SCHED_MODE 2 暴露了哪些 hazard、`s_delay_alu` 怎样计数。

这些知识都写在手册、设计方图表、已有 skill（含硬件团队经验）里。理论阶段让 Agent 先把它们整理成可核对的结论（claims），再用自学测量逐条对账。

反过来，资料也会出错或过时，这正是要和实测对账的原因。gfx1250 的示范里，对账发现了：

- 手册两处说法自相矛盾（16 位 WMMA 能否与 trans 共执行，实测可以）；
- 图表推出的结论不成立（读 D 最后一个 DWORD 并不需要更多 V_NOP）；
- 学到的参数比手册多 1 拍（trans 转发 8 拍，手册说 7 级流水）；
- 一条表面上的矛盾其实是探针网格太粗：iu8 D→A 自动结果 10，补测 k=9 后与手册的 9 一致。这次之后，`hazard.py` 改成连续网格。

## 2. 数据流

```
../knowledge/        公共先验：manual/、skills/ 与公共资源登记
knowledge/           专属资料 + SOURCES.md（研究与分发规则）+ priors.json
      │ theory extract（PDF → 文本，带页标记）
theory/sources/       不分发
      │ Agent 阅读、推导
theory/*.md           主题文档
theory/claims.json    每条结论：来源页码、核对方式、fact / asm / test / evidence
      │ pipeline: theory 步骤（格式 + 汇编器核对）
      │ pipeline: hwcheck … hazard（自学测量；claims 中的 fact 并入先验核对，fact 里的 X 进入窗口实验）
      │ pipeline: claimtest 步骤（claim 测试上机 → results/claim_tests.json）
      │ pipeline: fit … patterns, verify 步骤
results/verification.json    每条结论的状态
      │ pipeline: skill 步骤
skills_out/skills/wmma-interleave-<arch>/
    SKILL.md 第 4 节           hazard 手册 vs 实测、不符结论、必守规则、未确认项
    references/verification.md 全表与来源
    references/experience.md   claim 测试：用例、判定条件、原始数据与结论（可信经验）
    references/theory/         文档、claims.json、evidence/
    assets/knowledge/          SOURCES.md 中 distribute = yes 的资料
```

## 3. claims 的核对方式

| verify | 判定 | 用在 |
|---|---|---|
| `none` | derived | 手册写得明确、没有疑点的定义、语义、方法 |
| `assembler` | llvm-mc 接受 / 拒绝与预期一致即 confirmed | 操作数约束、编码合法性（例如 SRC2 不能是 SGPR，但汇编器接受非零内联常数，这一点也是 claim） |
| `hw` + `fact` | 与 `wmma_patterns.json` 或 `knowledge.json` 自动比对 | 间隔、槽位、共执行、hazard（`max` = 手册上限）、模型参数（`param`） |
| `hw` + `test` | claim 测试上机自动判定（优先于 fact） | 需要新实验的问题，例如 scale 取哪个寄存器、LDS→MSB 空洞、某个模式位是否生效 |
| `hw` + `probe` | unverified（只有文字测法；`theory check` 会提示补写测试） | 暂时写不出测试的问题 |
| `evidence.override` | 以 evidence 为准 | 自动判定因测量粒度、条件或测试缺陷而失真，Agent 复核后改判 |

fact 和 evidence 共用一套比较代码（`priors.check_fact`）。priors.json 里的 fact 也走这套代码，所以先验核对表（wmma-patterns 第 7 节）同时列出两种来源，claim 来源的标上 claim id。claim 的 `evidence.override` 在先验核对表和 verification 中都生效，两处结论一致；表里另注自动核对的结果。

## 4. 理论决定不了的问题：claim 测试 → 可信经验

理论阶段的 Agent 不只是标记“待测”，而是把问题写成可执行的测试，放在 claim 的 `test` 里（`selfstudy/claimtest.py`）：

- `timing`：类名序列（复用 study 的 kernel 与 ATT 采集，raw 族 `claims`），断言比较发射拍；
- `correctness`：producer / filler / consumer（复用 hazard 的 ref / stale 逐位比对），断言比较 verdict 或 `min_safe`；
- `require`：前提条件。它不满足时结果是 unverified 而不是 contradicted，用来防止测试缺陷被误判成“资料错了”。

自学阶段 pipeline 的 `claimtest` 步骤上机运行并判定，`verify` 采用其结果，skill 的 `references/experience.md` 列出每条的用例、条件、实测值和结论。这样理论推导与自学经验进入同一个产物，而且每条经验都能复现。

设计要点：

- **断言来自资料，不来自数据**。资料说法含糊时拆成几条可证伪的断言，每条带 `note` 说明含义。
- **对照与敏感性**：计时测试带去掉被测因素的对照；正确性测试要求 ref ≠ stale。不敏感的用例判定无效。
- **先审查再采信**：Agent 对每条 contradicted 先排除测试缺陷，再写 evidence。
- **前提不成立往往是新知识**，可以变成新 claim。gfx1250 的例子：
  - 原问题是“被 EXEC 跳过的 VALU 是否计入间隔”。第一版测试判为 contradicted，审查发现包装用的 EXEC 写入本身已经让结果正确；
  - 由此得到新结论“写 EXEC 会等在途 WMMA”，写成新 claim 并确认；
  - 原 claim 加上 `require` 后改判为 unverified，并写明原因。

## 5. 雏形知识点的归宿（gfx1250）

自学项目之前有一份手写的排布 skill，带两轮上机标定（r1：14 项墙钟 + 多 wave；r2：单 wave ATT 逐拍）。它是本项目的雏形，不作为先验资料放进 `knowledge/`。
它的知识点逐条拆开，按下表去处理，存档随后删除。

| 知识点 | 去处 | 结果 |
|---|---|---|
| 槽位图转录（E/I/V、间隔、I 拍） | theory，已有 `slots.*_interval` / `*_valu` | confirmed |
| 尾部 V 拍不可用，超额 VALU 从最后一个 V 之后发（F16 c9） | theory `slots.*_valu_free`（槽位图推论，fact 与参数 `valu_free` 比对） | 7 条 confirmed |
| D 逐寄存器对就绪（F16 14 + ⌊k/2⌋ 等） | theory `slots.d_ready_*` + claim 测试 | contradicted：硬件不互锁，整组 D 一起可读，软件间隔按最后一对算 |
| 右侧 dependency 数不是拍数；16 W 的 c120 / c128 / 就绪 | theory `slots.dep_numbers_not_cycles`、`slots.ready_tail` | derived |
| V_Trans 结果 c8 可读 | theory `dep.trans_ready_fig` | confirmed（手册 7 级不成立） |
| SP0 / SP1 与 LDS 端口；r1 多 wave 时 LDS 成瓶颈 | theory `slots.lds_ports`（手册 §1.5 + 图）+ 多 wave claim 测试（`threads`） | confirmed：同端口的 wave 才拖慢 |
| SALU / DS 按序占 V 拍（sssvvvv 11 对 svvssvv 8） | theory `slots.in_order_issue`（手册 §1.5）+ 测试；自学 single / phase 族 | confirmed |
| 回边后首组额外延迟（r1 msb_alternating 10 拍） | theory `slots.backedge_refill`（手册 IB / IS）+ 测试；自学新族 `loophead` | contradicted：本工程的循环结构下 6 种形状都无额外延迟 |
| bank 启发式 reg % 8 | theory `dep.vgpr_bank_conflict`、`slots.bank_conflict_window`（手册 §1.5.1 / §5.3.2 + vgpr-bank）+ 测试 | confirmed，代价大（窗口间隔 8 → 20–25）；模型未建模 |
| LDS → set 空洞、v_nop 规避 | theory `msb.lds_then_set_hole`（set-vgpr-msb + 手册 §5.3.3） | confirmed |
| 有用 SALU / VALU 也能避开空洞（r2） | theory `msb.useful_op_between`，改为由手册共发射表推出 | confirmed |
| 空洞挡住 WMMA、冗余 set 也触发、SALU 前置无效、多条 set 累加、VNOP → SALU ≥ +5（r2） | 自学 `special` 族已测并拟合（`msb_w_hole`、`msb_hole`、`vnop_to_salu`） | 只有实测依据，不写 claim |
| dst MSB 稳态切换免费 | theory `msb.in_wmma_window` + 自学 winbw | confirmed |
| `s_wait_alu va_vdst(0)` 保证 WMMA 完成 | theory `dep.wait_vavdst_completes_wmma`（手册 §4.3.7.4）+ 测试 | confirmed |
| TENSORcnt / DScnt 不是 WMMA 计数器 | theory `dep.counters_not_wmma` | derived |
| VOPD 两半共用 MSB、MSB 跨分支 / 回边归一 | theory `msb.vopd_shared`、`msb.state_across_branches`（手册 §3.3.2.3） | derived |
| EXEC 跳过的 VALU、LD_SCALE 原子单元、同类按序重算 wait | 原 claim 改引手册 | 不变 |
| 方法：还原指令流、约束图、重算等待、目标与下界、复核、数值测试 | `method.*` 改引手册与 wait-alu / set-vgpr-msb / disasm-co | derived |
| 方法：读 ATT（time + stall、MSB 无 token、第二组起量）、单 wave 隔离 | `method.att_reading`、`method.single_wave`（parse-ttrace / dump-ttrace、手册 LDS 容量） | derived |
| r1 循环控制伪影、墙钟斜率法 | 自学 kernel 结构（sentinel W + fence）与 correctness-method §4 已覆盖 | - |

经验：

- 雏形里大部分"只来自实测"的点，在手册或已有 skill 里其实找得到依据（共发射表、IB / IS、bank 轮转、LDS 总线）。先找依据，再写 claim 测试，结论才可复现、可解释。
- 雏形的几条结论在本工程没有复现（回边延迟、D 逐对就绪），说明当时的条件（循环结构、计时方法）没有记录清楚。claim 测试把条件写进用例，避免同样的问题。

## 6. Agent 的自主范围

可以自主做：

- 写或改 `theory/` 下的文档、claims 和 claim 测试；
- 在 `experiments.py` / `hazard.py` 中加实验族和测试；
- 跑单个 GPU 任务；
- 改 `model.py` 后重新拟合；
- 重新生成 skill。

必须遵守：

- **一次一个 GPU 任务**。
- **已有测量只追加，不改写**。复测用临时结果目录（`SELFSTUDY_RESULTS=/tmp/...`），结果作为 evidence 存进 `theory/evidence/`。
- **不分发 `distribute: no` 的资料原文**。`sources/` 永远不进 skill。
- **矛盾要保留**，不能为了让状态好看去改 claim 的说法。

要停下来问用户的情况见 AGENTS.md §4。

## 7. 完成判据

- `theory check` 退出码 0，assembler 类 claim 全部 confirmed；
- `pipeline` 各步完成，`evaluate` 的 ALL rows ≥ 90%；
- 每条 contradicted 都审查过测试并写明原因；每条 unverified 都有测试（或写明为什么写不出），且前提不成立的原因写在 evidence.note；
- `python3 -B -m pytest -q -p no:cacheprovider tests/` 全过；skill 能在工程外独立运行（`PYTHONPATH=<skill>/scripts`），`scripts/` 只带运行所需的结果文件（`skill.RUNTIME_RESULTS`），不带原始测量。

gfx1250 当前状态：

- 137 条结论：derived 46、confirmed 80、contradicted 9（均写明原因）、unverified 2。
- claim 测试 17 条：
  - confirmed：scale 源忽略 MSB；LDS→MSB 空洞存在，插 v_nop / SALU / VALU 都能消除；写 EXEC 会等在途 WMMA；`s_wait_alu va_vdst(0)` 保证 WMMA 完成；
    按序发射；VGPR bank 冲突（纯 VALU 与 WMMA 窗口内）；LDS 端口按图示分组；
  - contradicted：TRANS 后 0 条间隔即正确（手册要 1 条）；SCHED_MODE[4] 写入后读回为 0；D 逐对就绪（3 条）；回边后首窗口变慢；
  - unverified：被 EXEC 跳过的 VALU 能否计入（WMMA 之后构造不出这种场景）；DISABLE_VALU_STALL（该位写不进，默认模式也观察不到停顿）。
