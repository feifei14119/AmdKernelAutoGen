# 从算子定义到交付的执行流程

[架构图](architecture.md)说明公共层与算子层的边界。下图以 GEMM Online 冷启动为例，命令和默认值见[使用方法](usage.md)。

从 [workflow.py](../kernel_gen/gemm/workflow.py) 进入 [Online](../kernel_gen/gemm/workflow/online.py) 或 [Offline](../kernel_gen/gemm/workflow/offline.py)。两条路径共享[基准构建](../kernel_gen/gemm/workflow/baseline.py)和[包校验](../kernel_gen/gemm/workflow/bundle.py)。Online 在共享预算内执行预排布和真机搜索，Offline 从已验证源程序生成静态候选并模拟。详细边界见[工作流说明](../kernel_gen/gemm/doc/README.md)。

## 图 2　从数学定义到交付

```mermaid
flowchart TD
  A["用户约束与算法校验"] --> B["枚举 tile、wave、布局、搬运、预取与流水"]
  B --> C["检查资源约束并计算理论上限"]
  C --> D["从全局理论并列第一集合选择代表"]
  D --> E["生成临时 Flat，检查必要资源下界"]
  E --> F{"全部代表都有一致结构压力且允许重规划？"}
  F -->|是| G["本批候选中有界试探，改善时最多追加一个并列第一"]
  F -->|否| H["确定计划和流水，绑定输入与工具指纹"]
  G --> H
  H --> J["逐设计生成 HIP、ASM、Flat ASM"]
  J --> L{"三份真机正确性回执完整？"}
  L -->|否| X["记录失败，禁止发布新赢家"]
  L -->|是| M["Preschedule · Flat ASM → 预排布 ASM，见图 3"]
  M --> N["常规搜索与可选 ATT 反馈，见图 4"]
  N --> O["独立确认，检查 A/A、工作点与双时钟"]
  O --> P{"存在合格结果？"}
  P -->|否| X
  P -->|是| R["生成报告、推荐 ASM 与周期诊断"]
  R --> S["online verify 核验交付"]
```

- 设计可比较 A/B 预洗牌、寄存器与 LDS 占用、不同预取深度、wave 协作和同步代价。可用策略受输入约束及实现支持限制。4 wave 是下面示例的调用参数。
- [重规划](../kernel_gen/gemm/S1_design/scheduler/replan.py)发生在首次冻结前，保留原队列和总预算。当前追加路径过滤带 pre_shuffle 的备选，这一限制仅适用于追加路径。最终诊断不会改写已冻结计划。
- fresh 从头设计。optimize 接入指定且已验证的固定基准。resume 要求批次、指纹、选项和检查点匹配。详见[工作流与验收](usage.md)。

## 图 3　根据硬件模型预排布 Flat ASM

```mermaid
flowchart TD
  A["Flat 指令与插件语义"] --> B["寄存器、访存、等待、屏障及跨轮依赖"]
  B --> C["资源占用下界 ResMII"]
  B --> D["循环依赖下界 RecMII"]
  B --> E["最早与最晚发射窗口 ASAP / ALAP"]
  F["Design 目标 II 与服务日历"] --> G["建立就绪集合与资源预约状态"]
  C --> G
  D --> G
  E --> G
  G --> H["按关键路径、窗口余量和队列压力尝试不同顺序"]
  H --> I{"已形成完整循环？"}
  I -->|否| J["更新时钟、资源和依赖状态"]
  J --> G
  I -->|是| K["重建源码，证明依赖、同步与跨轮语义"]
  K --> L{"证明通过且机器码唯一？"}
  L -->|是| M["首轮独立实测并写入历史"]
  L -->|否| N["丢弃无效或重复候选"]
  M --> O["保留基线，继续共享预算内的普通搜索"]
  N --> O
```

II 表示稳态相邻迭代的启动间隔。ResMII 由每轮资源需求和服务能力决定，RecMII 由依赖环延迟及跨越的迭代数决定。两者取较大值得到必要下界，实际排布还受等待、控制和寄存器压力影响。循环包含多个 TileK 时须先统一计量尺度。

