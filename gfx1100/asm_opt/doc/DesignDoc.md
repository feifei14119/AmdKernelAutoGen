# gfx1100 通用汇编优化框架

[架构边界](../../doc/architecture.md)规定各层职责。本文按一次候选从原始 ISA 到实测结果的过程说明实现。命令见 [README](../README.md)，验收方法见[实施与验收](ImplementationPlan.md)。

## 选择合适的入口

| 输入 | 实现 | 产物 |
|---|---|---|
| 已展开的直线片段、附加边与操作组 | [schedule](Schedule.md) | 经局部复核的排列、模型估计和搜索覆盖，无整核验证 |
| 单个汇编入口及可选本地插件 | [experiment](../experiment.py)、[search](../search.py)、[plugin](../plugin/__init__.py) | 独立 CLI 的 L1 组级或 L2 指令级实验，可显式构建、验证、配对和导出 |
| 独立 kernel 的离线排程 | [micro.offline](../micro/offline.py) | `optimize` 的保守候选归档，只自动提取明确的单基本块循环 |
| 通过准入的 Flat ISA 和真实执行路径 | [静态组合](../micro/static_portfolio.py)、[在线调度](../online.py) | 经证明的候选及按预算获得的真机证据，由调用方执行独立确认与交付 |

这些入口共用 ISA 分析与验证能力。独立 CLI 的 `tune` 和 `optimize` 都不会启动完整 Online 流程。以 [GEMM](../../kernel_gen/gemm/AGENTS.md) 为例，Algorithm、Design、HIP、ASM 先建立经核验的基准。isa_opt 随后绑定插件、目标和总预算，交由公共引擎搜索，最后验收并发布 Web 报告。该流程不要求另行生成 L1 优胜者。

## 1. 建立语义与物理身份

