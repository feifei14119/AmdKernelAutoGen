# GEMM 语义插件

## 与公共引擎的边界

插件将已验证的 ASM 操作和真实动态路径映射到 [ScheduleContract](../../../../asm_opt/contract.py)，提交允许移动的 ID、同步作用域、附加边、分组和循环路径。组的逻辑身份与当前物理位置分离，软保序可撤销。无别名、寄存器映射或缓冲代际证明必须与父状态匹配。硬约束不能因模型预测或单次实测放宽。

插件提供调用 [Evaluator](../../../../asm_opt/online.py) 所需的执行、数值和工作量适配。不同任务可以有不同 ABI。通用循环决定动作、预算和晋升，isa_opt 管理准入、独立验收和交付。新流水若超出能力，应报告无法证明的语义条件，不能按新候选 ID 增加搜索特例。

## 生产入口 · 语义契约 v1

### 输入与身份

[静态投影](../static_search.py)为[公共搜索](../../../../asm_opt/micro/static_portfolio.py)提供指令流、路径和工作组几何。[Online 绑定](../online_space.py)使用 `mapping_for(program, baseline, doc)` 读取同批冻结的 `gfx1100.semantic.v1` 文件，并由 `ScheduleContract.from_context` 交付范围、循环和分组。三份真机全量回执的要求见 [GEMM 完整流程](../../AGENTS.md#完整-online-peek-perf)。`--products-only` 是限定交接范围的实验选项，不能代替完整峰值验收。

每个已验证父项带有结构化源、Flat 源和 `<kernel_symbol>.semantic.json`。ASM 和 Flat 回执分别绑定源码、CO 及同一份语义文件。生产搜索按基准 Flat 的零基指令序号确定稳定 ID，宏与标签不会成为语义键。分支使用目标 ID。变体的 order 记录子位置到原指令 ID 的映射，S_CLAUSE、DEPCTR 和重命名另有插入点、删除点或替换证明。不能凭文本相似将不同父项的证明混用。

### 输出与校验

[公共契约](../../../../asm_opt/semantic.py) 记录架构、入口、Design 流水摘要、模式、数字区间、循环路径和每条指令的物理读写。基本块内标注读值来源，块外来源记空，由 CFG 分析处理。regions 和 steps 为左闭右开区间，loops.positions 按实际执行次序列出完整稳态周期，最后一项必须能回到首项。所有合法执行路径都应由生成端给出，不得按同名标签假定相同工作量。

[生成端](../../S3_asm/annotations.py) 接收操作标注和物理布局。旧双侧模板的专用布局检查保存在 ASM 的 legacy.py，仍在原有组调度阶段使用。合成生成器发射宏时同步登记 Design 事件、逻辑 TileK、操作数、片段和输出集合。展开后将事件对应到 ISA ID。命名和结构依赖留在生成端。外部生成器可以直接调用 contract，传入 Flat 程序、entry、design、steps、loops、operations 和 attributes，再用 mapping_for(program, baseline, doc) 检查。接入正式工作流仍须由生成端纳入真机批准和生成器摘要，不能直接信任外部 JSON 或 CO。

[插件](../mapping.py) 按实际矩阵分区核验每一相位和各尾部的逐单元累加次数及 K 次序。合成图按逻辑坐标跨物理周期重放片段与 copy 的寄存器生产、消费与覆盖，检查末次使用。等待和屏障仍保留独立的 ISA 依赖证明，不能由发射时的逻辑释放直接移除。物理地址表达式与 ISA 逐条比对，动态地址正确性还依赖生成端布局检查与真机全量验证。没有实现任意 ISA 的地址定理证明。

操作组只提供软保序提示，可不连续，按实际可调区间分别投影。不可移动的指令不会因软提示被解锁。每个相位入口、控制流、循环边界和尾部固定。可证明安全的访存换序和纯计算跨同步移动由公共证明器判定。每次换序重新验证读写版本和实际翻转的同步关系。未证明的变换拒绝。

[片段约束](../fragments.py)中的 `epoch_edges` 提供严格投影，`guarded_edges` 标记可独立重证的保护，`replay_epochs` 在候选实际位置逐对复核。核对冻结 IR 与语义文件中的 `fragment_pools`，检查侧、容量、顺序和物理寄存器版本。共享槽在不同迭代可以属于不同逻辑片段。地址互斥另见 [LDS 证明](LdsAlias.md)。

[分代变换](../generations.py)仅允许用完整 CFG 证明代替显式标记的 VA 排空与纯向量之间的保守边。核对实际寄存器改写、作用域、请求和控制次序。普通排列固定 DEPCTR，跨完整排空延后寄存器运算须由专门的释放证明覆盖。变换与重放均需重新核对 [Mode 2](../../../../doc/architecture.md#汇编调度模式与数据依赖)，不能按宏名、几何或片段名授予例外。

### 测量能力

[在线 worker](../core_worker.py) 的 `clock_abi` 要求 48 个 TG，每个 128 个线程，FP16 RCR、无 padding、至少两个 TileK，且 `K × 225 < 2²⁴`。输出为 FP32。该限制只约束本计时后端。按实际 TileK 和冻结的数字边界插桩。入口有可替换的比较与条件分支，计时保留 SGPR 不得冲突，结束点之后不能再有有效 WMMA。逐 PC 核对计时窗与原程序的机器码。超出支持范围时明确拒绝。

[回归 host](../host.cpp) 的 batch 模式复用基准 CPU 参考，按九参 ABI 覆盖不同退出位置、跨轮、额外 K、多 TG 和 padding，两种输入均与基准逐字节比较。[计时 host](../measure_core.cpp) 独立核对原版和计时版。各输入槽保留自己的启动参数，采样前清空输出为 NaN，逐次核对整个 C 后再复用槽，失败时记录槽号并停止。计时覆盖所有 lane、SIMD 和 WGP。[双时钟协议](../../S5_isaOpt/measure_core.md)区分在线窗口保护与独立复核。只有公共确认器能对超窗的完整配对组重测。

[变形与负例测试](../../S3_asm/test/test_products.py) 覆盖宏和标签重命名、Flat 展开、独立累加器换序、错误绑定、版本和输出覆盖。新增几何或发射方式时先检查契约通用性，不得追加具体指令序列的例外。

### 计算指令与导入边界

计算指令由冻结流水的 `instruction` 给出，必须属于 [ISA 表](../../../../asm_opt/isa.py) 支持的 wave32 矩阵族。生成和映射分别核对实际 ISA 与该字段，尾轮重排沿用已验证的指令类型和逻辑输出。FP16 和 BF16 的寄存器契约可分别验证。正式数值生成和测量仍受 FP16 RCR 基准准入条件限制。

所有流水的 `mapping_for` 和插件入口都要求显式语义文件。缺失时终止，不能从待优化的程序自行补证。历史模板在 ASM 生成阶段通过 `asm.annotations.export` 导出，带回执的交接包须整体重建。

## 历史模板接口

下述 B0–B4 记录供旧工作区和固定模板生成阶段参考。生产 Online 和 Offline 以本节的语义契约为准。

[总设计](../../../../asm_opt/doc/DesignDoc.md) · [ASM 组调度工作流](../../S3_asm/doc/DesignDoc.md) · [验收记录](../../S3_asm/VALIDATION.md)

### 输入与隔离

`asm_opt_plugin/plugin.py` 实现 asm_opt 的 Plugin API v1。上下文要求显式的 plan、candidate，可指定同摘要目录下的 baseline。入口只读既有文件。新 host 在实验目录编译，使用 C++ include 复用基准的元数据检查、初始化、参考计算和启动代码。优化不调用旧的 Python 验证或构建入口。所有 Python 命令禁写 .pyc。

B0 用 contract.validate_plan、load_candidate 与 build_pipeline 核对 plan v3、gfx1100 wave32、macro-bound-v2、profile、语义摘要、候选队列、启动契约及流水全文。首项使用同名 .pipeline.json，其他项使用 .ID.pipeline.json。读取 S3_asm/report/计划摘要/候选ID 下的 HIP、verify、flat、bench、ttrace、gap、impl.md、verified.co、flat.co。复算 gap，核对 CO 摘要。历史 ATT 目录存在时要求能解码并匹配精确 CO。缺少该目录记 MISSING。历史数据只作背景。

历史模板覆盖 FP16 rcr、FP32 C、full_tiles、96×96、4 wave、N-fast、xor16、每轮一块、双片段的这组汇编宏。BK32 对应一、二、四槽，BK16 对应三槽。依赖本族的 SGPR 约定、宏名称、片段和地址公式。未经验证的其他代码形态需要新的映射和测试。离线阶段不证明重新汇编的字节身份，实机阶段强制重新构建与 verified.co 逐字节一致。

### B1　评测器

- `host.cpp` 接收两个明确的 CO。分别读取字节、校验 COMGR 和入口、计算 SHA-256，用这些字节加载模块。记录设备索引、名称、架构、驱动与运行时版本和编译资源。Python 检查 host 未被替换，验证加载摘要、静态 LDS、线程、实际寄存器、spill 与冻结记录一致。
- 参数为 A、B、C、M、N、K、lda、ldb、ldc。每组测试经 contract.launch 校验整块、向量对齐、32 位偏移和 grid。M/N 按 96 分块。原生之外覆盖单 TG、多 TG、奇偶块、K=BK、展开周期所有退出位置及跨轮复用，padding 包含 (8,16,7)。固定 M/N 的四个 K 点以展开周期为步长的整数倍，覆盖短 K、原生及两种更长 K。
- 每个 case 对两个输入种子偏移 0、37 比较基准与候选整个 C 缓冲区的字节，独立调用原基准全量 CPU 参考与 padding 检查。逐位校验要求每个候选的累加顺序不变。成功记录由 CO 摘要和完整问题共同索引。换 LD、形状或 CO 后失效。
- 配对计时在单进程、相同缓冲区上预热两个模块，按固定随机种子交替 AB/BA。计时使用 HIP event，ATT 另起进程采样第三次 launch。构建和采样分别记录命令、输入行、返回码与日志。实际排序与置信政策见 ASM 组调度文档。

### B2、B3　依赖、映射和路径证明

[旧宏映射](../../S3_asm/legacy.py) 从 asm_opt 展开后的宏调用栈和静态 ID 恢复 step 实例。所有 ISA 分到唯一的组，包含 setup、prologue、coreloop、epilogue、地址或分支、wait 和 barrier。节点名使用 (操作、相对 q、sub)。物理读 A、B 各六条 ds_load_b128，使用连续 24 个 VGPR。计算组按 3×3 的输出编号复核九个 WMMA 的两个输入、八寄存器的 ACC 读写和 EXEC。检查 72 个 ACC 清零和写回位置。

`semantics.py` 从 prologue 入口回放受支持的标量条件和循环，记录每个逻辑事件实际执行的静态 ID。原生和短路径均执行验证，覆盖到展开周期加预取深度再加一块。三槽中 wave 0/1 每侧搬两包，wave 2/3 搬一包，分别回放并要求 barrier 序列一致。旧版按真实分支省略超界事件。新版按 [ASM 尾轮控制](../../S3_asm/AGENTS.md#整块流水的尾轮控制) 只保留一份展开周期。每个 step 后直接判断是否进入末块，最后一步按 left > 1 回跳。全部 T−1 次推进都在 coreloop 中执行，退出位置决定末块的 LDS 槽和片段组。兼容回放含独立余数段的历史汇编，余数段不参与 ASM 组调度/isa_opt 重排。回放至少覆盖三个展开周期和原生块数。

对 T 个逻辑块、预取距离 P、发布距离 W，每侧发出 T+P−1 块读取和 T+W−1 块写入。按发射序号分配 copy 和 LDS 槽，物理地址使用 min(序号, T−1) 再做 stagger 回绕。未发布的 P−W 块 copy 只能是已完成的冗余重读。所有多余发布都要检查旧槽已释放。最终恰好消费 T 块，检查末块片段、WMMA 操作数、VM/LDS 排空和输出覆盖。

| 对象 | 对应关系 |
| --- | --- |
| 逻辑与物理 K | q 从 0 开始，物理块为 (q + tg_id × stagger) % tiles，元素起点再乘 BK。控制流与初始位置无关，静态取 TG 1 覆盖回绕。采样 wave 文件名不能推出 TG |
| copy | tile % copy_slots，核对 VMEM 目的、包号、VM wait 后的对应 LDS 写源，禁止覆盖活跃 copy |
| LDS | tile % lds_slots，核对槽基址、A/B 地址寄存器、读写立即数、发布前 drain 及重写前的全组释放 |
| fragment | (tile × (BK/16) + sub) % 2。A/B 均参与检查，旧值读完后才能覆盖。每个输出按逻辑 K、sub 单调累加 |
| 等待 | VM 部分等待依真实波次交易数和相同类型请求顺序回放。LGKM 发布需完整等待。单槽释放与发布分开，多槽允许操作数就绪与发布共用一次等待 |

mapping.json 提供静态角色，paths.json 提供动态事件到多条 ISA 的绑定。完整依赖保留在原始流水中。组内物理 RAW/WAR/WAW、控制、异步与插件语义边见 analysis.json。窗口只影响优先级。地址初始化、lane 公式和不移动的控制路径继承冻结基准，静态回放没有模拟每个 lane 的全部算术，额外依靠二进制比对和实机全量数值回归。

### B4　ATT

`diagnostics.py` 以 code.json 的解码行号和 PC 定位静态 ID，并使用所选 code object ID 关联实际保存的 .out，再对照 CO 摘要。相同入口的两个模块不能靠名称区分。过滤空或拼接不完整的 wave。逐 wave 核对搬运、计算和输出事件多重集与回放路径一致，核对 step 周期、动态 q、K 次序、每轮 9 或 18 次 WMMA、末块无跨块预读。最后一个不完整周期中的 step 仍计入逻辑迭代。epilogue 的末块 LDS 读和 WMMA 归入 q=T−1，C 写回单列。原始事件含静态 ID、发射、stall、duration。

该历史验收的 20 个 TileK 使用 q=4…14 的 11 个窗口。发射取 time + stall。interval 为相邻首 WMMA 的发射差。lgkm、vm 在 step 边界内统计，anchor_lgkm、anchor_vm 在首条 WMMA 到下一锚点的半开区间统计。entry_wait 为 step 入口等待。next_read_minus_last_wmma 为本轮发出的下轮第一条读减本轮末条 WMMA，允许负值。汇总使用所有完整 wave 窗口的中位数。窗口相关，不能用作独立计时样本。缺少新 trace 时保留计时、标为未完成并返回失败。禁止把 ATT 刻度换算成整卡微秒收益。

### P8 · 完整展开路径

GEMM 语义插件在正式 ASM 组调度程序上调用 path，使用足够长的合法 K 覆盖序言、稳态和尾部。取第二个完整展开周期，要求第三个周期的动态静态 ID 序列一致。记录的是 ASM 组调度位置序列，候选在同一位置替换为新的指令 ID。所有迭代入口和控制位置冻结。三槽的两类 wave 分开模拟，其余场景使用共同路径。合法性仍逐条对照 ASM，按所有受支持的 K 路径检查发布、读取、覆盖和累加顺序。

domain 暴露 allowed、sync_scopes、loops、operation_groups。operation_groups 给数据操作声明可放宽的顺序，允许外部操作穿插。合法性依赖 constraints 和 check，关闭操作组提示不能关闭语义验证。通用 asm_opt 负责建立依赖空间、生成动作、去重与剪枝。过去的物理窗口比对、预取特例和固定切点只在 S5_isaOpt/test/historical.py 回放。见[通用搜索空间说明](../../../../asm_opt/doc/SearchSpace.md)。

旧模板动态集成测试需要对应计划、ASM 工作区和验收材料。GEMM_TEST_ASM 指向该计划文件。独立 Online 基准包按 [ISA 回归测试](../../S5_isaOpt/doc/DesignDoc.md#回归测试) 验证。

```bash
GEMM_TEST_ASM="$plan" PYTHONPATH=../..:.:S1_design python3 -B -m unittest S5_isaOpt.test.test_dynamic
```

### ASM 已分段的 C0

对两个 sub-K 的实现，允许 ASM 将首个 frag0 的九个 WMMA 按连续编号分为前缀和后缀。每个 step 单独建立偏移，第二段必须刚好补满九项。按真实的输出编号恢复 A 行、B 列和累加器。两段都用原始 acc 节点和首片段。单片段、其他 sub-K、第三段以及不完整的互补区间均拒绝。动态路径按每九条复核目的寄存器元组唯一性、片段、K 和总覆盖，常规及末轮路径都必须完整。ASM 组调度的 ATT 对照逐条核对 sub-K。ASM 组调度保持这两个区间原位，isa_opt 的首次使用查询收集完整九条，忽略另一条互斥尾路径。ISA 调度仍受原有的基本块、等待和同步限制。该功能不改变 Design 的宏观代价或向旧包补写动作。

### Design 周期时间目标

在线 Space 在语义映射验证后，以 `timing_for` 生成可选 `space.timing`。它只给出调度偏好，不能用于证明合法性、性能或排除候选。缺失周期证据、未覆盖完整 round 或没有可对应事件时返回 None。无事件的物理指令不分配窗口。

- `target_ii` 和 `resources` 按每个 step 的 SCLK 归一化，`period` 为实际展开的 step 数。资源名保持 Design 标签，通用层无需解释其语义。
- `windows` 按原始物理指令 ID 索引。从展开循环起点算起，earliest / preferred / latest 对应逻辑事件起始时刻。相同 event 的多条指令共享一个 span。压缩的重复周期按平移恢复，保留预取的未来版本号。
- `confidence=calendar` 表示联合资源时间表与窗口一致。缺失或冲突时使用 `bound` 与窗口中点。两者均为模型估计。
- `edges` 保留虚拟事件。若目标事件位于后续循环，则目标时间需加上 distance × period × target_ii，再与源时间加 lag 比较。不可将此信息替代语义验证与依赖证明。
