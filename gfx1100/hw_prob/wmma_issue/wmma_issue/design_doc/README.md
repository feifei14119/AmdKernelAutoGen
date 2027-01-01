# 设计文档：WMMA 指令穿插自学

这组文档讲清楚“自学发射模型”是怎么设计和实现的，目标是：**换一个新架构（或新 SCHED_MODE、
新 WMMA 类型）时，照着这些文档能在几天内写出同样的自学代码并得到可用的模型。**
本项目代码在 `../selfstudy/`。通用篇保留 gfx1250 的历史方法示例；
gfx1100 的移植、诊断和模型现状以 13–16 篇及本项目 README 为准。
两架构当前的 Python 包都为 `selfstudy`；复现 gfx1250 示例时应在其独立项目中运行。

| 文档 | 内容 | 什么时候读 |
|---|---|---|
| [01-methodology.md](01-methodology.md) | 为什么自学、可行性前提、闭环、基本原则 | 第一次接触；评估新架构能否这样做 |
| [02-architecture.md](02-architecture.md) | 模块划分、数据流、全部数据格式（Case/Line/raw/knowledge） | 动手写代码前 |
| [03-probe-and-capture.md](03-probe-and-capture.md) | 探针 kernel 结构、单 wave、ATT 采集与解析、发射拍定义 | 写 kernel.py / capture.py |
| [04-experiment-design.md](04-experiment-design.md) | 实验族设计方法、全部族的用途、从偏差到新族的过程 | 写 experiments.py、加新现象 |
| [05-model.md](05-model.md) | 发射模型的算法、约束类别、状态、每类规则的写法 | 写 model.py |
| [06-fit-and-evaluate.md](06-fit-and-evaluate.md) | 参数学习、留出集、各种误差指标、回归测试 | 写 fit.py / evaluate.py |
| [07-search-optimize-replay.md](07-search-optimize-replay.md) | 一袋指令搜索、真实汇编分析、等价重排与校验、上机 A/B | 写 query/sim/optimize/replay |
| [08-porting-guide.md](08-porting-guide.md) | 移植到新架构的逐步清单、里程碑、需要回答的问题 | 遇到新架构时 |
| [09-lessons-learned.md](09-lessons-learned.md) | 踩过的坑与对策 | 每次开始新一轮自学前 |
| [10-wmma-patterns.md](10-wmma-patterns.md) | 全部 WMMA 变体的发现、硬件可执行性、窗口/切换/正确性探针与图样导出 | 要给其他工具产出可静态分析的 knowledge 时 |
| [11-new-arch-workflow.md](11-new-arch-workflow.md) | 新架构完整使用流程：先验 → new_arch → pipeline（--dry / 上机）→ 自动生成 skill → 其他工程使用与上机挑选 | 拿到新芯片时先读 |
| [12-agent-runbook.md](12-agent-runbook.md) | 由 Agent 执行的自学：先验资料 → 理论推导（claims）→ 实测 → 逐条对账 → 打包；Agent 的自主范围与完成判据（执行手册见 [../AGENTS.md](../AGENTS.md)） | 让 Agent 跑自学、或写新架构的理论结论前 |

gfx1100 / RDNA3 的本机移植与验收状态见 [13-gfx1100-port.md](13-gfx1100-port.md)。

## 一句话架构

```
指令目录 ──► 受控实验族 ──► 探针 kernel ──► 上机 ATT ──► 逐条发射拍（raw）
                                                              │
         查询 / 分析 / 重排 ◄── 发射模型（规则 + 参数）◄── 拟合 ◄─┘
                 │                     ▲
                 └─ 偏差 ──► 新实验族 ─┘          （闭环：发现偏差 → 设计实验 → 写规则）
```

核心思想：**学一个模拟器，而不是学一张查找表。** 硬件行为由少量局部、可组合的规则决定，
几千个单因素小实验就能把规则测全；组合空间（10^12 级）交给模拟器 + 搜索。

## 原工程的历史规模（gfx1250 示例）

- 代码约 5400 行 Python（标准库），1 个 HIP 启动器。
- 约 210 个可用指令类（其中 129 个硬件可执行的 WMMA/SWMMAC 类，归为 13 个窗口组）、27 个实验族、
  约 1.4 万个用例；另有正确性探针（129 类 × 约 12 种依赖 × 4 种填充 × 18 个距离 × 3 套数据 × 2 种模式；
  已有数据用的是旧的 13 个距离）。
- 理论阶段：从编程手册、槽位图、已有 skill 推出 137 条结论，与实测对账；其中 17 条理论决定不了的写成 claim 测试上机判定（见 12）。
- 约 30 类规则；全部族逐条一致 93.3%、整例一致 86.6%（wmma 族 96.5%），留出的随机混合 82%。
- 导出的 WMMA 排布图样：`../selfstudy/results/wmma_patterns.{json,md}`（见 10）；其他指令逐类规则 `other_instructions.{json,md}`；两者与模型一起由 `skill.py` 打包为 `skills_out/skills/wmma-interleave-gfx1250/`（见 11）。
- 真实循环体：模型搜索的排布上机快 3.75%，并保证与原代码等价。

- [14：第一至第三批框架整改](14-framework-hardening.md)：正确性、验收与追溯、gfx1100 独立校准及未解决限制。
- [15：GFX11 手册复核与 WMMA 低命中率诊断](15-gfx1100-wmma-diagnosis.md)：发射/执行分离、SCHED_MODE 更正、误差与抖动分解、后续建模方向。
- [16：gfx1100 发射队列修复](16-gfx1100-issue-queue-fix.md)：共享服务、回压、循环相位、136 个新用例与修复前后对比。
- [17：WMMA 与 LDS 混合发射和等待](17-wmma-lds.md)，固定 12 条读、9 条 WMMA 的切点扫描、对照、实测结果和查询。
- [18：同次采集校验 WMMA 稳态、LDS 排序和 GEMM coreloop](18-clock-domains.md)，明确 ATT tick 和 shader 周期的区别。
- [19：跨硬件时间与排序校验](19-port-clock-check.md)，保留三类反例和移植检查表。
- [20：四 wave 资源、跨迭代循环和真实 GEMM 扫描](20-resource.md)
- [21：逐指令发射模型全量重测和独立检验](21-issue-validation.md)