[前端](../frontend.py)展开支持的宏和常量，保留源码行、调用栈、标签和基本块边界。[ISA 解码](../isa.py)给出寄存器、请求类型、计数器、固定状态和调度模式。[分析器](../analysis.py)从真实指令建立 CFG、值依赖、活跃区间和等待信息。硬件依据见 [RDNA3 ISA](../../manual/rdna3-shader-instruction-set-architecture-feb-2023_0.pdf) 与[调度模式协议](../../doc/architecture.md#汇编调度模式与数据依赖)。

区分以下三种身份。

- **逻辑操作**由插件解释。一个操作可以对应非连续指令，不同路径可能多次执行同一静态位置。操作标签和宏名不能替代别名、同步或生命周期证明。
- **静态指令**以已展开父程序的零基 ID 标识。[语义交接](../semantic.py)核对入口、阶段、循环路径、分支目标与指令身份。移动后要区分原始 ID 和新位置。地址与寄存器版本由当前程序重新计算。
- **二进制位置**来自该次构建的指令编码和 PC。变长指令、分支重定位和新增等待都会改变映射。不能用源码行号乘四推算 PC，也不能用相同文本证明两次动态读取相同。

[ScheduleContract](../contract.py) 接收 `allowed`、`scopes`、`edges`、`groups` 和 `paths`。调用方给出真实权限、语义边、操作组和展开后的动态路径，负责核对启动条件。硬约束、软提示和可证明等价关系的表示见[搜索空间](SearchSpace.md)。CLI 插件的 `groups(program)` 要求完整连续覆盖，与 Flat 操作组的表示不同。

## 2. 生成和证明

`ScheduleContract.initial` 创建 [ProgramState](../contract.py)，保存具体程序、[Frame](../micro/coordinates.py) 和附加边。纯置换先验证基本块成员和读者所见的值版本，再检查隐式状态、请求次序、同步、循环与插件义务。`verify_permutation` 单独通过不能证明改写安全。

| 变换 | 额外检查 |
|---|---|
| 普通排列 | 在 [Domain](../micro/domain.py) 内扩展就绪指令，使用 [certify](../micro/proof.py) 和插件语义回放，重新解析生成的源码 |
| 跨等待、屏障或请求换序 | 逐路径检查在途请求、可见性和地址互斥，见[同步证明](../micro/README.md#可选的同步点移动) |
| 等待、寄存器或指令数量变动 | 从真实父状态重新推导活跃值、保护点、路径与作用域。只对已授权的特定变换应用相应证明，见 [Mode 2 旧源 WAR](CausalWAR.md) 与[见证选择](WitnessSubset.md) |
| 多层组合 | 保留每层父项及动作，按 [ReplaySpace](../micro/online_replay.py) 重建。投影必须保留原始身份及作用域。删除等待用专门的末层映射，不能当作普通投影继续派生 |

[组级窗口](../group/README.md)和[微调度动作](../micro/README.md)分别给出可证明域。提议可以失败。没有证明时保留原程序并记录拒绝原因。调整算法、物理布局或输入契约时，应重新建立算子基准。

## 3. 分配预算与测量

[OnlineSpace](../micro/online_space.py) 在冻结的约束中生成、组合和筛选动作。[策略配置](../online_policy.py)校验预算及确认策略。[调度器](../online.py)使用本批已完成的反馈分配轮次和配额。局部穷举、启发式保留和完整实测分别统计。Advisor 默认关闭，提议不带额外权限。

[Evaluator](../online.py) 是调用方传入的五个回调。按输入顺序 `build`，对实际二进制去重并 `validate`，用 `measure` 返回配对样本。`admissible` 检查工作点，`rate` 将同一个问题内越低越好的周期转成不同问题间可比的速率。调用方负责输入、数值、设备和计时 ABI。签名与[独立 CLI 的外部评测器](../harness.py)不同。

筛选只产生复测父项。[独立确认](../confirmation.py)先用 A/A 试测确定块数，再验证基线和入围项，采集两组独立面板。每组需通过稳定性和相对基线的胜出判定，带对照时还需满足相应对照条件。跨面板工作点可比后才将候选与基线一同按周期比较。工作流还要核验最终结果的准入条件。没有合格结果时应报告失败，不能从初筛补选。

## 4. 解释结果

| 量 | 定义 | 使用条件 |
| --- | --- | --- |
| `T_bound` | 调用方提供的条件时间下界 | 注明覆盖范围、单位、有效工作量和假设 |
| `T_schedule` | 某个具体排程在声明模型下的估计 | 只有局部预测时标出区域，禁止伪造整核预测 |
| `T_actual` | 该 CO 在指定 workload 上的无 profiler 计时 | 报告原始样本、轮数、重复次数、中位数与不确定性 |
| `T_best_observed` | 同一问题、设备与协议下经独立确认的最佳已测版本的代表时间 | 指向确认记录，禁止取历史最快的单轮样本 |

同一问题、同一单位时报告 `T_actual / T_bound` 及吞吐达成率 `T_bound / T_actual`。有可比排程模型时分别给出 `T_schedule − T_bound` 与 `T_actual − T_schedule`，仅作为差异线索。无法对齐时标为空并解释。整核 HIP event、ATT 单 wave 解码刻度、shader counter、sclk、mclk 和模型示例分开记录。若实测突破条件上界，先检查算量、单位、频率、缓存、资源共享、假设与文件配对。

[gpu_sim](../../gpu_sim/README.md) 提供执行模型，快速与详细模型使用不同近似。历史 ATT 微窗口只用于诊断。[ttrace_tools](../../ttrace_tools/README.md) 导入动态记录时需要与同一次构建的 PC 对齐，核对派发、完整 wave 和缺失事件。发射间隔包含先前阻塞，不等于可节省的时间。测量不支持模型时，保留反例并提交独立标定，不能为某个程序补偿分数。

历史组级实验、适用范围和模型误差分别见[验收记录](../VALIDATION.md)、[实施与验收](ImplementationPlan.md)和[分层评价](Fidelity.md)。