[独立预排布阶段](../kernel_gen/gemm/S4_preSchedule/README.md)使用[周期调度](../asm_opt/preschedule/periodic.py)和[首轮选择](../asm_opt/preschedule/warm_start.py)使用[在线配置](../kernel_gen/gemm/S5_isaOpt/config/online_joint.json)的预排布额度。当前每设计目标为 6 个，合法性、去重及预算可能减少实际数量。发射顺序由依赖和资源推导，没有固定的 WMMA、DS 或 VMEM 配比。

## 图 4　搜索、测量与 TTrace 反馈闭环

```mermaid
flowchart TD
  A["当前最佳已验证父项与历史"] --> B{"开启在线反馈且满足采集条件？"}
  B -->|是| C["采集 ATT / SQTT，核对二进制、PC 与指令映射"]
  C --> D{"证据与实测父项匹配？"}
  D -->|是| E["定位等待热点，沿依赖链生成单点与联合调整"]
  D -->|否| F["保留普通搜索"]
  B -->|否| F
  A --> F
  E --> G["合并合法提案，去重并按模型与探索配额筛选"]
  F --> G
  G --> H["编译、数值检查、配对测量与复测"]
  H --> I{"满足本轮晋升条件？"}
  I -->|是| J["更新最佳父项和反馈依据"]
  I -->|否| K["保留原父项，累计停滞证据"]
  J --> L{"预算耗尽或满足停止条件？"}
  K --> L
  L -->|否| A
  L -->|是| M["进入独立确认"]
  H -.-> N["CPU 并行预生成，绑定历史、预算与反馈摘要"]
  N -.-> G
```

- [反馈策略](../kernel_gen/gemm/S5_isaOpt/trace_policy.py)依据实测父项处理轨迹。已有有效证据可复用。控制变换后无法直接续接时，不从旧基线重复生成。热点权重用于同分比较，连续实测未晋升会缩减反馈配额。
- [预生成](../kernel_gen/gemm/S5_isaOpt/prefetch.py)与 GPU 测量重叠。需要新轨迹时先采集，摘要不匹配的预生成结果失效。每个入选变换仍需独立证明。
- 模型用于排序和预算分配。共享 SIMD 代理、未知覆盖、未收敛或无效数据不能触发基于模型余量的提前停止。ATT tick、模拟周期和独立实测分别记录。


## 阶段交接与失败处理

- S0_algorithm 确定数学语义。S1_design 冻结问题、硬件档案、候选和流水摘要。进入 S2_hip 和 S3_asm 后，逐候选验证 HIP、结构化 ASM 和 Flat ASM。任一必要校验缺失都不能发布。
- S4_preSchedule 在依赖和资源约束内对 Flat ASM 预排布，输出可复核的汇编。S5_isaOpt 默认采用 gpu_sim 排序和真机反馈。可选 ATT 只提供调序建议，不参与最终性能排名。
- Offline 与 Online 共享新基准的正确性要求。Offline 在验证后用模型比较合法排布，不执行 Online 的实测晋升。已有已验证包可单独回放。
- S6_bench 在冻结后独立对比 PyTorch 与最终 ASM。S7 的 bench 页展示整核时间及有效带宽，独立程序复制到 gemm/out 并纳入版本管理。
- S7_report 在独立确认和审计后发布。恢复中断任务必须匹配原批次指纹。对已发布的结果进行事后回归属于独立维护任务，不向正式流程输入历史候选。

| 要回答的问题 | 查看位置 |
|---|---|
| 哪些设计通过正确性检查 | `S5_isaOpt/out/online/<批号>/baseline/` |
| 候选如何生成、复测和晋升 | `S5_isaOpt/out/online/<批号>/search/round-*.json`、`summary.json` |
| 理论性能差距出现在哪一层 | `S5_isaOpt/out/hardware/intervals.json` · [计算方式](../kernel_gen/gemm/S5_isaOpt/intervals.py) |
| 最终交付与热点在哪里 | [Web 报告](../kernel_gen/gemm/S7_report/out/index.html) · [最终交付](../kernel_gen/gemm/S7_report/out/index.html#result) · [TTrace](../kernel_gen/gemm/S7_report/out/ttrace/ttrace.html) |

周期报告按 SCLK/TileK 对照 Design 目标、必要 ISA 工作量、构造排布、稳态估算与实测。每项独立解释，差值不能直接相加。缺证据的项目保留未知，模型偏差产生独立标定请求。当前消融尚未证明 ATT 能稳定提高峰值，流程图中的反馈箭头只表示数据流。
