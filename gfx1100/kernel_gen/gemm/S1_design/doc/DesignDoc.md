# gfx1100 GEMM 离线设计 · 按理论上界选择流水

## 进入 Design 前

从 GEMM 根运行 `python3 -B workflow.py algorithm`。阅读 [直接实现与分块实现](../../S0_algorithm/gemm.py)。在默认示例中，输出列块之间共享 A，但各自的部分和独立。数学上只有同一输出的 K 更新链串行依赖。输入可以提前读取，物理槽复用、跨波同步、等待指令由后续阶段确定。先从这些关系提出流水，再对照实现支持范围，不能从历史胜者反推算法。

[算法交接](../algorithm_input.py) 在搜索前运行示例自检，按实际 dtype 实例化符号定义。固定形状和峰值反推都用同一套 LD、输出类型、逻辑流量和运算量定义。每个候选分别检查问题、LD、网格、K 覆盖、有效运算量与最低逻辑字节。新 plan v3 增加 algorithm 和 automatic.algorithm_sha256，随整个 plan 一起冻结。旧计划缺失这两项时保留原有读取逻辑。数学定义或源码变化时需重新生成新计划。示例不替代 IR 依赖验证、数值误差分析或真机核验。

## 1. 目标与阶段边界

目标为 wave32 的 C = A × B（α=1，β=0）。Design 选择具有高理论吞吐上界的宏观结构，并说明上界受什么约束、还需要验证什么。只用 Python 3.10+ 标准库、本地字典和快照。禁止在设计路径自动采集、下载或调用 ROCm。上界以当前快照、数据流量与宏观假设为条件，不承诺硬件可达、实测名次或全局最优。

|阶段|工作|
|---|---|
|独立标定|在目标 GPU 采集持续带宽、完成延迟、累加复用、同步、容量及共享关系。维护 hw_profile/rx7900xtx.json 或指定快照。|
|[Algorithm](../../S0_algorithm/README.md)|用标量参考、可分块 Python 演示和手算校验说明算子。给出索引空间、归约及复用关系、数据类型、数学工作量。|
|Design|确定 tile、wave、路径、槽位、预取、跨轮依赖、等待对象、同步与写回。核对真实工作量，计算资源与依赖下界，比较情景，冻结宏观语义和一份合法参考程序。|
|HIP 与初始 ASM|按相同候选、九参数 ABI、地址和依赖实现，核对同步和数值。ASM 建立实测基线。|
|后续单独调优|基线阶段止于差异报告。用户另行要求时，结合 hw_prob/gpu_sim_prob、benchmark 和 ATT 研究指令穿插、waitcnt、寄存器编号和队列策略。|

### 最小判例

A 是下一块的 VMEM 读，B 是本块的 LDS 读，C 消费 B。若 A 可从起点启动且只要求在汇合前完成，独立资源允许完全重叠，则 T = max(tA, tB+tC)。取 500、200、400 sclk，关键路径 B → C，T=600，A 余量 100。A 需要先等 B 释放槽时，T=200+max(500,400)=700，原 600 目标缺 100。共享资源至少需要 650 时，第一个例子的下界升至 650。等号意味着没有余量。隐藏 A 只说明 A 对这个目标不构成额外瓶颈。nA、nB、nC 用于计量，不枚举插入点。

**阅读路线**　[快速运行](#6-使用预算与交接) · [离线反馈](#硬件参数需求与离线反馈) · [硬件标定](#硬件快照与校准) · [输出契约](#plan-与报告) · [多候选验证](#8-代表候选与验证队列)

从 Design 目录执行 `python3 -B gemm_design.py --mode peek-perf` 即可搜索。只要了解输入缺口时加 `--check-profile`。首次阅读报告先确认 `profile_check` 的覆盖范围，再看上界、依赖链和候选前沿。

## 2. 结构、依赖和语义

每个 TG 计算 BM×BN。q 为逻辑 TileK，物理编号为 (q+tg_id×stagger) mod tiles。S=BK/sub_k。WMMA 的 sub_k=16，FP32 FMA 为 1。每个 sub-K 一个计算节点，count=repeat_m×repeat_n，各输出保持 K 顺序。变更输入或释放条件才需要不同节点。同一宏观结构的任意合法参考拓扑序只有一个候选。

自动结构的 A/B 可独立直读或经 LDS。直读按 wave 把片段送入 VGPR。经 LDS 的侧按 TG 轮转 16 B 包，使用 xor16 布局。copy=q mod copies，lds=q mod slots，frag=(q×S+sub) mod sets。预取 d 块、提前 w 块写入、提前 h 个 sub-K 读取。d、w、h 与物理槽数单独选择。单槽发布前需释放，多槽可合并读完和发布同步。等待与屏障必须覆盖真实生产者，after_issue 表示旧片段已被消费即可覆写。发射和数据就绪分别建模。保留跨 wave 的可见性、末消费者和全排空语义。计算不会因输出编号相邻而产生额外 RAW。

按周期坐标解析生产者。一个节点 ID 为 [tag, q, sub]，周期长度 U 个 TileK，查找 (tag,q mod U,sub) 对应的生产者偏移 p，边距离为 (p−q)/U。当展开后的各份步骤、依赖和成本相同，仅 TileK 坐标平移时，按一个 TileK 分析并换算到 U 个 TileK 的整轮。异构展开按完整周期分析。参考程序通过负 q 装填、周期核心和排空生成，裁去越界事件与引用，写回依赖最后一个有效 sub-K 的全部结果。独立验证器检查地址角色、槽所有者、VMEM/DS 完成前缀、发布/释放、累加覆盖和唯一写回。长 K 对代表周期和真实尾数做符号检查，另保留周期槽检查。

## 3. 上界模型

所有约束使用 GFX 周期。时间下界越小，同样算量的吞吐上界越高。单轮有效吞吐使用有效 M/N、活跃 WGP、有效 K 与 GFX 时钟换算。报告另列 DRAM 的 MEM 周期。区分延迟和持续服务，不能把一次等待延迟乘以请求数当作通道占用。

1. ResMII 对每种资源累加需求，再取最大值。计算按 wave 数对应的持续周期，缺项按 SIMD slot 外推。LDS 读写共享通道。GL1、GL2、MALL、DRAM 分别按快照带宽、流量和选定缓存情景计量。共享发射按指令工作量计，计算持续周期不再与每笔搬运耗时串行相加。屏障按快照计必要同步。独立通道允许充分重叠。
2. RecMII 是周期图中最大 Σlag/Σdistance。包含 copy 复用、LDS 发布与释放、片段覆写、累加器及跨轮预取。约束 x[v] ≥ x[u]+lag−distance×II。周期原点限定本周期操作的启动和必要发射跨度，允许完成跨周期。零距离环拒绝。用差分约束求解可行 II、最早和最晚开始、紧约束与关键路径。最早/最晚是单项极值，不能任取组合。
3. 在 max(ResMII,RecMII) 检查宏观窗口容量。对于可以任意拆分的工作，在释放时间至截止时间内按最早截止优先检查资源容量。必要时增大 II。该放松只检查各资源必要条件，不能证明所有资源存在同时可达的 ISA 排程。窗口给出参考目标、余量和缺口，缺口不跨节点累加。上界效率定义为 ResMII / II。
4. 固定形状默认先比较主循环吞吐，指定 `--objective kernel` 时按有限 K 的整核性能排序。峰值任务保留主循环稳态首档，再比较单位有效工作量的整核设备周期。

## 4. 结构搜索与交付

### 独立 Pipeline 合成

用户明确只探索设计时，使用 Design 目录下的入口。下面第一条生成一份完整的独立计划，第二条扩大预算用于敏感性对照。每次新建目录，避免覆盖已有硬件交付。

```bash
mkdir -p out
out=$(mktemp -d out/synthesis-XXXXXXXX)
python3 -B gemm_design.py --mode peek-perf --portfolio --synthesize \
    --json "$out/plan.json" --report "$out/plan.md"
python3 -B gemm_design.py --mode peek-perf --portfolio --synthesize 12 --evaluations 2000 \
    --json "$out/wider.json" --report "$out/wider.md"
```

**边界。** 当前自动细分面向 FP16 WMMA。直读允许 A/B 分别选择片段深度。单槽及无预取都可使用分区和未分区表示。其他数据类型不计入已覆盖的合成方案。只做 Design 时默认按上述命令执行。完整流程的 FP16 峰值默认在创建新计划时补齐 `--portfolio --synthesize --materialize-seeds`，三个入口共用 [参数解析](../../S1_design/fresh_design.py)。明确的其他选择模式、已有计划和续跑选项不作扩展。合成 plan 保持归档、提取和流水视图格式，`validation_order` 在该模式中用于列出待审查的代表。可用 [独立验证入口](../../S3_asm/AGENTS.md#合成代表的独立真机验证) 从代表中提取带 rings 的整块 FP16 RCR 方案。HIP 与 ASM 共用 [物理轮转规则](../../S3_asm/doc/DesignDoc.md#合成流水实现)。不支持的分组必须明确拒绝，不能替换成相近形状的模板。完整流程默认交接全部代表，显式用 --products-only 替换 --materialize-seeds 时只交接合成代表，按 [语义契约](../../asm_opt_plugin/doc/DesignDoc.md) 进入 ISA 搜索。

**几何空间。** 峰值合成配合 `--portfolio` 时读取 [exploration.json](../search_space/exploration.json)，四种数据路径、wave 总数、TileK、片段最大深度、预取距离、LDS 槽、展开数均可单独限制。默认 4 wave，按所有整因子分解 wave 网格。M/N 重复数取通用字典。联合搜索可追加 `--waves-per-tg 4 8 12`，强制按槽数分层可追加 `--coverage waves_per_tg lds_buffers`。使用 `--search-space FILE` 可以完全替换几何字典。输入中显式的 wave_grid、布局与过滤条件继续生效。

**流水参数探测预算。** 内置 FP16 探索字典保留基础网格。其 BK、每轮 TileK 数、错峰、VGPR 深度、LDS 槽数和全局预取距离属于搜索预算。默认 `--pipeline-probes 1` 在每个 wave 数上给每个轴最多一层额外机会，`0` 关闭，增大 N 可探测更远的邻居。每层只改变一个目标轴并用相容的参数配对，避免六轴做完全笛卡尔积。显式给出的轴保持原约束，`--tile-k 80 --tiles-per-round 3 --stagger 1` 也可直接搜索。自定义字典继续按原表执行。

每层按所选缓存层的追逐延迟除以该 wave 数的计算节拍向上取整，估算单输出单元的延迟覆盖跨度。没有对应 TG 节拍时按单 wave 节拍和 SIMD 轮数估计。BK 逐指令 K 宽扩展，展开数和预取受跨度与有限 K 约束，错峰按缓存行与面板行宽的公共周期生成。片段和 copy 槽先按 VGPR 必需量估算，LDS 先检查最小单侧面板。以上启发式只分配额外探测机会。实际几何仍经分侧资源、粒度、等待和生命周期验证。缺少必要参数时保留基础字典，由原有快照审计报告缺口。

使用 `--list-strategies` 核对展开项，计划在 `constraints.pipeline_probes` 保存层数，在 `strategy_dictionary` 冻结独立范围。新增槽位可能增加最低分组覆盖预算。合成队列先保留路径与槽位的基础覆盖，在剩余预算内按组轮流加入各独立范围的可行父项，防止模型未区分的错峰值在初筛中消失。同一吞吐前沿点的不同 LDS 数据路径分别保留代表，路径内再按构造稳定性和局部需求选取。结构初筛、精确评估和实现队列要分开核对，新增范围不保证入队。Product 的 A、B 侧分别选择 LDS 槽、copy 槽、全局预取距离、片段深度及读取提前量，字典数字约束两侧最大值。两个 LDS 操作数仍共享父项的写入提前量，且零预取时必须同时关闭全局预取。

**合成轴。** [synthesis.json](../search_space/synthesis.json) 可复制后通过 `--synthesis-space FILE` 替换。各轴是允许值列表，空列表、重复值、未知字段和非法宽度会报错。每次父项提案流最多取 `--synthesize N` 个逻辑结构，再展开物理分配，省略 N 时为 6。

|轴|含义|
|---|---|
|allocations|dedicated 为每片独占，streamed 允许同侧分时使用物理槽。仅限制派生，未分组原始项仍保留。|
|pivots|A 或 B 优先，决定行列方向或同度数顶点的优先级。|
|orders|release 每次选剩余度数最小的片段，stripe 逐行或逐列，diagonal 在另一维循环移位。|
|widths|每个计算组最多覆盖多少输出单元。full 允许一整行或列，正整数允许细分到单个输出。|
|depths|seed 继承父深度，alternate 交错收缩，front 仅首片保留原深度，minimal 全部收缩到一套。两侧独立组合。|
|leads|seed 使用种子距离，earliest 使用片段深度允许的最大距离，stagger 让直读片段交错提前。LDS 同侧共用发布时刻。|
|rings|seed 保留物理环，compact 收缩到合法最小槽数，near 让加载与写入选同一目标 TileK。每侧可单独选择。|
|phases|repeat 重复同一分区，rotate 在同一轮的不同 TileK 切换分区，并按跨块实际输出交集重建依赖。|

**从输出反推依赖。** 每个 sub-K 的输出 `i*N+j` 是二分图中连接 Aᵢ 与 Bⱼ 的边。每条边只分配给一个计算组。对每组分别等待所需的直接读取或 LDS 读取，按实际输出集合与上一个 sub-K 的分区求交集建立累加 RAW。最后消费某片段的组发出 release。在连续 sub-K 序号 t、提前量 H、深度 F 下，该位置可发出目标 t+H 的读取，必须等到 t+H−F 的所有使用组均已发射。H 可以小于 F，故不能直接把当前位置的最后一组当成完整 WAR 集合。整轮末尾到下一轮首部按有符号 q 坐标回卷。调度器生成可核查的参考顺序，评分依据周期依赖和共享资源窗口，不枚举 ISA 排列。

**所有权。** 各 LDS 侧的物理环 `[side,L,C,D,W]` 分别表示 LDS 槽、copy 槽、整块加载距离与写入距离，要求 1 ≤ W < L、W ≤ D、C ≥ max(1,D−W)。C=D−W 时必须先写后装。q+D 的复制槽在 q+D−C 写出且等待完成后才能重用。每个发布点依赖新块写入和旧块全部读取，多 wave 再加组屏障。两侧提前量相等时可共用发布，否则分开。LDS 按侧连续分配，容量为每侧单块字节数乘各自槽数之和。copy VGPR 也按侧求和。全局槽、加载距离和片段套数表示对应物理最大值。read_lead 为两侧最大提前量截断到单个 TileK 的 sub-K 数。直读的实际提前距离保留在 leads 内，允许超过一块。分区、实际提前量、环和依赖进入冻结结构及摘要。

**评分。** 合成搜索把 `war_release=last_issue` 写入冻结 profile，同批普通候选也使用相同口径。设一组计算有 n 条指令，持续发射间隔 g，单次 TG 发射需要 s 个槽。整组仍计 n×g 的计算资源占用。仅 after_issue 边采用 min(n×g, (n−1)×g+s) 的乐观源读取下界。RAW、完整等待和独立的共享通道约束继续生效。这个下界不能证明实际 VGPR 何时释放，尤其不能用于删减 Mode 2 等待。历史快照未设置此标记时保持原重放口径。搬运压力通过重新求解免计算成本的同一周期图得到，计算资源、发射成本、源读取和累加延时一并清零，保留搬运、同步和槽依赖。只对同等有效吞吐比较该指标。计算占比 100% 只表示按快照内持续发射模型未发现额外暴露周期，仍需另算相对硬件理论峰值的比例。

**分层与剪裁。** 先保留请求分组和路径机制的种子。按 K、套数、展开数、方形或矩形留出代表，补入算术复用率高的几何。父结构因统一槽数超资源时，若按允许的物理分配计算的存储下界还可行，允许仅供派生，子结构仍须独立通过精确分配与生命周期检查。合成轴按混合进制交错枚举，规范化相同物理结构，分 wave、路径、环、提前量、阶段和深度轮转。默认尽量保留一半评估次数给派生，余量回填，受必须覆盖的分组约束。普通与派生共享 `--evaluations`，不提前按效率停止。若预算不足以覆盖强制组则明确报错。最终每个 wave 数、路径、原始或合成、方形或矩形、统一或混合深度取一个最高排名代表。其余合法结果进入归档。

**检查点。** `automatic.coverage.synthesis_paths` 给出已评分的路径和深度分布。核对 `derived = derived_rejected + derived_pool + derived_deferred`（缺省计数按 0）及 `derived_legal ≤ derived_pool`。暂缓只含已经生成并通过初筛的组合。种子截断、每种子派生限额和未实现的结构都在其外，不能据此宣称穷举。独立验证器从实际 acc_indices 重建各相位分区、末用、等待、跨轮 RAW/WAR、发布和环所有权，再进行有限 K 与周期检查。重放时对照归档、计划与流水摘要。短 K、非整轮尾部、不同布局和删边变异测试见 [test_synthesis.py](../test/test_synthesis.py)，预算与覆盖见 [test_synthesis_budget.py](../test/test_synthesis_budget.py)。

### 合成搜索的回归观察

在当前 RX 7900 XTX 快照下，使用上文两条命令做 CPU 对照。下表是开发时的观测值，供检查是否又出现整类遗漏。任何具体几何、候选 ID 和数值都不作为搜索规则或回归强制胜者。

|预算与每种子上限|合法 / 合成 / 代表|最高有效吞吐上界|同吞吐最低搬运压力|首选 TG tile 与展开|估计 VGPR / LDS|
|---|---|---|---|---|---|
|1000 / 6|1000 / 500 / 24|114.819 TFLOP/s|68.73%|96×128×64，2 块|256 / 56 KiB|
|2000 / 12|2000 / 1000 / 24|114.819 TFLOP/s|68.73%|96×128×32，1 块|250 / 42 KiB|

默认 500 个合成方案中，直读、A、B、AB 各 125 个，均覆盖 TileK 16、32、48、64。共有 63 个非对称环、113 个片段提前量不等、34 个跨块换组的方案，三类可重叠。增加预算后首选使用混合深度，保留 6 个 VGPR 余量。两批的 K 分别为 2560、640，二者都执行 20 轮 coreloop。这里只比较稳态模型，同吞吐不代表同等真机表现，也不能据此认定全空间最优。

### 常规搜索与冻结

使用 [结构字典](../search_space/default.json) 生成几何、路径、copy/LDS/fragment 槽和预取距离。先检查线程、VGPR、LDS、驻留与用户过滤。按族分配初始预算，以瓶颈和覆盖余量反馈选择同域邻居，调整结构参数。每个结构一次宏观评估，所有情景用同一语义重新估价。达到效率、连续无改善、预算、邻域耗尽或轮数上限时结束。启发式未选中与严格淘汰分开统计。AI 仅保留结构建议接口，不能绕过字典、预算或验证。

固定形状默认比较稳态，可显式切换为整核。peek-perf 优先稳态。峰值以 6×8 TG 反推形状，K=20×BK×每轮 TileK 数。默认灵敏度情景为当前层延迟 ×0.9、×1.1，仅为假设。--scenarios FILE 覆盖快照 sensitivity_scenarios，空对象只评估原快照。支持 cache、latency、带宽倍数、barrier_cycles、lds_completion_cycles、lds_stream_GBs。记录场景排名、最大相对损失、场景和资源非支配集、同分组、近似并列和隐藏余量。所有评估通过的自动结构均可提取。后续优先验证同分但余量不同、场景翻转或资源权衡显著的方案。

冻结 plan v3。semantic_sha256 标识与参考排列无关的宏观约束。ir_sha256 和 schedule_sha256 用于核对参考文件完整性。参考顺序用于实现和可视化，允许在满足所有依赖、同步、槽位、地址和累加条件下穿插。改变结构须生成新候选。

## 5. 模型实现和读数

### 5.1 数据来源和计算假设

[gemm_ops.py](../gemm_ops.py) 提供指令数、发射工作量、延迟和各通道服务需求。[gemm_memory.py](../gemm_memory.py) 估计布局、cache line、工作集、TG 错位及缓存层级复用。当前假设一次普通请求占一拍发射机会，每个数学操作按 SIMD slot 数计发射工作。数学资源单独采用对应 wave 数的持续吞吐。LDS 只采用稳定服务能力与单次完成延迟，已有突发曲线只取持续斜率。单个操作组的发射跨度为 n×gap，最早就绪耗时取跨度、(n−1)×gap+latency 和各层服务时间的最大值。复用片段只需要旧值被读完，累加链单独用同一输出的 acc_reuse_cycles。屏障以分 wave 标定的时长约束前后依赖。局部等待连接实际被等待的生产者，全排空的具体硬件等待成本由实际混排决定。

资源下界按每种通道的 sum(work/capacity) 分别统计。共享 LDS 通道合并读写，整核读写显存服务也要相加。单 TG 的稳态有效算量按平均合法输出数和有效 K 计，再乘活跃 WGP 数。GFX MHz×算量/周期/10⁶ 得 TFLOP/s，INT8 单位为 TOPS。相同核心在不同展开数下按吞吐比较，不能只比每轮耗时。

### 5.2 周期求解

[constraints.py](../scheduler/constraints.py) 将每个节点的启动时间限制在 [0, II−span]。这等效于引入周期原点和经过下一周期原点的边，所以 recurrence 也包含从周期起点到终点的必经链。异步操作的结果可以跨周期才就绪。对候选 II，沿零距离边拓扑序和跨轮边作最大值松弛。超出最晚限制或存在正权环即不可行。反向松弛求最晚开始。二分求最小可行 II，绝对容差约 10⁻⁸ sclk，并在边界附近追溯产生下界的路径或回路。

对发射、计算和同步分别用 [earliest, latest+span] 作连续工作量检查。对每层搬运服务，用最早启动到最早的消费者截止作为服务窗口，将两相邻周期放在同一轴上检查跨界冲突。任何一项无法按截止时间满足，就继续提高 II。每种资源独立检查，未模拟逐条发射、混排队列、物理寄存器映射或所有远距离争用。结果是宏观模型的乐观界。

[model.py](../scheduler/model.py) 中每轮下界为下式。window_gap 是可分割资源窗口检查额外要求的时间。

    T_round = max(resource, recurrence) + window_gap
    structural_gap = T_round − resource
    efficiency = resource / T_round
    deadline(u) = min_v(latest(v) + distance(u,v) × period_cycles)
    window(u) = deadline(u) − earliest(u)
    margin(u) = window(u) − ready_after(u)

窗口在最后求出的分析周期下计算。操作的 slack 是启动时间可移动范围，搬运的 margin 是就绪余量，二者会因周期边界不同。窗口有正余量仍可能与其他请求竞争。critical_path 给出依赖下界的证据，boundary 表示经过原点，latency / distance 为每个分析周期的依赖下界。deficit_at_resource 是用纯资源目标计算的整条链缺口。关键依赖链与最终主瓶颈可不同。原点、边距离和窗口按 period_tiles 个 TileK 计，换算为整轮时乘 repeats。

### 5.3 有限 K

从首填、核心与写回构造实际事件，按逻辑坐标删除越界事件。计算下界时参考顺序仅用作拓扑遍历，独立操作之间不追加先后边。每段检查前驱完成时间、最早消费时间和剩余计算量，完整分析周期还要容纳发射、计算和同步工作。跨周期保留仍可被引用的时间；相对时间状态按小数七位一致时可批量快进相同整轮。尾部正常展开。单 TG 取链长和各服务总量的最大值。整核用最忙 WGP 的 TG 数、驻留容量和共享服务需求计算时间下界，SIMD 工作按 wave 比例摊销，最后与 dispatch_us 取最大。有效算量仅计 2MNK。边界 TG、缓存和派发均为模型近似。整核没有模拟实际发射队列，不强制有限 K 等于稳态轮数乘稳态 II。

新计划在冻结的 profile 中记录 `bound_revision=3`。该修订号描述估价规则，硬件快照无需增加字段。缺省或显式为 2 时按历史逻辑重放。修订 3 只在展开份的规范化节点、依赖和计时完全相同时压缩。若某份改变访问宽度、bank_factor 等而导致成本变化，使用完整周期计算稳态和有限 K。尾部仍按真实 TileK 坐标裁剪，越界搬运不计费。

有限 K 的每个汇合点还检查必须完成的直接前驱。设同一通道上各搬运的最早启动为 rᵢ、服务需求为 dᵢ。对每一个释放时刻 t，所有 rᵢ ≥ t 的工作只能在 t 之后执行。消费者启动下界取原依赖约束和各通道 `max_t(t + Σ_{rᵢ≥t} dᵢ)` 的最大值。不同通道分别检查。单条延迟仍由 ready 约束，不能把延迟和服务需求简单相加。仅需发射的 after_issue 边和无关预取不进入该消费者的服务总量。此检查不规定微观顺序，也不保证所有资源同时可行。

以 4 wave、96×96×32、双侧 LDS 的首轮为例，A/B 同时发起时最早 723.09 拍就绪。发布前必须完成 48+48 拍 LDS 写，15 拍屏障之后，首片段需要 96.1875+96.1875 拍 LDS 读。首条 WMMA 因而不能早于 1026.465 拍。此下界仅来自冻结参数与依赖，后续 sub-K 的读取仍可与计算重叠。

### 从 IR 操作到周期

图中各节点使用 [操作模型表](../gemm_ops.py)。编排阶段确定参考拓扑序、槽号和依赖，`analyze_resources` 按 `allocation_policy` 计算寄存器用量，按 `lds_layout` 和矩阵布局标注访存。完成标注后，计时只读实际操作、问题几何、资源和硬件快照。要改变预取距离，应重新编排操作及其依赖。

| 操作 | 计时依据 |
| --- | --- |
| `global_load` | `access.operand` 指定 A/B，`scope` 区分 wave 直读与 TG 协作，`k_elements` 给出该步占一个 TileK 的比例。按 `width_B` 选择带宽，窄读沿用标量探针。 |
| `ds_read`、`ds_write` | `payload_B` 为原始载荷，`bank_factor` 只放大服务时间。按 4 B 或 16 B 选择带宽与完成延迟，两者共享 LDS 通道。 |
| `wmma`、`fma` | `count` 给出指令数，硬件快照给出发射间隔和同一累加器的复用间隔。 |
| `barrier`、`wait_vmem`、`wait_lds` | 屏障按 TG 的 wave 数查表。宏观等待约束对应生产者的完成与可见性。 |
| `clear`、`global_store` | 清零与写回按实际寄存器数量计发射，C 写回另计缓存行和显存带宽。 |

例如某条 `ds_read` 每 lane 写入 8 个 VGPR，每个 VGPR 为 4 B。每 TG 4 个 wave、每 WGP 4 个 SIMD 时，16 B 宽度需要发射 2 条指令，改为 4 B 需要 8 条。模型同时切换对应的完成延迟和读带宽。首填和稳态可使用不同宽度，分别计时。若同一操作数使用多种全局读宽度，汇总字段 `global_load_bytes_per_lane` 取稳态最小值，逐步成本使用各自宽度。

- **调整已有操作的顺序或分组**时，修改 [依赖图](../scheduler/graph.py) 并更新验证器。可在 `emit` 步骤上指定 `width_B`，LDS 还可指定 `bank_factor`。若引入新的宽度或模式，须同步扩展参数声明与检查。
- **增加操作**时，在 `OP_MODELS` 注册接收 `(context, step)` 的函数，返回 `StepTiming(count, issue_gap, latency, services)`。每个服务项为通道及每条指令占用的 GFX 周期。未知操作或无支持的访存宽度会报错。新增存储类型、独立计数器、分工 wave 或多步写回时，还需扩展对应的资源检查和上界逻辑。参见[逐操作测试](../test/test_operation_models.py)。

`evaluate_pipeline(ir, profile)` 返回整核与稳态上界。模型用 `access_version=1` 标识访存注解，流水摘要包含每步的访问宽度和冲突系数。

### 写回物理空间与整核周期

固定整块 FP16 RCR 通过 `python3 -B gemm_design.py M N K --layout rcr --portfolio --synthesize --materialize-seeds --plan OUT/plan.json` 联合生成 Product。峰值改用 `--mode peek-perf` 反推形状。旧版本没有 `kernel_model` 的 profile 沿用旧计算及校验。新版 `phase-interval-v1` 将有限 K 图和 [写回建模](../scheduler/writeback_cost.py) 接在结果就绪点。单 wave 地址按自然片段顺序构造，使用偶数 wave 作代表。微图包含计算地址、输入释放、发布、回读、写出和复用前驱。共享服务与依赖用 [gpu_sim](../../../../gpu_sim/stream_bounds.py) 统一估计。实际指令穿插和等待证明由后续阶段处理。

直接 b32 与转排 b32/b64/b128 按 [知识库](../../knowledge/epilogue.md#经-lds-改变写出分工) 的物理索引枚举。G 取 1 至单 wave 片段数。对每个宽度和紧凑、填充、异或布局，逐项检查 C 行距和 LDS 分配台阶。短尾只发布剩余片段。额外 LDS、每 wave DS 和全局写数量、额外流量及模拟区间保存在 `assessment.product_space.outputs`。评估整核时剥离旧 global_store 的 issue span，将新写回估计接在最后依赖完成处。芯片吞吐、最忙 WGP 的网格份额及驻留给出额外时间下界，与依赖链取最大值，不能二次叠加。

整核下界保留允许独立宏操作重叠的图。点估计按 IR 顺序推进计算与本地操作，LDS 占用取发射跨度与共享服务时间的较大值。每个宏组内全局读沿独立发射时间线顺序推进，受寄存器释放和跨轮前驱约束，在消费处汇合。此顺序是假设，不能用于限制后续 ISA 排程。写回图中局部端口控制突发内的请求间距，芯片 GL2 写带宽仅约束总事务量，避免每发一条都重复等待全卡服务。旧预测保留在原计划内，重新设计时应生成新的计划和验证记录。

`model.launch.phase_cycles` 分解为首填、完整周期、排空和写回。有限 K 已处理跨段前驱，保守排空后不再扣除额外重叠。四项相加减 overlap 对应 `chain_cycles`。核心的保守参考按每个宏组完成后再发下一组，覆盖完整轮和尾轮，记录在 `drained_reference_cycles`。写回用模拟经验上端，整核按最忙 WGP 全部 TG 依次完成估计上端。`kernel_interval` 是不含派发的整卡设备周期，`epilogue_interval` 是 TG 写回周期。它们是工作假设。未建模分支、缓存波动和硬件调度，不以经验上端作严格证明。

仅同一问题、同等资源条件且双方界限均获证明时才允许用下界严格大于对照上界剔除。其余即使点估计偏慢也只标为预算未覆盖。固定问题选用整核目标时按每个核心可能达到的最小整核时间分配交接预算，正式排序使用实际物化方案。峰值先取稳态首档，再按整核设备时间除以有效工作量比较。每个代表保留直接写和最低估计写回，在一组代表上分别独立改变写回宽度、布局和批量。额外取指距离与对应未设置的父代成对。按 `automatic.coverage.product_controls` 校验单因素身份，按 `control_budget` 区分组合数、物化数、排除数和预算未覆盖数。取指是否受益需要测量，不能据此推断页表或 GL2 预取有效。

### 缓存与稳态

沿连续 K 以 `line_bytes / gcd(line_bytes, BK × elem)` 个 TileK 为一个对齐周期，按实际 K 摊销缓存行，避免仅改变展开次数就改变单位流量。同一步的共享键为输出轴坐标和物理 K 相位。Stagger 导致的跨轮复用按活跃 TG 的跨度和缓存容量近似。`--cache dram`（默认）、`mall`、`gl2` 设定 A/B 请求最远访问的层级及对应指针追踪延迟，更远层级的读取流量置零。热读场景是假设，调用方须确认工作集能否驻留。

`evaluate_pipeline` 的 `model.coreloop` 给出每 wave 计算指令和 LDS 读取、每 TG 的 GL1 读取、所有活跃 WGP 的 GL2 和显存读取。每个活跃 WGP 取一个 TG，从新 TileK 流入估算 A/B 读量。按 SA 内相邻工作组、GL1/GL2/MALL 容量估计 TileK 复用，wave/TG 按带宽份额折算。单轮只计主循环内的计算、读写和发布，C 写回、首次装填与排空留在整核模型。每条搬运指令记录访问范围与有效载荷，每个计算步骤记录指令数。模型读取周期图的 `access`、`count` 和 `after`，累计一轮搬运量、发射槽位和屏障次数。

全卡 GB/s 换算服务时间为 `字节 / GB/s` ns，GFX 周期为 `ns × GFX MHz / 1000`。显存行按 `ns × MEM MHz / 1000` 给出 `dram_chip.mem_cycles`，`dram_chip.cycles` 保留 GFX 等效值，便于与其他资源比较。[成本模型](../gemm_model.py)

## 搜索目标

| `--mode` | 形状和限制 | 选优指标 |
| --- | --- | --- |
| `fixed`（默认） | 固定 `--mnk M N K` 或位置参数 `M N K`。支持现有的 FP16、BF16、INT8、FP32，以及 A/B/C 各自的布局、padding。 | 默认比较 coreloop 稳态吞吐。可用 `--objective kernel` 优先比较整核速度。 |
| `peek-perf` | 默认 FP16/rcr、零 padding，每 TG 的 wave 数由 `waves_per_tg` 决定。从 6×8 网格反推 M/N，可指定类型、布局、padding 和 wave 几何。由字典决定比较哪些搬运和流水策略。每个候选取 K = 20 × coreloop K。 | 比较一轮完整 coreloop 的有效吞吐。 |

命令行可约束 TG 的 tile M/N/K、搬运路径、LDS 槽、操作数 VGPR 套数、每轮 TileK 数、预取、指令及 wave 分工。waveM/N 是单个 wave 负责的输出行列数，waves_m/n 是 TG 两个方向的 wave 个数。指令须与 dtype 和 gfx1100 硬件快照匹配。固定模式保留输入矩阵的布局和 LD。峰值模式可比较字典给出的候选布局和 padding。[可运行示例](../AGENTS.md)

轮转流水为每个线程分别预算累加器、copy VGPR 和计算片段 VGPR。物理数据槽需求等于 `V_D + copy_slots × (Vcopy_A + Vcopy_B) + fragment_sets × (Vfrag_A + Vfrag_B)`。槽宽取同一线程的最大搬运包数，另加地址与临时寄存器预留。资源表同时列出逐步扫描的逻辑存活峰值。即使 copy 槽和片段槽的峰值错开，预先编号的物理槽都要能寻址。LDS 按所有物理槽的含 padding 字节数及硬件粒度分配。超限候选在估价前淘汰，原因写入 `rejected_counts`。

### K、BK 与主循环

用户输入的 K 是整个 GEMM 的归约长度。策略层枚举 `tile.bk`（BK），它对应一个 TG 分块里单个 TileK 的宽度，也就是 `model.block_mnk[2]`。完整一轮主循环的推进量是 `model.coreloop_k = tile.bk × tile.panels_per_batch`，尾批按剩余的有效 K 处理。预取深度决定提前发出多少 TileK 的读取。

`repeat_k` 决定一个 TileK 包含几个指令 K 步。`tiles_per_round` 决定一轮主循环消费几个相邻的逻辑 TileK，对应 plan 里的 `tile.panels_per_batch`。例如 WMMA 的 K 步为 16，`repeat_k=3` 得到 TileK=48。可以固定两个 LDS 槽和两块预取距离，独立改变展开数。

| tiles_per_round | 一轮推进的 K | 每个输出片段一轮的 WMMA 次数 | 峰值模式反推的总 K |
| ---: | ---: | ---: | ---: |
| 1 | 48 | 3 | 960 |
| 2 | 96 | 6 | 1,920 |
| 3 | 144 | 9 | 2,880 |
| 4 | 192 | 12 | 3,840 |

旋转流水逐块复用槽位，因此一轮可以消费比 LDS 槽数更多的 TileK。固定模式保持输入 K，主循环轮数为 `ceil(K / (TileK × tiles_per_round))`。峰值模式固定 20 轮，调整展开数会改变总 K。比较同一业务形状的不同展开数时用固定模式。

## 6. 使用、预算与交接

以下命令在 gfx1100/kernel_gen/gemm/S1_design 下运行。省略 --plan 和 --report 时使用带时间戳的新文件。指定文件名会覆盖同名设计产物。

```bash
# 默认峰值搜索
mkdir -p out
work=$(mktemp -d out/macro-bound-XXXXXXXX)
python3 -B gemm_design.py --mode peek-perf \
  --plan "$work/peak.json" --report "$work/peak.md"

# 固定几何，比较两种 TG 方向、两种片段提前量及三种 LDS 路径
python3 -B gemm_design.py --mnk 576 768 640 --layout rcr \
  --waves-m 2 --waves-n 2 --tile-m 96 --tile-n 96 --tile-k 32 \
  --tiles-per-round 1 --lds-buffers 2 --vgpr-buffers 2 --prefetch-tiles 2 \
  --copy-slots 2 --sweep --candidates 2 \
  --plan "$work/fixed.json" --report "$work/fixed.md"

# 固定上例中的一项，按稳态评估
python3 -B gemm_design.py --mode peek-perf --mnk 576 768 640 \
  --waves-m 2 --waves-n 2 --tile-k 32 --tiles-per-round 1 \
  --lds-buffers 2 --vgpr-buffers 2 --prefetch-tiles 2 --copy-slots 2 \
  --path-a lds --path-b lds --read-lead 1 --write-lead 1 \
  --plan "$work/reference.json" --report "$work/reference.md"

# 取回索引中的最后一个候选，目标必须是新文件
id=$(python3 -B -c 'import json,sys;print(json.load(open(sys.argv[1]))["candidates"][-1]["id"])' "$work/fixed.candidates.json")
python3 -B gemm_design.py extract "$work/fixed.json" "$id" "$work/selected.json"
python3 -B gemm_pipeline.py build "$work/selected.json" "$work/rebuilt.json"
cmp "$work/selected.pipeline.json" "$work/rebuilt.json"
./test/run.sh
```

### 搜索空间与覆盖保证

默认字典为 [search_space/default.json](../search_space/default.json)，保留旧路径的符号链接。峰值默认只搜索 4 wave/TG。可复用 [peak-4-8-12.json](../search_space/peak-4-8-12.json)，或复制默认字典，修改指定模式下的列表。峰值字典省略的指令倍数等默认轴会在加载时展开，最终配置冻结到 `strategy_dictionary`。

```bash
# 在 design 目录。前三条分别看单组、联合几何、联合缺项
python3 -B gemm_design.py --mode peek-perf --waves-per-tg 4 --list-strategies
python3 -B gemm_design.py --mode peek-perf --waves-per-tg 4 8 12 --list-strategies
python3 -B gemm_design.py --mode peek-perf --search-space search_space/peak-4-8-12.json --check-profile

# 每个可评分的 wave 组各交接一个最优候选
python3 -B gemm_design.py --mode peek-perf --waves-per-tg 4 8 12 --group-winners

# 保障每种 wave 与 LDS 槽数组合都得到尝试，验证队列只交接全局同分代表
python3 -B gemm_design.py --mode peek-perf --waves-per-tg 4 8 12 \
  --lds-buffers 1 2 3 4 --vgpr-buffers 1 2 --prefetch-tiles 1 2 \
  --coverage waves_per_tg lds_buffers --representatives 4
```

`--waves-per-tg`、`--lds-buffers`、`--vgpr-buffers`、`--prefetch-tiles`、`--tiles-per-round` 接受一个或多个整数。显式参数按输入顺序去重，覆盖字典中所有同名轴，包括 ranges 内该轴的局部列表。要保留范围间的关联请直接修改 JSON。其他条件仍同时生效，包括显式 wave_grid、M/N/K、路径、硬件和资源约束。固定问题把位置参数 M N K 放在多值选项前，或用 `--mnk`。plan 在 `constraints.overrides` 记录本次覆盖；有效字典也写入可选日志。

1. [coverage.py](../scheduler/coverage.py) 从每个范围单独生成目标组再取并集，包含未匹配的请求。peek-perf、显式 wave_grid 或 waves_per_tg 的搜索总是包含 wave 维度。默认 fixed 的隐式几何保留原策略，可显式指定覆盖轴。
2. 每组独立按照路径、LDS 槽数保留启发式候选。先取各族首选，再按估算补足，去重后在组间轮询入池。开始评分时每个通过初筛的组至少尝试一次。若组数超过 `--structures`，首批扩至可评估组数。若 `--evaluations` 连每组一次都无法容纳，停止并写明所需预算，禁止只交付部分波数。预检只统计标定需求，不消耗评分预算。
3. 首批某组无合法结果时，先尝试该组在池中的其他候选，直至得到一个合法评分或耗尽。然后按原有瓶颈反馈和停止条件分配余下机会。不同组最终评分数量可以不同。`--sweep` 跳过反馈，仍按组轮询且服从总上限。联合搜索不保证重现每个组分别使用全部预算时的结果。
4. 主报告和 `automatic.coverage.groups` 给出每组结构数、缺参、资源淘汰、通过初筛、入池、尝试、合法数、最佳 ID、问题和上界。前几项含重叠范围，未尝试数包含重复项。`no_match` 表示几何或结构无匹配，`profile_missing` 为全部缺参，`resource_rejected` 为通过标定的组合均被资源筛掉，`budget` 为未分到尝试，`no_legal_in_pool` 为组内池耗尽，`scored` 为已有合法评分。`profile_checked` 仅表示检查过参数，缺项数另列。失败或只做预检时查看 `.probe_requests.json` 的 `search_groups`。
5. `--group-winners` 选各已评分组的名义第一，按全局排名交接，可以不同分。与 `--representatives`、普通 Top-K、`--diverse`、`--check-profile` 互斥。省略时仍使用既有选择方式，分组覆盖不会自动向全局同分集合添加落后者。各组反推的 M/N/K 可能不同，不能直接对比整核耗时。

|参数|默认值与行为|
|---|---|
|--representatives N|从所有已评估的名义并列第一中选择至多 N 个结构，冻结 HIP/ASM 验证队列。|
|--search-space FILE 或 --strategies FILE|自定义结构字典可显式加 --scheduler auto。paths 的 AB、A、B、空字符串分别表示经 LDS 的操作数。其余输入见 [default.json](../search_space/default.json)。|
|--objective|默认 steady 比较稳态上界，固定形状可指定 kernel 比较整核速度。峰值只接受 steady。--cache 可选 dram、mall、gl2。|
|--structures / --evaluations|初始结构 24，最多 1000 次结构评估。普通候选池最多 min(evaluations, max(structures, 目标组数)×(1+beam))。|
|--beam / --iterations / --patience|每项最多 4 个邻居，最多 12 轮反馈，连续 4 轮无改善停止。|
|--efficiency / --near|稳态达到 0.95 时停止扩展该项。相对时间损失在 0.01 内标为 near。|
|--sweep|在 evaluations 限额内遍历宏观结构，跳过反馈和提前停止。|
|--candidates / --top-k|主 plan 的数量，all 保留全部已评估合法项。自动归档始终保存全部已评估合法结构。|
|--profile / --scenarios|本地硬件快照与敏感性 JSON。单个压力场景可写成 `{"slow":{"latency":1.25,"dram_read_GBs":0.9}}`。|

[space.py](../scheduler/space.py) 按路径与 LDS 槽族留代表，再按启发式估计补足候选池。[search.py](../scheduler/search.py) 优先扩展 VMEM 临界链上的预取和 copy，或增加 fragment、LDS 及片段预读。只用字典和过滤条件内的同几何候选。Advisor.propose 接受当前 Structure 和同 tile 的候选元组，返回建议的 Structure。没有提供商、插件加载、密钥或网络调用。名义同分时，固定问题先比较设备时间下界，再比较 VGPR、LDS、屏障及稳定 ID。峰值稳态同分先比较单位工作量的整核时间，再比较重叠搬运压力及资源。自动模式另保留写回和取指对照。

|交付物|读取方法|
|---|---|
|plan.json|用 validation_order 选择本次验证候选。检查 model.timing_basis、model.coreloop.bound、model.launch、implementation 和 frozen_ir。automatic.coverage 区分预算、结构和合法数。automatic.structures 记录结构、父候选、反馈轮次、拒绝原因或分数。automatic.stop 记录终止原因。|
|pipeline.json 和 pipeline.html|macro_bound 含窗口与跨轮边。确认 order_role=reference_only。核对模型时间轴、逻辑顺序与理论调度窗口，切换轮数检查跨轮预取、同步与写回。|
|Markdown|核对所选结构、资源、稳态上界、关键链和搬运余量。末尾含产物链接和 plan 哈希。|
|candidates.json 和 candidates.html|筛选所有已评估合法项，比较情景、可移动窗口余量、资源和保留原因。名次相同保留不同结构。|
|search.jsonl.gz|每个候选独立 gzip 成员，索引记录 offset、size、member_sha256。提取时检查索引、成员、候选 ID 和冻结语义。|
|missing_probes.json|记录近似依据、后续测量任务及受影响对象。设计阶段不执行测量。|
|probe_requests.json 和 probe_requests.md|按条件列出标定值、单位、来源、缺口、动作、影响范围和敏感性。正式搜索生成，检查或搜索失败时也可独立读取。|

### 排序口径

目标为 kernel 时 score_us 和 score_Tops 取整核 model_us 及 model_Tops。目标为 steady 时取单轮时间和 model.coreloop.rate_Tops。

```bash
# 在 design 目录使用已有快照，比较固定形状的不同流水
python3 gemm_design.py --profile hw_profile/rx7900xtx.json --mnk 576 768 8192 --layout rcr --top-k 3 --diverse
# 同一问题单独比较 GL2 热读场景下的稳态
python3 gemm_design.py --profile hw_profile/rx7900xtx.json --mnk 576 768 8192 --layout rcr --objective steady --cache gl2
./test/run.sh
```

## 硬件参数需求与离线反馈

Design 必须能回答三件事。当前问题用了哪些标定？哪些候选因缺项没有参与比较？先补哪项最可能改变实现选择？审计和搜索共用参数定义，各自有独立的检查范围。只有独立标定流程可修改快照。下面的命令都可在无 GPU、无 ROCm 的 Linux 机器上运行，工作目录为 `gfx1100/kernel_gen/gemm/S1_design`。

```bash
# 核对全量契约，不展开 GEMM
python3 -B hardware.py audit --profile hw_profile/rx7900xtx.json --report out/audit.md

# 按问题、策略和实现约束预检，不计算排名
python3 -B gemm_design.py --mode peek-perf --dtype fp16 --waves-per-tg 4 \
  --mnk 576 768 640 --check-profile --report out/preflight.md

# 正式搜索自动执行相同检查，无须手工先执行 audit 或预检
python3 -B gemm_design.py 576 768 640 --layout rcr --waves-per-tg 4 \
  --plan out/example.json --report out/example.md
```

| 入口 | 范围 | 退出和产物 |
|---|---|---|
| `hardware.py audit` | [完整契约](../requirements/registry.py) 包含基础参数、四类 ISA 单 wave 节拍和累加复用、GL1、LDS b32/b128 读写、1–32 wave/TG 屏障，以及 1、2、4、6、8、12、16 wave/TG 的 WMMA 和 DS 持续周期。DS 曲线含 4/8/12/16 B，另查单 wave 的 8/12 B 完成周期。 | 默认写 `out/audit.probe_requests.{json,md}`。完整性或质量问题返回非零。这里的 P0 表示不满足完整契约，不能据此否决特定问题。 |
| `gemm_design.py --check-profile` | 与正式搜索共用几何、槽、提前量、路径和宽度的枚举。 | 只写需求清单。没有匹配结构或有 P0 时返回非零。预检通过只表示有估价所需数据，仍须检验资源、合法性和预算。 |
| 正式搜索 | 在资源估算和预算分配前对匹配组合做检查。自动模式先过滤线程数和工作项数量。 | 仍有合法解时输出 plan 和需求清单，返回 0。部分快照只对覆盖范围内的候选排名。全部受阻、快照打不开、格式错误、约束无交集或无合法解时返回非零，保留需求清单，不发布新 plan。 |

两份需求报告使用主报告去掉扩展名后的路径加 `.probe_requests.json` 和 `.probe_requests.md`。只传 `--plan` 时跟随 plan，两个参数都省略时 Design 使用时间戳。检查和失败路径单独成对发布，成功搜索与主产物一起暂存、加锁发布，替换失败时回滚。使用相同输出名重试失败后，旧 plan 可能仍存在，应核对退出码、快照摘要和本次报告。无效的命令行、无法写入或输入输出冲突由入口报错。

### 参数如何绑定到结构

1. [audit.py](../requirements/audit.py) 一次读取输入字节并计算 SHA-256。核对版本、目标、单位、有限正数、整数类型与结构化样本。设备目标为 gfx1100、wave32、48 WGP。v2 读取文件内基础值，v1 使用历史基础值。结构化值优先，保留来源字段或行号。旧 dependency 记录需使用 GFX cycles。GL1 有工作集或宽度元数据时必须匹配 128 KiB、16 B。旧记录缺少这些元数据时沿用旧格式。文本报告不直接当成数字。保留严格的 `hardware.load_profile` 供完整标定和兼容调用。
2. 设备或容器不合法时隔离对应数据。损坏文件和错误目标不能生成可用计划。各档 issue_trace 独立调用原有质量检查，核对样本量、重复采集、对照序列、周期斜率和偏移。某档不合格时整个该档曲线停用，其余 wave 数仍可用。诊断包含未参与本次估价的坏样本。
3. [collector.py](../requirements/collector.py) 按 dtype、wave/TG、A/B 中转侧、LDS 布局和两侧实际全局读宽度分组，缓存相同需求。按名义缓存层及所有场景所需层的并集检查。组内组合数是预算前枚举次数，包含重复字典范围。多条需求可以阻塞同一组，受阻总数按组只统计一次。与 `search_size`、归档数、入选数分别记录。
4. 共用 [global_widths](../gemm_memory.py) 计算每侧请求宽度。A 行主序或 B 列主序、经 xor16 中转、LD 和 K 的字节长度均对齐 16 时该侧为 16 B，其余按元素宽度。直读只需全局路径，LDS 路径才检查容量、分配粒度、DS 延迟与吞吐。线性布局还需 bank 参数。多 wave 共享 LDS 才要求该 wave 数的屏障记录。只读 GL2 时仍计 C 写显存，但不用 A/B 的 MALL、DRAM 读参数。
5. 按字段和条件去重。缺少 `line_bytes` 时仅为构造诊断范围按 128 B 推导默认 stagger，该字段仍为 P0，绝不使用此占位值估价。

### 缺项、替代和测量动作

| 情况 | 判定和处理 |
|---|---|
| 必需字段缺失、类型或单位错误、设备不匹配、工作点没有覆盖 | 无适用替代时 P0。跳过对应组合，写入 `rejected_counts.profile_missing`。不以零、相邻 wave 的屏障、任意其他 ISA 或其他设备的数据顶替。 |
| 缺 WMMA 同 wave 数的 TG 周期 | 使用 `math_wave_cycles[isa] × ceil(waves_per_tg / simds_per_wgp)`。4 wave 的有效 issue_trace 斜率映射到该基础周期，缺该档时可以使用 compute 的单 wave 节拍。累加复用延迟独立，缺失时阻塞。 |
| LDS stream 与同条件 issue_trace 周期 | 二者齐备取较低带宽。周期换算的 GB/s 为 `wave × width_B × waves_per_tg × wgp × clock_MHz / (1000 × period)`。只剩一项就使用这一项并列为近似。二者皆缺或对应的完成延迟缺失则阻塞。 |
| 标量读仅有 4 B 工作点 | 对 1 B 或 2 B 请求标记覆盖不足，沿用标量带宽并请求对应宽度的工作点。记录使用值和来源。 |
| 有参数但缺行为模型 | 例如 VMEM 在途容量、b128 读冲突、barrier 到达偏差、独立资源理想重叠。单列 `model_assumption`，不因缺少一个尚未纳入模型的量而剪枝。 |
| 需要具体机器码才能判断 | VMEM、DS、WMMA 的具体穿插、等待阈值与寄存器分配交给 ASM，标记 P3，不增加 Design 的混排搜索维度。 |

P0 优先恢复估价覆盖，P1 表示假设变化会改变排名第一的集合，P2 表示有替代值或模型有待核对，P3 为后续指令实验。同级优先受影响候选多、组合覆盖大的条目，最后按 ID 排序。P2 中未能量化的项目仍标记 `unknown`，不可据此断言影响小。

| action | 后续处理 |
|---|---|
| `verify_profile` | 核对设备、版本、基础参数、手册或来源，先修复输入。 |
| `extract_existing_capture` | 先检查已有文本是否包含目标条件、单位和数值，能解析时补结构化映射。 |
| `collect_existing_probe` | 已有探针支持，缺记录或样本不合格，独立标定时补采。 |
| `extend_existing_probe` | 已有探针需增加宽度、wave 数、访问布局或并发工作点。 |
| `develop_new_probe` | 当前 hw_prob 缺相应测试，例如按并发深度测 VMEM 饱和容量。 |
| `improve_design_model` | 分析共享资源、场景和已有测量的适用性，先确定模型如何消费该量。 |
| `defer_to_asm` | 在相同冻结语义下随汇编实现验证。 |

### 敏感性和可复现性

[sensitivity.py](../requirements/sensitivity.py) 只在搜索成功后运行。自动模式用所有已评估合法结构，按需从内存中的 gzip 成员恢复 IR。对有数值替代的受影响候选，一次只改变一个替代字段，分别乘 0.9 和 1.1，按原 kernel 或 steady 目标重新求上界。其他候选保留名义值。不会重新分配搜索预算、引入未入池结构、改动快照或改写正式排名。区间是人工压力假设，没有统计置信度含义。

第一名集合用相对容差 1e-10 识别并列。`rank_changes` 保存各候选的名义名次和扰动后名次，`changed` 表示集合改变，`disjoint` 表示原第一名全部退出。严格反转时，对一对方案二分 12 次求交点区间 `pair_crossing.interval`，单位与被扰动字段相同。该区间只定位这对方案的交点，其他候选可能更优。若替代值同时影响多个需求，结果归属于共同替代字段。自动搜索还复用 `--scenarios` 的逐项分数。仅延迟变化时可定位到相应 chase 周期，多个参数联合改变时只报告场景敏感性。

例如当前基线默认峰值搜索的 40 个合法候选中，名义第一名有 9 个。延迟乘 0.9 后并列第一增至 13 个，原第一名仍有保留。此时应关注延迟变化使哪些结构进入首选集合，不能宣称真机名次发生反转。

以下数值为旧版整核分析的历史对照。本节第三条命令固定 FP16/rcr、576×768×640、4 wave/TG，使用当前快照和默认预算得到 84 个合法候选。名义整核吞吐上界 77.325 TFLOP/s，2 个候选并列第一。仅将 DRAM 延迟乘 1.1 后，另外 24 个候选并列第一，原 2 个全部退出。此时优先复核实际请求宽度与并发深度下的 VMEM 完成延迟，后续验证保留两组结构。上述数量与搜索预算和快照有关。

删除 4 wave 的屏障记录后，4 wave 的 LDS 组合受阻，直读组合仍能估价。仅删除 32 wave 记录会使全量审计报警，但不阻止仅含 4 wave 的任务。

### 需求文件契约与扩展

- `schema_version=1`，`mode` 为 audit、check 或 search。`profile` 保存输入路径、文件摘要。目标、查询、情景、错误和原始诊断分别见 `target/query/error/diagnostics`。
- `summary` 保存状态 ok、incomplete、blocked、partial 或 no_candidates、各级数量、组合覆盖和阻塞数。plan 的 `profile_check` 保存摘要与快照 SHA-256。`coverage_limited` 表示标定缺口，独立于预算限制。
- `requirements` 列出需求、单位、作用条件、生效值和来源。`groups` 串联结构条件、枚举数、可估价标记以及有分数的候选 ID。`requests` 给出优先级、动作、测量目标、证据、替代依据、影响组合数和候选列表。`sensitivity.tests` 以替代字段索引，`sensitivity.scenarios` 给出自动搜索场景证据。旧 `.missing_probes.json` 保留为自动候选风险索引。
- 补测时保留原快照，先检查旧报告，再按需要单独运行硬件标定。新参数需定义单位、适用设备和工作点，补采集解析、校验、来源、声明、使用点及缺项测试。对新旧快照使用相同查询与预算，先比 P0、受阻组和替代依据，再比共同候选的上下界与前沿。不要修改已冻结 plan。离线回归见 [test_requirements.py](../test/test_requirements.py)。

## 硬件快照与校准

探针提供模型的带宽、容量和延迟参数。下表的带宽用十进制 GB/s，容量用 B 或 KiB，延迟用 GFX 周期。plan 中的耗时分项用 µs。

| 模型输入 | 数据来源与测量条件 | 当前用途或缺口 |
| --- | --- | --- |
| 拓扑、LDS 与寄存器预算 | `hw_prob/hierarchy`、KFD/HIP、GFX11 编程手册。区分每 CU、每 WGP、每 TG 和每 SIMD 的资源。 | 基线含 48 WGP、wave32、64 KiB LDS/TG 等参数，用于筛选和驻留估算。 |
| LDS 带宽、等待、bank 冲突 | `hw_prob/lds` 的 CHIP 测全卡 b32 读，LAT 每读一次就等待，STRIDE 改变同一 wave 各 lane 的地址间距。 | CHIP、STREAM、LAT 和 BARRIER 已接入搜索。STRIDE、WAVE、容量和并发记录随快照保存，供访问模式校准。 |
| GL0/GL1/GL2、MALL 延迟与容量 | `hw_prob/gl0`、`gl1`、`gl2`、`infinity` 扫描工作集，用 pointer chase 和上游缓存控制辨认命中平台。GL1 范围为 shader array，GL2 为全芯片。 | 基线用容量估计缓存复用，用延迟估计等待窗口。GL1 读带宽采用 128 KiB 热工作集、每批清 GL0 的全卡读工作点。 |
| GL2、MALL、DRAM 读写带宽 | `hw_prob/bandwidth` 给出工作集、读/写/copy、向量宽度、stride、对齐和执行引擎。基线采用 4/64/256 MiB 等工作点。 | `hardware.py bandwidth` 采集结构化行。模型选 256 线程、零偏移的 4/64/256 MiB、16 B 连续读写，以及 256 MiB 的 4 B 读。每项来源保存在 `profile.sources`。仅有文本报告的旧快照仍用基线值，离线重放不触发升级。 |
| LDS 操作完成 | `hw_prob/lds` 对 4 B 和 16 B 的读写分别测量，每条 DS 指令后立即排空 LGKM。在一个 wave 上取 7 对 32/96 次展开的 shader-clock 周期差，折算每条指令含等待的中位数。 | `lds_completion_cycles` 按方向和宽度选取读写完成周期。 |
| 计算与发射 | `hw_prob/compute` 的 WMMA/FMA 测单类指令吞吐，并以同一累加器的 32/96 次展开测量 RAW 依赖间隔（7 对样本取中位数），`gpu_sim_prob` 负责指令流对照。频率参考来自设备属性，`freq` 可采负载频率。 | 估算 WMMA/VALU 服务时间与指令发射压力。特定片段的 load→use 距离还取决于生成的机器码。 |

[探针目录](../../../../hw_prob) · [RX 7900 XTX 硬件快照](../hw_profile/rx7900xtx.json)

### LDS 驻留标定

独立采集用 `python3 -B hardware.py lds_residency`，见[探针与实测工作点](../../../../hw_prob/gpu_sim_prob/README.md)。与带宽、延迟探针分开刷新。按 SE、SA、WGP 计数，51 个工作点分别重复 5 次，记录所有 WGP 的峰值分布、VGPR、静态和动态 LDS、HIP API 估计及设备属性。

`hardware.residency_parameters` 以 `max(请求字节 × 实测峰值)` 作为可达容量下界，要求本卡达到两个满额 TG。在 128、256、512、1024、2048、4096 B 分配粒度中拟合，要求所有工作点同时符合 `min(按 VGPR 和 wave 数允许的 TG, floor(WGP 容量 / 向上对齐的每 TG 字节数))`，且只有一个解。RX 7900 XTX 测得可同时容纳 2 × 64 KiB，采用 131072 B/WGP、65536 B/TG 和 1024 B 粒度。该容量模型由边界观测支持，不能把一次低并发或 HIP 的 shared_per_mp 属性直接当作物理容量。

`captures.lds_residency.derived` 保存推导结果。严格加载和正式搜索均从原始行重算，优先于历史基础值。严格刷新遇到不一致、不可重复或缺关键工作点时不写入。离线搜索在缺失或损坏时，只对使用 LDS 的组合报告补测需求。有基础值时按 P2 回退，否则按 P0 阻塞相关组合。旧 plan 使用自身冻结数据。ASM 报告对照实际编译出的 VGPR、静态 LDS 和 wave 数相同的探针行。探针的过量 grid 与 GEMM 的实际 grid 需分别解释。

### 快照格式与 LDS 字段映射

`hw_profile/rx7900xtx.json` 是 design 的硬件输入。`profile_version=2` 的文件内含 `base_parameters`（历史基础参数及来源）和 `captures`（以探针名称为键的输出）。`ensure` 复用已有记录，按需补齐缺项。`refresh` 顺序调用各探针并更新同一文件，采集失败时保留上一次成功的快照。

`hierarchy`、`gl0`、`gl2`、`infinity`、`sqc`、`freq` 和 `power` 保存各自工具输出的完整报告。兼容字段 `wmma_issue` 只读取 gpu_sim_prob/baseline 中的历史稳态发射结果，并保存源文件路径和 SHA-256。`compute` 在各指令的 `samples.rows` 中保存单 wave 节拍，WMMA 和 FP32 FMA 的 `acc_reuse_cycles` 给出连续更新同一累加器的 GFX 周期。`gl1` 保存延迟扫描和 128 KiB 热工作集的 b128 连续读带宽，每批 8 条读取前清 GL0。`lds` 保存结构化样本，下表的 `samples` 位于 `captures.lds` 内。

| 字段 | 内容和消费方式 |
| --- | --- |
| `captures.lds` | 采集时间（UTC）、探针源码路径与 SHA-256、HIP 编译器版本、可见设备筛选和 `samples`。 |
| `samples.device` | 设备名、架构、HIP 设备序号、wave 大小和 WGP 数。加载时核对 gfx1100、wave32、48 WGP，与当前基线相符。 |
| `samples.chip.gbps` | 全卡读带宽，映射为 `profile.lds_read_GBs`。此探针以三个 hipEvent 样本中最快的一次计算。 |
| `samples.lat.cycles` | 每条串行 `ds_read_b32` 含等待的平均周期，映射为 `profile.chase_cycles.LDS`。 |
| `samples.completion` | 单 wave 的 LDS 读写后立即等待，按 `op` 和 `width_B` 将每次操作的 GFX 周期 `cycles` 映射为 `profile.lds_completion_cycles`。 |
| `samples.stream`、`barrier` | 对齐 LDS b128 读、b128/b32 写的持续带宽，以及 1–32 wave/TG 的平均屏障周期。 |
| `samples.stride`、`wave`、`cap`、`conc` | 保留 stride（B）、每指令周期、wave 布局、容量及驻留样本。bank 冲突的模型校准可以从这些工作点重算。 |

搜索器把生效的模型参数写入 `plan.profile`，并在 `profile.calibration.captures` 冻结各探针结果。完整快照中 LDS 的 CHIP/STREAM 带宽、LAT 延迟、屏障节拍，GL1 的全卡持续读带宽和计算指令的单 wave 节拍均来自结构化样本，`profile.sources` 指向对应字段。已结构化的 bandwidth 和 issue_trace 按映射参与估价，其余基础参数取自快照内的 `base_parameters`。新探针沿同一契约增加自己的采集段、适用条件、单位和到模型字段的映射。[采集与加载](../hardware.py)

LDS 的 `samples.stride` 给出每个 lane 访问间距对应的周期/指令，可用 stride 128 B 与 4 B 两个工作点的比值估计 b32 同 bank 争用的代价。这条曲线适用于探针的读指令和并发方式。对 `ds_load_b128`、`ds_store_b128` 和 XOR 布局，需按各次服务的 lane 分组、访问方向、每个 bank 的不同地址数和广播情况另行校准。[实测记录](../hw_profile/rx7900xtx.json) · [LDS 探针源码](../../../../hw_prob/lds/bench.hip)

## Plan 与报告

Plan v3 冻结九参 ABI、输入约束、结构字典、硬件参数、候选记录和验证顺序。每个候选使用自身 `problem` 和 `kernel_symbol`。顶层 `problem` 仅描述首选。默认保存 8 个候选，`--top-k N` 指定入选数。启动时只接受当前格式及通过完整性检查的候选。

ABI 按顺序为 `A:ptr64, B:ptr64, C:ptr64, M:u32, N:u32, K:u32, lda:u32, ldb:u32, ldc:u32`。LD 以元素为单位。A、B 同类型，INT8 用有符号输入并累加到 INT32，其他输入累加到 FP32，C 与累加器同类型。边缘补零，写回只覆盖合法 C。自动结构用 `implementation.paths` 和 `lds_offsets_B` 区分两侧，不能默认 A/B 同时经过 LDS。

默认搜索交付十个文件。每多交接一个代表，另写一份流水 JSON 和一份 HTML。指定 `--log [PATH]` 另写 gzip JSONL 与摘要，初筛资源按原因聚合，性能按合法候选记录。日志不改变 plan。

Markdown 报告依次展示首选方案的硬件目标、设计约束、计算问题、策略、资源分析和性能分析。

资源表中，每 lane 的 VGPR 余量按寻址上限减去估算需求，每 TG 的 LDS 余量按单组上限减去按粒度分配的字节数。模型假定 TG 在 WGP 间均匀分派，驻留的 wave 在各自 WGP 的 SIMD 间均匀分派。每个 WGP 的 TG 轮数等于分到的 TG 数除以资源允许的同时驻留 TG 数，向上取整。分派不均时，表中显示最小值到最大值，空闲单元计为 0。驻留数取本次 launch 的最大同时驻留量，分派与余量估算保存在候选的 `model.resources`。

主循环上界与整核预测分列。末表将单轮算力及显存读带宽（读取字节 / 整轮时间）与硬件理论峰值对照，并用文件链接和 SHA-256 对应到同次搜索的 plan。[生成和核对命令](../AGENTS.md)

### 流水文件与 WebUI

每次搜索把首选候选写为 `out/*.pipeline.json`。文件含 plan 的 SHA-256、候选 ID 和三段有序步骤。导出时校验重新编排的三段步骤和参与评分时的 `schedule_sha256` 一致。Prologue 初始化累加器并首填，coreloop 按批重复并在尾部排空预取，epilogue 将有效 C 元素写回。直读策略直接装入片段 VGPR。采用 LDS 时，搬运 VGPR、LDS、计算片段 VGPR 各有独立槽号。

每步的 `id` 为 [操作名，相对本轮首个 TileK 的偏移，块内 sub-K 序号]。`src`、`dst` 指明读写位置，`after` 引用依赖步骤。数组顺序提供一份合法参考拓扑序，`wait_vmem` 和 `wait_lds` 指定必须完成的生产者，`barrier` 标出 TG 各 wave 的汇合点。一个逻辑 load 或 DS 步骤可对应多条机器指令，具体 waitcnt 阈值由 HIP/ASM 实现按实际在途指令数确定。计算步骤的 `count` 给出当前 sub-K 内每 wave 的指令数，同一 sub-K 内的各组共同覆盖 `wave_repeat_mn` 的全部 i/j 组合。

WebUI 有三种视图，均使用同一份冻结候选。默认打开「模型时间轴」。时间单位可切换为 sclk、mclk 或 ns，分别按 `clocks.gfx_MHz` 与 `clocks.mem_MHz` 换算。切换单位只改变显示。

- **模型时间轴** 展示从清零到写回的一组示例。实色表示发射跨度，浅色为与其他步骤发射或计算重叠的延迟，斜纹表示未覆盖部分。菱形表示等待条件满足，不额外计指令耗时。点击任意操作查看开始、发射结束、就绪、单步耗时、服务排队、等待与资源服务量。下方「逐步计时明细」可以横向比较并跳转到图中对应步骤。默认聚焦首填与主循环，长写回可能延伸至屏幕外，点「全程」按同一比例显示整段。
- **逻辑顺序** 保留参考拓扑序、操作数、槽号和依赖跳转。等待方的箭头指向生产者，屏障处有同步竖线。步骤序号、槽存活量和 VGPR 用量始终按原始 IR 顺序标注，示例时序中独立操作可以重排。
- **理论调度窗口** 展示一个稳态周期中各宏观操作的最早与最晚开始、可移动量、发射跨度、单步就绪耗时、截止、搬运余量及跨周期依赖。零余量的行会高亮。各窗口由稳态上界独立求得，不能将所有开始极值任意组合成一次可执行排程。

「显示轮数」默认两轮，最多为 plan 的轮数。按 TG 0 演示，归约长度为 `min(问题 K, 显示轮数 × 每轮 TileK 数 × BK)`。改变轮数时重新裁剪首填、尾部预取、部分 TileK 和最终写回的依赖。短演示可能没有完整稳态轮。拖动画布可平移，拖动顶部刻度、滚动滚轮或双指捏合可缩放，双击顶部刻度复位。

#### 时间轴如何计算

[导出器](../gemm_pipeline.py) 在验证原始 IR、语义、资源和评分后，调用与 [macro-bound-v2](../scheduler/model.py) 相同的 `OperationContext` 和 `nodes`，为三段步骤逐项生成 `model_timing.phases`。与 `phases` 同名数组按下标对应。每项记录模型计数、发射跨度 `span`、单步就绪耗时 `ready_after`、各资源需求 `services` 和适用时的累加器复用间隔。写回包含显存写服务需求。模板以 sclk 为单位，规模与 IR 成正比，无需导出所有轮次。它位于冻结 IR 之外，不参与搜索、评分、摘要或指令交错决策。

[时间轴脚本](../pipeline_timing.js) 内嵌在离线 HTML 中。它按演示长度展开绝对 TileK 坐标，逐段、逐 TileK 选择当前能最早开始的宏观操作，同一时刻按参考序号打破平局。普通依赖等待就绪，`after_issue` 等待发射结束，连续计算还需满足累加器复用间隔。清零先于首次累加。TG 的发射、计算、同步按各自总需求占用，异步服务按通道先到先服务，显存读写共用一个通道。跨段未完成的搬运继续计时。就绪时刻取单步就绪时刻和各通道服务完成时刻的最大值。该分配仅用于演示，允许与排名使用的理想资源下界存在差距。

普通步骤的依赖等待按所需发射资源可用之后仍需等待的时间计算。零时长等待点单列从当前段起点和最后前驱发射结束的较晚者到条件满足的间隔。每步发射结束至就绪的区间与所有发射跨度的并集求交，得到该步被覆盖的延迟。不同操作可共享重叠区间，未覆盖部分不能逐步累加为整核损失。演示总时长只对应选中的 TG 和轮数，不含整卡分派与 launch 开销，不能用作硬件实测、理论最小周期或 ASM 指令时间戳。

旧版 v3 plan 可直接重新导出，无须重新搜索或采集。旧流水 JSON 缺少完整逐步成本时仅开放逻辑顺序和稳态窗口。以下命令从 design 目录运行，可在 build 时加 `--symbol ID` 指定其他候选。

```bash
python3 -B gemm_pipeline.py build "$plan" "$out.pipeline.json"
python3 -B gemm_pipeline.py web "$out.pipeline.json" "$out.pipeline.html"
```

每步详情显示每线程读取、写入的 32 位数据 VGPR 数量与槽号，以及该步发射前后仍要保留的数量。流水文件的 `vgpr_thread_groups` 按 TG 内线程编号的左闭右开区间给出每个槽的宽度。搬运槽按完整 TileK 的数据布局估算，按 16 B 包轮转分给各线程。搬运量不均时，详情按线程编号分行。计算步骤列出本组实际访问的 i/j，重复读取同一片段只计一次，累加器原位更新。

存活量按逻辑参考顺序计算。每步的 `usage` 保存最忙线程的 VGPR 读写及增减量、每 TG 的 LDS 活跃字节增减量，页面按演示轮数累加。加载发射后即保留目标槽，值在最后一次逻辑读取发射后释放。LDS 覆写仍要满足读完成与必要的跨 wave 屏障。等待和屏障本身读写 0 个数据 VGPR，跨过它们仍需使用的值继续计入存活量。边界补零沿用完整槽宽。硬件实际分配还取决于地址、临时值和最终生成的机器码。

按所选轮次展开周期图时，逻辑 TileK 为 `q = 轮号 × tiles_per_round + 偏移`（轮号从 0 起算）。越过末尾的预取与依赖自动裁掉。槽号由 q 和 sub-K 决定，TG stagger 只改变全局 A/B 的物理 K 地址。页面内嵌完整流水，可离线查看并从等待跳回生产步骤。[生成及核对命令](../AGENTS.md)

## 7. 回归与适用范围

当前快照中，参考几何为 FP16/rcr、576×768×640、96×96×32、2×2 wave，双 copy、双 LDS、两套片段、预取 2、提前写 1、提前读 1。每轮两个 sub-K，每个 9 条 WMMA，计算需求 18×34=612 sclk，LDS 读写合计 480.75 sclk，GL2 约 561.30 sclk。稳态上界约 114.82 TFLOP/s。该案例只校验模型口径，快照变更时需要重新计算。

自动结构目前共享 A/B 的预取深度、片段套数和 sub-K 划分。允许不同读取路径，未覆盖不等宽分片、wave 专职搬运、跨类别寄存器动态分配和任意多周期算法。当前评分只给出必要条件，不能证明最优 ISA 调度存在。真机端应比较相同语义的不同穿插、同分结构、场景排名翻转、不同 LDS/寄存器压力与余量的候选。若实测突破模型上界，先复核时钟、算量、服务能力、跨层并行与图边，再单独补测硬件参数。

## 8. 代表候选与验证队列

### 排名、选择和交付

```bash
# 从 design 目录生成同一尺寸的峰值代表队列
python3 -B gemm_design.py --mode peek-perf --mnk 576 768 640 \
  --representatives 4 --plan out/compare/peak.json --report out/compare/peak.md
python3 -B ../S3_asm/validate.py out/compare/peak.json --stage all --dry-run
```

1. [search.py](../scheduler/search.py) 按语义摘要去重，对完整已评估索引中的每个场景独立排名。名义吞吐相对容差为 `1e-10`，`ranks.nominal == 1` 才进入代表池。`--near` 只影响分析标签。搜索有预算和覆盖边界，第一名限于当前已评分集合。
2. [selection.py](../scheduler/selection.py) 先取默认排序首项。对其余同分项，优先最大化相对已选集合新出现的数据路径、LDS 槽数和几何维度数量。几何按 wave 网格、片段重复数和 BK 组成一个元组。再比较全部新维度数量，包括预取、copy、片段套数、展开数、读写提前量、屏障和驻留。仍相同时依次选最坏场景损失较小者、原始排序较前者。逐项更新覆盖集合。该启发式只影响实测顺序与覆盖，不修改理论评分。
3. 选择发生在默认 Top-K 截断前。`--representatives N` 与 `--candidates`、`--diverse`、`--check-profile` 互斥。若不足 N，全部交接并提示短缺，绝不从近优池补齐。未指定该选项时，普通入选池仅首选进入验证。显式抽取归档成员会得到独立的单项计划。
4. `design_order` 对应 plan 中的候选数组，`validation_order` 是待实施 ID 列表。两者均不表示并列名次。参照 `assessment.ranks.nominal`、`model_rank` 和 `selection_reason` 读取名次、全局排序和保留原因。`validation` 保存策略与请求数，搜索时还保存并列数。首选流水以 plan 和报告的主文件名为基准，其他入队项使用 `.<symbol>.pipeline.json` 与 `.<symbol>.pipeline.html` 后缀。所有流水绑定同一份 plan 的原始文件摘要。
5. 当前快照下，上述同形状示例评估出 68 个合法候选，13 个名义并列第一。选择四个代表可覆盖 1、2、3、4 个 LDS 槽。若不限定 MNK，代表可能有不同的 K。跨形状仅介绍各自的上界和实测，不按耗时合并排名。

### 结构字典与扩展位置

[default.json](../search_space/default.json) 只列物理搜索轴。`mode` 区分 fixed 和 peek-perf，两个模式都需要非空的 `lds_buffers` 和 `prefetch_tiles`。可选 `vgpr_buffers`、`tiles_per_round`、`paths`、`copy_slots`、`write_lead`、`read_lead`、`stagger`、`layouts` 与 `paddings`。以 `ranges` 表达相关范围，条目覆盖顶层默认值。峰值可配置 `waves_per_tg`、`instructions.wmma` 与 `instructions.fma` 的三个 repeat 轴，也可用显式 `wave_grid`、`wave_repeat` 与绝对 `bk`。显式重复数或 BK 不与 instructions 混用。

[gemm_strategies.py](../gemm_strategies.py) 负责校验和枚举几何。[graph.py](../scheduler/graph.py) 建立依赖并给出参考拓扑序。[program.py](../scheduler/program.py) 和 [gemm_pipeline.py](../gemm_pipeline.py) 生成三段 IR，检查槽轮转、访存注解和驻留资源。[verifier.py](../scheduler/verifier.py) 独立检查执行语义。[constraints.py](../scheduler/constraints.py) 与 [model.py](../scheduler/model.py) 求稳态与有限 K 的上界。[artifacts.py](../scheduler/artifacts.py) 组织全量索引与归档。AI 仅预留 Advisor 接口。

## 9. 启动约束和实测证据

[contract.py](../contract.py) 是 HIP 与 ASM 共用的离线检查入口。核对目标、ABI、版本、算法、ID、内核入口、标定状态及有效 profile 摘要。由冻结 IR 验证语义、步骤摘要、几何、资源和评分。输入快照文件摘要记在 `profile_check.sha256`，内嵌有效参数摘要为 `profile_sha256`，不依赖原机器上的文件路径。摘要用于一致性检查，不能证明手写代码实现正确。

- `launch_contract` 随每个候选一起写入索引对应的压缩成员。完整块的 `full_tiles` 允许 M、N、K 为 BM、BN、BK 的正整数倍。带边界的 `native_only` 只接受冻结形状与 padding。任意覆盖参数都会标记 `shape_overridden`，仅作回归。
- 默认保留原 padding。按 layout 和元素数重算 LD，A/B 的 LD 必须满足各自读取字节宽度除以元素字节数的倍数。C 标量写回。M、N、K 和 LD 受正 32 位有符号范围约束，当前通用启动器保守限制每个矩阵含 padding 的字节偏移、字节行距和总工作项均在 32 位无符号范围内。超限问题可离线估价，须先扩展实现和 host 才能验证。
- 启动前校验通过不代表任何手写实现都能处理该回归范围。实现需从输入计算实际循环次数，省略不存在的首填、预取与末轮事件，按契约处理回绕和掩码。不得用改 plan 的方式表示回归。

[批量入口](../../S3_asm/validate.py) 按队列逐项执行。无 GPU 时只用 `--dry-run` 或在已有完整 JSON 后用 `--stage report`。真机步骤、报告目录和具体命令见[项目入口](../../AGENTS.md)。校验通过的 CO 另存为 `verified.co`，bench 与 ttrace 重用并检查摘要。按 plan 文件 SHA-256 和 ID 分目录，失败项不阻断其余候选，整批失败返回非零。

[差异报告](../../S3_asm/gap.py) 要求原生全量 verify、多轮 bench、完整 wave 的 ttrace，核对计划、语义、符号、设备、问题、launch、CO 摘要及编译元数据。从每轮毫秒数重算中位数。整核差值为实测中位数减 `model_us`，时间比为中位数除以 `model_us`，吞吐达成率为实测有效吞吐除以 `model_Tops`。稳态单列。ATT 的等待按解码位置和相邻指令核对，不能把跨 wave 的停顿合计当成整核时间。完整分析要求见 [ASM 指导](../../S3_asm/AGENTS.md)。

### 单槽参考顺序与实测反馈

只要两个片段寄存器集合互相独立，单个 LDS 槽也可以覆盖下一轮的片段读取。Graph.reference 在 A/B 都经 LDS、单槽且片段集至少两套时，尝试把本轮最后一个计算节点放到下一轮首个读取节点后。只有完整拓扑合法才采用。例如双片段、预取两轮的参考顺序从 F C1 WA WB P R2 变为 F WA WB P R2 C1。F 为旧槽释放，P 为新槽发布，R2 复用已消费的 frag0，C1 只读 frag1。无预取时 F 依赖 C1，仍按原依赖执行。该调整不增加依赖边，不定义汇编指令切点，也不改变理论定价。

[独立实验](../../peekperf_regression/history/experiments/single_slot/README.md)分别验证正常路径的结构和读取位置。同一四代表配置重新搜索，语义 ID、顺序和上界不变。单槽参考流水和相应摘要更新。已有 plan 按冻结 IR 重放，不能在旧计划内直接改写参考顺序。

### 热态派发标定与短 K 复验

旧快照使用 4.49 μs。三槽 K=32 的热态观测两次低至 4.323 和 4.365 μs，但设备时间下界 2.638 μs 未被突破。核查发现加载和计时条件不同。引入 [dispatch 探针](../../../../hw_prob/dispatch/README.md)，使用 hipModuleLoadData、九参、16 批预热、96 批计时、每批 256 次，取 9 个进程单 wave 中位数的中位数 2.60699 μs。该测量是吞吐参考，不能解释其他固定开销。历史 base_parameters.dispatch_us 只在无新标定的旧快照上生效。存在 captures.dispatch 时必须检查协议、三组几何、样本数和每个有限正值，损坏时报告现有探针采集需求。显式 ensure 与 refresh 也包含此探针。

整核估价保持 max(device_us, dispatch_us)。用更新后的快照重跑 peek-perf 四代表，并按相同语义 ID 对照本次 16 个 K 样本，原生候选、排名和上界均不变。三个不同的短 K 下界从 4.49 变为 K=32 时 2.63783、K=64 时 2.88763、K=128 时 3.38195 μs。全部观测在设备下界以上。旧交付仍显示冻结时的 4.49 和当时触发的复核提示。模型保留多 wave 竞争与首尾实际实现的不确定性。

## 多路径与片段级轮转

工作流的峰值交接使用 `python3 -B gemm_design.py --mode peek-perf --portfolio`。未指定字典时读 [portfolio.json](../search_space/portfolio.json)。不带该开关的独立搜索继续读取 [default.json](../search_space/default.json)，适合探索生成器尚未实现的组合。两种入口共享 DAG、资源、成本、校验和归档。固定问题可在自定义 fixed 规则上指定同样的片段策略并传入整块问题和 `--layout rcr`。

- `paths` 指定走 LDS 的输入。`AB` 继续采用既有双侧模板，`A` 或 `B` 只让指定侧由 TG 合作搬运，空字符串让每个 wave 直接加载两侧。新规则支持 FP16 RCR、整块、K 步长 32、2×2 wave、每轮一个 TileK、stagger 0、两侧 LD 均为 8 的倍数。峰值仍推导 6×8 个 TG、20 轮。混合路径分配双 copy、双 LDS，提前两块取数、提前一块写入，两侧均双片段槽。
- 直读 `fragment_depths` 是选择列表。可用 `["uniform","late_A","late_B"]` 分别搜索全等深、末 A 或末 B 单套，也可用 `[{"A":[1,4],"B":[3,2,1]}]` 明确指定每片独立深度。数组长度等于每 wave 的 M/N 重复数，深度在 1 至 4 之间，最大值须列入 `vgpr_buffers`。规则不匹配该几何即跳过。以 `stagger:[0]` 启用顺序 K。旧规则未声明此轴时保留原全套模型与旧冻结计划。
- 令 `t = q × (BK/sub_k) + sub`。深度 d 的片段用槽 `t % d`。首填装入 0 到 d−2，稳态进入 t 时可发出 t+d−1 的请求，须在上次读取该槽的计算发射后才能覆盖。d=1 表示本次现读。各片加载按 2 条 16 B/lane 计算，流量按该侧片段总数均摊。宏观依赖图区分可先算和需等待单套片段的两组输出，`acc_indices` 记录实际行优先编号，`acc_range` 表示分组后的区间。跨 sub-K 累加和释放按消费者建边。有限长度与周期校验分别检查等待、覆盖、存储轮转、每项输出和尾段。
- 每 lane 保留 8mn 个累加器、每片每套 8 个 VGPR、m+n 个地址寄存器。混合路径另加 5 个 LDS 地址和每 copy 槽每暂存片 4 个 VGPR，按 8 个 VGPR 对齐。单侧 LDS 字节数为 `2 × 32 × 32 × staged_repeat × 2`。分配后仍用快照判断资源上限及驻留能力。实际 ISA 尾段钳制的无效读、PC 和具体 waitcnt 不属于这里的有用流量上界。
- 覆盖策略给各存储族预留评估机会，若评估预算不足则报错。已评分候选按 wave 数、路径、LDS 槽、最大深度、是否非等深和是否方形分组。峰值组内取设计总排名最优项。输出仍按宏观模型排名排序，包含非同分项。此策略的目的在于验证不同机制，不能把模型排名当成最终实测排名。跨问题比较应按有效 FLOP/周期归一化。比较不同 M/N 时不能直接用 sclk/K 选全局赢家。

### 峰值目标和覆盖边界

详细口径见[写回物理空间与整核周期](#写回物理空间与整核周期)。

- 主目标是每周期有效算量最大。math_fraction 为 C/II，uncovered_cycles 为 II−C。资源效率 ResMII/II 达到 1 仍可能受带宽限制。计算占比达到 1 也只表示基于当前快照的计算吞吐已饱和。
- 同吞吐时移除算术组的持续时间、发射需求和累加延迟，保留原图中的跨轮槽复用关系、数据依赖、内存服务时间、发射、等待和同步。用同一周期求解器再求一次 II，即 transfer_cycles。transfer_pressure 为 transfer_cycles/C，越小越好。独立的 40 拍 VMEM 和 30 拍 LDS 若可完全重叠只需 40 拍，必须串行时为 70 拍。两者均能藏在 100 拍计算下，但前者有更大的搬运余量。这个反事实指标可超过 1，不能解释成实测停顿比例。
- 工作流默认的 --portfolio 按 --evaluations 预算遍历交接字典，跳过效率和耐心提前停止。核对 eligible_before_budget、attempts、legal 及 stop。Peek Perf 的全部覆盖和前沿规则仅在全局名义吞吐并列第一档内产生交接代表，按设计排序最多保留 8 个基础代表，显式布局对照单独计数且同样须并列第一。其他设计只保留评分与归档。独立大空间搜索仍受预算限制，可用 --sweep。当前预设未穷举片段深度向量、读写距离、交错 K 起点及所有 wave 网格。对同一结构只构造一份宏观参考顺序。不同实现使用不同图时不应合并。
- 内存假设以 DRAM 为默认。热缓存或特殊场景需明确标注。严格区分同址热测试和轮换地址测试。后者仍允许单次发射内的 A/B 共享与缓存。不同场景的时差不能直接用来调节硬件常数。

## 周期寄存器版本与调度余量

scheduler/lifetimes.py 对一个完整稳态周期计算，不使用首填和收尾。以 TileK 序号为 copy 标识，片段使用 TileK 序号乘子片数再加 sub。以每轮的逻辑跨度取模分组，将各操作位置减去其超前轮数乘周期长度，使不同轮次中属于同一逻辑版本的定义和读取对齐。按每个片段实际深度或 copy 槽数求同一物理槽下一次写入。使用实际累加单元索引集合展开分段消费，覆盖异构深度和 A/B 混合路径。定义、首次消费、末次消费、下一次覆盖须依次有序，首末消费允许相同。周期折叠区间包含两端并保留常驻累加器。存活峰值不得超过分配的数据槽。每个候选的 assessment.lifetime 记录逐版本区间、活跃曲线和最小间隔。间隔为参考宏操作数。相同吞吐和搬运压力时，先降低按宽度加权的紧邻复用比例，再优先有更多完整片段预算的方案，其次减少平均存活量。剩余预算不保证实际连续空间，物理分配与 WAR 仍由 ISA 阶段证明。

### 操作数布局约束与 Design 上界

Mode 2 相同的 FP16 WMMA 真累加，在不同 VGPR 起始位置上可以有不同的稳态吞吐。只读快照中三组独立采集的四链全因子数据，按相对位置 (B−A, C−A) mod 4 合并。每类的所有绝对位置平移和未参与分类的六链轮换源都必须在同一整数拍的半拍以内。保留原有 4-wave 标定和同一累加器的复用延迟，不将吞吐替换成依赖延迟。采集方法见 [硬件探针](../../../../hw_prob/gpu_sim_prob/README.md)。

统一乘积 IR 在匹配 ISA、wave 数、RCR、无 LDS padding 的条件下选择可满足的余数类。先按启动间隔，再按填充量排序。目标寄存器对齐到偶数。每个片段 8 个 VGPR，每份搬运 4 个 VGPR，轮换不改变起始余数。资源预算计算常驻的地址寄存器总数。直接路径每个片段一份，LDS 路径每个 K 包一份读地址，每个线程搬运包两份全局与写入地址。地址可填充向量间空位。初始化与收尾临时变量生命周期和片段错开。只有实际满足约束的路径使用对应吞吐，其他路径保留原始口径。

Design 只冻结相对约束和预算。ASM 生成物理映射，复核所有深度、地址、累加器位置及总数。该约束不消除 RAW、WAR、同步或任一资源下界。周期求解、搬运反事实及视图全部用同一组操作成本重新计算。稳态理论上界不代表实际混排时也能保持该吞吐。


### 单槽和无预取的依赖证明

单槽每次发布分两步完成。先等待复用同一物理槽的读者完成，多 wave 时加入组屏障。再写入、排空和发布，之后才允许新的片段读取。若 copy 深度恰好等于加载与写入的距离，写入后才允许下一份全局加载覆盖 copy 槽。不同侧按各自的片段提前量分组，只有位置一致时合并屏障。

预取深度为零表示本块所有输出单元已完成最后一组计算，再发起下一块的共享加载。事件坐标仍是 q+1，不能将其解释为在计算之前提前一轮。跨边界的 LDS 读取统一延迟到下一次发布后。首填裁剪负坐标，末次排空裁剪越界坐标。验证器独立从操作数、输出分组和槽深重建释放、写入、发布和等待关系，再做循环槽复用和有限执行验证。代价包含稳态反复发生的全部等待和同步依赖。

### 周期资源联合时间表

峰值比较有三个不同层次。各类工作量与循环依赖给出最短周期下界，按有效工作量换算为理论吞吐上界。其次尝试构造一份同时满足资源互斥和操作组依赖的时间表。最后只有在指定输入轮换及驻留下实测才可判断硬件效率。构造不改变评分分母，失败也不证明达不到峰值。

对计算占满上界的候选，`scheduler/service_schedule.py` 用整个展开周期 T 复核。操作组 i 从 xᵢ 开始，每条依赖约束为 xⱼ ≥ xᵢ + lag − dT，距离 d 由逻辑 TileK 坐标求出。链式计算、发射和同步按各自持续需求在独立通道上预留连续区间。对每一种搬运资源另设服务起点，不能早于对应操作组，全部服务必须在最早消费者之前完成。各通道的服务按给定次序互斥，末项必须在下周期首项开始之前结束。跨周期边保留完整距离。完全重复的相位允许先在短周期构造再展开，展开后仍按原图复核。

求解器保留参考计算组顺序，先传播最早和最晚时间，再按占用量安排各搬运通道，依次尝试按截止时间、释放时间及二者插值排序。最终安排发射资源。每次都重新求解全部已加入的约束。验证器从原始操作组独立重建依赖，检查全量服务、截止时间、时间范围、单通道互斥和跨周期首尾。证据保存在候选 `assessment.joint_service`。标记 constructed 时有完整时间表。unresolved 表示当前启发式在指定阶段未能构造。缺项表示未检查。峰值按稳态吞吐、整核单位工作周期和搬运压力排序，三者相同时优先已构造者。合成代表集为各 wave 类别保留一个名义并列第一中的已构造见证，必要时增加交接数。

时间表仅描述当前宏观模型。发射通道用操作组总服务量，允许计算单元与搬运接口并行，服务时间可为小数拍。不规定指令位置，也不证明实际混合发射、异步完成、硬件等待计数、跨 wave 偏斜或缓存行为。实际槽释放仍需独立 ISA 证明。

服务排队可以跨周期。发出请求的操作组必须在当前周期内启动，实际搬运起点上限由最早消费者的跨周期截止时间减去服务量决定。服务时间以未折返的绝对坐标保存，逐通道核对相邻区间及末项与下期首项，不能简单截断在周期末。安排每个新通道之前重新传播已保留通道的约束。除静态排序外，尝试从就绪集优先选择最早截止者，也允许为短时内即将到达的紧迫请求暂留空位。

### 扩展评估预算时的候选保留

统一合成先按 2 的幂补全本次所需父候选层级。完整层级用于枚举和去重，实际进入图验证及精算的数量仍以用户指定预算为上限。每层从短名单、超出均匀分配上限的混深父项和复用率优先项交错生成。等价结构取首次出现者。先覆盖必需的原始族和只有派生项可行的分组，再按层生成多样化代表，各层已选成员不随更高层的内部排序变化被替换。整个层级只来自本次硬件、配置和查询。

比较相同搜索域时检查较小预算的 ID 集是否为较大预算 ID 集的子集，也要核对近似剪裁、资源拒绝和同分代表。即使已评估集合嵌套，最终有限交接队列依然可以随优势方案及覆盖情况改变。改变种子派生上限、配置或硬件输入属于不同搜索域。

### 完整释放与按序服务的对照

对计算覆盖满额的设计，在相同周期上独立构造第二份 `assessment.conservative_service`。保持计算组的参考顺序，WAR 要求旧操作组的计算全部结束。在每一个搬运通道上，服务顺序必须与发出请求的顺序相容，允许排队跨越周期。不同通道之间不强加先后。验证器从头重建操作、依赖与服务，并独立检查请求次序及周期边界。两份构造都没有对硬件退休次序作事实断言，均不改变名义分数。普通 top-k 按未舍入分数降序。代表集排序时先比较名义吞吐，再在各同分组内比较搬运压力，按组首的相对误差 1e-10 合并数值噪声，同分同压力时优先保守构造，再看名义构造。合成代表中为每个有相应证据的波数保留对照。

### 连续 K 切片的寄存器补充窗口

`assessment.reuse_window` 适用于 K 切片依次执行，每个切片包含 m 行、n 列的完整外积，乘积按固定间隔 g 饱和启动。允许每个切片任意改变行列次序。令 N = mn。若新切片的前 r 个乘积使用 i 行 j 列，则 ij ≥ r。针对一类槽深 d 且最小读取时间至少 L 的片段，首先允许免费使用这一类以外的所有行列。仍须使用该类的 u 行和 v 列。旧切片必须完成这些行列关联的至少 U = un + vm − uv 个乘积发射，才能释放相应槽。即使这些乘积最先发射，最晚一个也不早于旧切片的第 U 个。新切片对应读取最晚必须在第 r 个乘积启动前完成。以启动为计时点，若释放需要 R 拍，则必要条件为

```
(dN + r − U) g − R − L ≥ 0
```

每个 i、j 取各个有效类别中最小余量，再对所有可能 i、j 取最大余量，最后对各前缀取最小值。未强制涉及某一类时放宽该前缀。对每个片段采用所有轮次中最短的读取时间。分别取 R 为一次发射时间和一个完整乘积间隔，后一项只约束更严格的假设。若余量仍为负，任何满足上述切片顺序的无间隙排列都无法覆盖这个窗口。正余量并不保证带宽、发布和释放可同时满足。跨切片交错会改变证明前提，因此此诊断不能作为全局剪枝依据。

### 周期依赖下界加速

差分约束仍由原求解器复核。先从最大组跨度开始，对超出当前周期的路径累计时延 L 和跨期次数 d。路径末尾还需本组跨度 s，故周期至少为 (L + s)/(d + 1)。前驱成环时，沿环累计 L 和 d，周期至少为 L/d。零距离环在建图时已经拒绝。只用这些数学下界提升二分起点，未能找到更强下界时保留完整的剩余二分区间。服务量和截止时间约束仍需独立检查。临界链的微小数值差异不应改变同分处理，吞吐和搬运压力都以组首为基准比较，避免逐个近邻合并形成误差链。

### 跨切片的片段读取

增加合成轴 `leads` 的 `boundary` 选项。对每种输出分组，从最后一组逐步向前收集仍在使用的片段。剔除任一轮换相位首组必需的片段后，产生一组逐步扩大的延迟读取集合。每一相位使用相同的延迟集合，避免变换周期中的读数量或漏读。没有按特定矩阵大小、数据流名称、指令包、历史排名或指令顺序选择片段。仅选择 boundary 时，只产生采用本轮读取的派生项。

延迟读取用片段提前量 0 表示，它在本切片的第一个计算组之前发起，第一次使用该片段时仍须依赖相应读取完成。其他片段保持原有提前量。直读 VMEM 不变。LDS 一侧只有在原提前量为 1 时允许混合 0 和 1，因为向下一个 TileK 发布之前必须排空本块所有读者。若提前两片发布，最后一片的本轮读可能位于发布之后。每侧发布提前量取该侧最早请求的提前量。单槽还要先释放旧读者。验证时按物理槽深度找到所有旧消费者，不允许延迟的读取绕过 WAR、LDS 发布、读完成或消费者检查。此变换仅改变宏观组和跨轮依赖，不生成 ISA 穿插。

为了避免优质父项在生成片段方案前就被挤出，资源初筛新增 `refill_frontier`。按覆盖组、数据路径、TileK 和片段槽深保存容量允许的短提前量父项，比较每 wave 和每 TG 的乘积复用、加载到写入之间的可用时间、copy 轮换时间以及寄存器和 LDS 占用。初筛只分配探索机会，合成项仍须经过完整的生命周期、物理分配、依赖图和全部场景评估。保留按原估算和纯复用率产生的其他父项。生成候选时把是否包含本轮读取作为独立机制维度，避免只保留提前读。

### 同步与等待的保守敏感性检查

从 `blocking-barriers-and-explicit-waits-v1` 起，完整释放对照还按两项更严条件重新构造。屏障期间同一工作组不能继续占用发射通道，其他已发请求的搬运和计算服务仍可继续。每个抽象等待组都在满足前驱之后预留一次工作组发射所需的时长。未合并冗余等待，所以仅用于检查结论对控制开销的敏感性。它没有预言编译器将发出多少等待指令，也不编排指令。

如果周期首个计算组的某个等待只依赖前期请求，可在前一周期末支付它的发射成本。将该等待及它的输入引用共同平移一个周期，消费者引用不变。新图中请求到等待的周期距离减一，等待到消费者的距离加一，物理请求、消费和环路总距离不变。若有任一同周期前驱，禁止这一平移。复核时必须按证据版本重建操作组，旧的无版本对照仍按原假设验证。各阶段都不改变名义吞吐和搬运压力的定义。即使在保守条件下构造成功，仍未证明具体指令中的计数器值、DEPCTR、异步退休及多 wave 行为。

### 两侧独立的在途深度

`synthesis.json` 的 `interior` 提前量在一个操作数经 LDS、另一个操作数直接装入片段寄存器时使用。它要求允许 seed 环、seed 及 minimal 深度和重复相位。依次对每个可行的最大深度 d > 1，给直读侧分配 d 代，每次请求提前 d − 1 个切片，给旧槽释放保留一代间隔。LDS 侧只需一代，先试提前一个切片，若也允许 boundary，则加入在本轮装入末用较晚片段的对照。两侧交换角色时完全相同。所有操作组来自当前搜索轴许可的外积划分，优先尝试较短的释放组。标量 read_lead 仍表示按一个 TileK 切片数封顶后的最大提前量。具体跨块距离取每个片段自己的提前量。该机制补充原有分区、统一深度、非对称环、直读与双侧共享等选项。

初筛新增 independent_frontier，按分组、路径、TileK、片段最大深度和 copy 槽数，保留允许两侧独立占用的父项。寄存器占用只在 LDS 侧扣除不用的多余片段代，不能减少累加器、copy 或地址需求。比较 copy 与直读片段各自复用时间的较小者，再比较加载至写入与直读至计算间隔的较小者，以及复用和资源成本。父项只用来派生新图，最终全量验证不变。探索默认预取范围从 0 至 3 扩展为 0 至 6，允许独立给两侧提供更多在途请求。可通过 --prefetch-tiles 覆盖。该预算边界不代表已穷尽硬件允许的所有驻留组合。

评审时还要查看物理轮换周期。以 TileK 为单位，取每轮 TileK 数、各侧 LDS 槽数与 copy 槽数，以及逐片段的 d/gcd(d, 每块切片数) 的最小公倍数。超过实际块数时，完全展开的物理模板可能没有一次完整的周期回跳，需检查静态体积和时序测试工具对主循环的识别。不能用这项开销替代稳态吞吐目标。

### 固定计算顺序下的必要服务区间

检查保守时间表时，将依赖、跨期距离和参考计算组先后关系固定，暂时撤掉各搬运通道的互斥。向前、向后传播差分约束。每个服务任务的释放点取所属操作的最早开始，截止点取所有直接消费者最晚开始的最小值，并按跨期距离还原到同一坐标。给定区间 [a,b]，完全落入区间的任务必须在其中完成，服务量之和不能大于 b−a。只需从候选释放点向后扫描一个周期内的各截止点并与全周期平均量比较。超过一周期的区间缩短一周期，每个周期任务至多损失一份需求，去掉的部分不超过周期总服务量。相同截止时间的任务应合计，跨界区间不能简单截断。测试用小整数时窗暴力枚举三个周期对照。

诊断 `conservative_service.demand_windows` 中每个通道给出工作量、时长和必要占用率。start 为空表示全周期平均值已经最紧，跨周期的末点可能超过周期长度。超过 100% 可否决该计算顺序与物理槽配置下的目标周期，不能否决其他排列。没有超限不代表已经能构造。若固定计算顺序本身就没有合法起止时刻，不提供该项。

对保守构造成功者，`sensitivity` 先记录原见证中每类操作到其直接消费者的最小依赖余量。这一数值不包含资源互斥，不能解释为任意延迟的容许上限。再对每类操作分别增加一个工作组发射时间单位，保持目标周期不变重新求解和验证。搬运操作增加就绪延迟，屏障和等待增加持续及发射占用，LDS 另行单独增加共享通道服务量。各项独立，均可构造不意味着同时扰动仍有解。报告记录构造成功或启发式受阻的步骤。全部结果只用于审查，不替换硬件快照或模型分数。

### 物理周期与资源代表

在统一乘积图上按上述最小公倍数计算 `assessment.rotation_tiles`，单位为 TileK。该值描述寄存器、LDS 和计算相位共同回到初态的周期，不是逻辑计算量、循环次数或吞吐分母。合成代表集先保留原有覆盖，再对每个 wave 数，在保守构造成功的最高吞吐组内比较三个最小化目标，即重叠后的搬运压力、物理轮换周期和 VGPR 估算数。若另一点三项均不差且至少一项更好，该点被支配。每个非支配点保留一个最高排名的实现。数值压力沿用名义同分的相对容差。新增项需要完整的真机准入，不能因为某个几何相同而复用回执。

### 不同环容量的预算覆盖

独立在途深度的候选同时按 wave 内片段复用和 TG 共享两个方向筛选父项。先比较可复用窗口和有效加载提前时间，再各自优先比较这两个复用指标，取并集并去重。同一槽容量下，最大化其中一项可能淘汰另一项更好的几何。派生后还要在已有的机制组内按每侧实际 copy 槽数组合保留备选。将该队列与原复用代表、剩余候选交错分配预算。没有改写用户配置，没有越过容量、路径、深度、相位、分区或评估上限。优先级只用于分配有限预算，额外候选仍然需要图验证和全场景精算。

同名义吞吐、同搬运压力且构造证据级别相同时，优先选择至少能完整轮换并进入下一轮的方案。物理周期较长的非支配点仍允许进入对照。三轴非支配点存在多个同值候选时，先看有无独立扰动记录、能否全部重建，再比较各通道最紧必要区间的最大占用率，最后采用已有排名。不同成本点间不使用这些诊断改写压力。

单槽 LDS 需要先排空旧读者并完成跨 wave 释放，然后才能写入和发布。多槽 LDS 可以使用上一轮发布保护对应的旧槽。即便 copy 容量相同，二者的依赖路径和同步次数也不同。因此父项的独立深度前沿和派生项的容量队列均保留这一区别。多槽中的具体槽数继续由合法配置、可用容量、提前量和精算选择。

### 独立物理槽下的搬运压力下界

`pressure_floor` 是生成和排序之后的独立检查，不向调度器提供候选。适用范围为按 16 字节打包、无 padding、布局已标定的完整 FP16 RCR 外积，存储分配遵循现有独立累加器、地址向量、copy 和片段槽契约。采用首选的 wave 数、指令启动间隔和硬件快照，把工作组沿 M、N 的整数因子分配全部展开，放宽配置中的几何、深度、槽容量和分区限制。缺少相应布局或读写标定时省略。不能外推到跨操作数寄存器复用、直接写入 LDS、不同向量宽度、其他运算符或不同硬件。

设每 wave 计算 m×n 个乘积，单个 K 切片的计算时间为 mng。以 VGPR 编号上限为约束，累加器至少占 8mn。直读侧有 r 个片段，取最浅物理深度 d，则片段和地址至少占 r(8d+1)。一个片段的相邻同槽装入之间有一次完整读取和消费。即使移除计算成本，也有每个切片至少 Tread/d 的依赖下界。直读每 lane 有两次 16 字节请求，计入最短发射到就绪时间。

对走 LDS 的一侧，假设只保留一代片段。令 TileK 有 k 个切片，该侧工作组行列数为 e，线程数 W，最少每线程需要 p = ceil(2ke/W) 个向量包。若有 c 个 copy 槽，最少需要 8r + 2k + p(4c+2) 个 VGPR。每次复用必须先完成全局加载再完成 LDS 写入，按切片平均有 (全局首请求延迟 + LDS 写完成延迟)/(ck) 的下界。全部 LDS 侧的读写服务量需串行合计，按无冲突、每字节最低服务时间计算。每个切片的搬运周期至少为两侧依赖下界和共享 LDS 服务量三者的最大值。除以 mng 之后在放宽域内取最小值。仅直读时该式与 k 无关，计一个代表。否则每侧每切片至少占两个地址向量，故用剩余 VGPR 数可以给 k 枚举设定有限上界。

此下界不计发布、同步、额外地址计算、缓存带宽、部分等待、LDS 容量和其他就绪限制。放宽域里并不保证存在能生成或能执行的对应流水。报告中的百分点差表示该结构族继续降低模型压力的最大可能空间，不能当作真机可提高的 TFLOPS。测得更快的其他寄存器分配或数据流必须重新检查上述前提。relaxed_cases 为放宽后被计数的资源组合数，不能视为完整候选数。

### 按物理复用窗口为候选分组排序

同一外积有多种消费顺序。对片段 j，令其物理槽深度为 d，每个 K 切片计算 P 个外积单元。在每个相位中按组长度累计位置，F 为包含该片段的首组起点，E 为末组终点（不含）。不假设组内消费次序，释放到下次复用之间完整独立计算量为 dP + F(next) − E(now)。片段以切片轮换，相位以面板轮换，因此 next 跳过的面板数为 floor((切片偏移 + d) / 每面板切片数)。按所有片段和相位的窗口升序构成向量，优先提高最小窗口，再比较后续窗口。

合成在内部预取提案同组宽比较、覆盖分层同分比较时采用该向量。它是预算内的顺序启发式，没有排除反向遍历，也不推断发射时间、屏障成本或 ISA 顺序。真实可行性仍通过完整依赖图、资源、周期代价和服务时间表检查。转置计算图的窗口应相同，但不同工作组网格与扫描方向仍可能带来不同缓存需求。

### 峰值合成的工作组扫描方向

在反推问题尺寸的 Product 搜索中，`search_space/synthesis.json` 的 `grid_orders` 列出工作组编号递增时可优先移动的坐标。默认比较 N 与 M。旧配置缺少此字段时保留 N。仅改变 TG 编号和输出块坐标的映射，矩阵、6×8 输出块网格、wave 排列、K 步及工作量不变。固定问题和未转入 Product 的原始项沿用其自身配置。

在访问宽度与读作用域已知后，逐方向调用同一套 global_paths，以每个 TileK 的 A、B 流量计算各层通道所需周期，不因分组而重复计面板。先比较最忙通道，再比较各通道服务量之和，完全相同沿用原方向。最终方向在验证与摘要计算前写入 Tile 和 IR。候选索引 traversal.services_per_tile 同时保留各方向的各级通道周期。每个结构只对所选方向执行完整周期求解，扫描比较不算成两份独立的稳态评分。该决策仅针对名义快照，显式限制单一方向可做对照。

同一 SA 内相邻 TG 同时访问相同面板是局部共享假设。分派顺序、跨工作组相位、缓存行驻留均有不确定性。L2 读服务量下降不能作为显存吞吐或真实加速的证据。实测仍使用输入轮换，比较时应同时检查缺少局部共享的反事实。

若先保留一个共享通道的可行顺序导致后续通道无法构造，调度器会撤销整轮通道预留。依次尝试按最晚可启动时间排列（区别于完成截止时间）、先预留发射再排其余通道。每次均从同一张图和相同周期出发。额外策略仅在原方法失败时尝试，成功后用同一个独立验证器复核全部窗口与回环，证据中记录 calendar_policy。数学顺序和初始窗口本身无解时不重复排通道。全部失败仍只是未构造，不作性能惩罚或不可行证明。

### 局部缓存共享敏感性

峰值合成的 Product 在名义计算满覆盖且保守构造通过后，额外生成 independent_panels 对照。唯一改变是令同一 SA 内跨 TG 的面板在本地各计一份需求。保留同一 TG 内的访问作用域、实际 SA 大小和容量、物理地址、跨 SA 唯一面板、缓存带宽与 K 步。GL2 及其后仍按真实面板身份去重。若上层容量不足，额外请求也可能传到下一层。这不是冷缓存测试，也不保证覆盖所有缓存行失效、工作组错位或并发不足的情况。

使用该对照重新求周期和搬运压力。若仍满足原周期，再构造独立的完整释放、按序服务时间表，包含显式等待与屏障，不重复执行逐项扰动。按 independent_panels(profile) 恢复对照参数并用原周期和 conservative=True 回放。原周期不足和未构造分开记录。对有两份保守构造的各波数最高吞吐组，保留名义压力与独立面板压力的非支配点，每个代价点一个代表，不改变原名义排名和其他代表。两套压力均为反事实服务时间相对计算时间的比值，不是实测停顿占比。

### 先在覆盖组内组织父项，再平衡组间预算

不同 wave 数的服务周期、复用窗口不能直接按绝对值竞争同一段候选前缀。对启用合成的搜索，设预算 E、声明的组数 G，父项层宽取不小于 ceil(E/G) 的最小二次幂。普通父项与可派生的资源超限父项分别保留各机制的首次机会，剩余名额优先给已有条数最少且还有候选的组。无候选的组保留覆盖报告，不占用有效名额。

每组独立轮转资源超限、片段复用、边界补充及独立深度等来源，再轮转组。普通与额外父项在组内配对，对本组的父项序号划分倍增层级，不能拿全局序号切断组内前缀。每一层先满足仅派生可达的组，再按各组已选派生项数补齐，最后补普通项时计入该组已选全部项。某组耗尽则其余组继续。父项层宽属于剪裁过程，不是已评分数。原始候选和派生候选继续共用同一总评分预算。

检验方法为固定同一域，对比各波数独立搜索及等额联合搜索的语义 ID、代价和时间表。预算不可整除、机制最低覆盖不同、组耗尽或候选仅派生可达时，单独解释有效配额及差异。不能用独立结果回填或指引联合生成。

### 搜索物理短周期

Product 候选即使使用相同的数学分组与片段深度，也会因 copy 容量与 LDS 槽数的公倍数不同而产生不同的展开长度。令一面板内的切片数为 S。深度 d 的片段跨面板前进 S 次，因此其回到原槽需 d/gcd(d,S) 个面板。将所有片段的返回间隔与每轮面板数、两侧各自的 copy 数和 LDS 槽数取最小公倍数，得到全部物理映射的首次重复位置。候选提案与最终 IR 使用同一函数，单测用枚举逐个位置复核。

在分层预算内保留各机制的复用首选与各容量的覆盖。若同类备选存在更短的物理周期，在其余变体中穿插最短者，按实际候选去重。周期长短不直接换算为发射拍数，也不会作为判定流水非法的理由。最后仍需完整依赖、周期吞吐、服务构造与资源评价。逻辑轮数少于物理周期时，必须另外核实生成器实际使用的静态代码长度和计时起止位置。

### K 相邻面板的缓存行敏感性

沿连续 K 方向读取时，一个缓存行可能横跨多块面板。名义模型在缓存行与面板长度的公倍数内求总行数再均摊。separate_k_lines 假设每个 TileK 都要重新访问其覆盖的完整缓存行。对齐整块、行距为缓存行整数倍的连续输入，单行面板长 B，缓存行长 L，令 g=gcd(B,L)，一个偏移周期内每面板平均覆盖 B+L−g 字节。这里的“单行”是一个 A 行或 B 列。整周期单元测试直接枚举每个元素所在的行号，对照逐面板求和与行号并集。非连续访问保留原有面板估算。

separate_both 同时取消同 SA 内跨 TG 共享和相邻 K 面板复用。每个情景独立求周期并检查名义周期能否构造保守服务时间表，使用 scheduler.locality.scenario(profile, name) 重放。每个波数组分别保留名义压力与各情景压力的二维非支配点。名义排名不变。不能把两个独立变化量直接相加，各层服务可能重叠，也可能切换瓶颈。

完整缓存行搬运是压力测试的边界假设。硬件可能合并请求、分扇区传输或在层级间复用。不能由此推断实际缺失率、缓存驻留、每层实际读取量或理论不可达。需要实测时应分开控制每次读取宽度、行内偏移、相邻面板间隔、工作集和 TG 访问顺序，核对各层请求与传输，不能用单个 GEMM 的耗时反推校正系数。

### 跨片段共用物理寄存器

streamed 扩展对一侧的一代 LDS 片段试排共享槽，另一侧可以是任意兼容的直读或暂存路径。记录 fragment_pools，每条为操作数、容量 P 和逻辑片段排列。每个逻辑片段仍按 K 顺序定义、消费一次。令 F 为该侧片段数，r 为片段在排列中的序号，u 为从 0 起的 sub-K 序号，物理槽为 (uF+r) mod P。先前与下一位槽主分别由 uF+r−P 和 uF+r+P 对 F 作带余除法得到。每个面板有 S 个切片时，该侧物理轮换周期为 P/gcd(P,FS) 个面板，需与其他环和面板相位取最小公倍数。

候选来源是外积单元的首用和末用集合。先按首用排序，再枚举小于 F 的正容量。任一相位同一槽内旧片段的最后一组必须排在新片段首次使用之前。任一相位首组所需的片段都提前到上一切片准备。上一切片已释放的其他槽可在本切片起点填充，本切片末用后释放的槽则在对应操作组后填充。在最后一个本地读发出前不允许发布下一片面板。单槽仍需额外的读者排空和跨 wave 释放。共享该发布屏障的其他操作数不得抢在发布前读取。此规则是可构造的子空间，不能推出未生成的容量不可行。

对每次覆盖生成到旧槽主全部计算消费者的 WAR 依赖。验证器用线性编号反推槽主，独立检查每次定义、使用、释放、覆盖、屏障和所有 K 累加。逻辑片段编号不能代替物理槽的版本检查。周期活跃区间终点按实际下一槽主计算。资源估计使用 P 而非 F，片段地址及副本地址仍按实际需求保留。独立槽放宽下界和逐片段独占深度复用诊断不适用于共用槽，不将这些诊断转用于新契约。

### 共享槽分配

完整外积中，若本侧两片的消费区间不重叠，另一侧的每片必须同时与两个区间相交。没有重读时，另一侧所有片段都跨越这两个区间之间的切分。因此单次消费每个外积单元、每片只读一次的模型可先将较长的一侧放宽到一个槽，另一侧仍需完整一套。这个放宽只用于剔除必然超限的父项。独占预算溢出但收缩后可能可行的父项有单独来源，不能直接进入评估。

对每个输出分区，按首相位各片的首次和末次消费生成顺序表，枚举深度为一的 LDS 侧从少一个槽到仅一个槽的分配。每个相位的首组必需片提前准备。其余片在当前子切片中读，最早在前任末次消费后发起。若槽内上一片仍有消费者、发布后仍需读旧 LDS，或相位变化后首组不再能预装，就拒绝分配。独占侧保留原提前量。同一组内的消费者按可能同时存活处理。没有覆盖重读、非循环映射及任意置换。

对侧 x，片段数为 L，顺序表位置为 r，连续子切片号为 u，槽数为 S。使用 `(u*L+r) % S` 定位槽，以 `divmod(r±S,L)` 反算前后所有者与子切片偏移。一个 TileK 有 H 个子切片时，共享槽物理周期是 `S/gcd(S,H*L)` 个 TileK。静态展开还须取各侧、阶段和搬运环周期的最小公倍数。独立验证从每个累加单元的真实使用和物理槽反推生产者，核查回边、屏障、端点、生命周期和所有残余轮次。后端从冻结的 fragment_pools 生成实际分配。未分组与分组使用相同的打包宽度登记标定需求。

每个父项的前 N 个逻辑结构分别展开允许的物理轴。物理变体去重后共享同一评估预算。原始及派生、不同波数的保护仍然生效。共享变体在剩余队列与独占变体交错，按节约槽数、侧、TileK 和逻辑深度分组轮转。优先考察 LDS 复用有间隔、全局读槽及本地槽从末次消费到下次消费有更多独立计算的方案。窗口由各相位累加单元数推导，只影响采样顺序。所有分配仍经过相同的资源、依赖、上界和服务时间表核查。每种波数和访存路径保留各共享侧最靠前的保守构造。旧配置省略 allocations 时只展开独占形式。

从计划重建流水时，按每个缓存对照重新计算吞吐、周期、搬运压力和 L2 服务量，并用该情景的硬件假设和名义周期回放成功的保守时间表。若对照周期已变长，必须声明未尝试原周期证明。新合成计划将需要核对的情景列表冻结在模型参数 locality_cases 中。旧计划只校验实际保存的情景。损坏或丢失的时间表不能通过改用名义带宽完成核验。

### 共享侧的搬运压力下界

合成配置允许 streamed 时，pressure_floor 使用 `one-staged-pool-packed-fp16-rcr-v1`，覆盖独占和单侧紧缩。完整外积、每片只取一次、整块无填充、已标定计算间隔及 FP16 RCR 打包约束不变。先将两侧的槽数之和放宽到 min(M 片数, N 片数) + 1，按此界遍历几何、深度及 copy 容量。设独占方案超出寄存器上限的数量换算为至少要省下 D 个片段槽。可共享侧有 L 个逻辑片段，D 必须小于 L。在零计算时间的图中，每次从 LDS 读取到最早就绪之前，其目标槽都不可供下一片覆盖。若一次最短占用为 T，则每子切片需要至少 L×T 个槽周期。可用槽至多为 L−D，故周期还应不小于 L×T/(L−D)。两侧都可选时，取较大的 L 得到较宽松的必要条件。此条件和已有通道、复制环、直读约束取最大值，不能相加。

这只给出下界。它没有证明此几何下可以实现理想的片段释放顺序、跨工作组共享、对齐余数和无停顿屏障。独占配置仍用原假设，独占下界不可用于真正的共享候选。提取候选时需按原假设和该候选标定重新推导。

### 多情景代表

分别保留名义压力与各对照压力的二维前沿后，还要在名义及全部对照都有原周期保守构造的候选中，按 wave 数分组，取最高名义吞吐组。分别以名义压力、每种对照的搬运压力、物理轮转周期、VGPR 为最小化维度保留非支配点。压力用同分容差分组，避免浮点尾差产生虚假权衡。相同坐标优先保留独立扰动重建成功、局部需求较低的方案，再按模型排序决定。未成功构造的方案不能进入该前沿，仍可由其他覆盖规则交接。不能将每个情景都有一份可行时间表解读为同一个固定发射顺序在所有情景都可行。

### 连续发射的附加必要条件

`pressure_floor.continuous_math` 只分析持续满发射的方案。如果一侧所有片段只剩一个共用槽，则每个乘积单元都依赖该槽。相邻所有者切换时，最早也要在前一个所有者的末次源读取之后才能覆盖。新 LDS 片段要在首个消费者之前就绪。即使允许旧源在发射瞬间释放，只要最短读取时长超过计算发射间隔，就不可能连续满发射。此推导允许完全隐藏其他指令，不依赖具体消费顺序。它不能排除低压力但未满发射的方案，不能外推到允许额外暂存、预读后搬移或者寄存器重命名的新实现。原始无条件下界也保留。

统一 Product 合成可用 `--vgpr-buffers` 显式指定大于四的逻辑片段深度。依靠真实占用预算、冻结的最大深度与版本检查准入。独立旧式片段模板的单片配置上限并未改变。更深预取可能扩大代码周期，不能默认视为更快。

### 固定时间表回放

`assessment.common_calendar` 先核对所有情景的目标周期。若有一个情景的上界周期已经变长，则不声称它能保持原周期。否则依次取名义保守构造和各情景已构造的保守时间表，在包含名义配置的每个情景下重新生成服务量、延迟、控制指令占用和依赖，保持候选的操作与各服务起点不动。sources 仅保存能通过所有回放的来源标识。提取时从原时间表重验。该机制只测试已有构造，未解不等同于不存在统一解。统一解也只适用于 Design 的宏操作，不证明 ISA 可以原样实现。

共享槽的额外父项按操作数、TileK、深度、实际 LDS 环容量、copy 容量和片段提前量分开保留。即使独占估算同样超限，两种提前量可产生不同代数的直读侧，两个不同容量的 LDS 环也可能与片段槽形成不同的轮换周期。在复用条件相当时，优先有独立加载至写入间隔的父项。共享子项比较全局与局部槽补读间隔后，再比较可否提前加载、是否需要单槽释放屏障。保留零提前量和单槽的可选性。

### 物理面板的补充采样

在共享片段的普通队列旁，为各 TileK 和片段深度另保留一个局部性对照的候选入口。先按矩阵主序、步长、实际缓存行和面板宽度推算单个 TG 在没有面板间复用时的 A/B 读量。以每个 WGP 的 L2 带宽和计算发射间隔比较该读量与计算时窗。只有标定支持当前波数、操作数布局、指令和填充方式时才使用相对余数类，否则使用原吞吐模型。补充队列优先有读取空档、全局加载早于发布且两侧面板总读量能放入时窗的结构，再比较搬运余量、复用时间和物理周期。

这项估算不考虑所有 wave 重取和缓存容量。它只决定补充队列的顺序，不会剔除原有队列的结构。两条队列交错去重后共享评估预算。精算依然从 IR 使用实际访问范围重建层级流量、依赖和资源需求。显式限制搜索轴、缩小预算或取消复用时，必须重新核对候选覆盖。

### 共享分配的两种复用尺度

设每个 wave 负责 m×n 个输出片段，TG 在两维各有 u、v 个 wave。若所有片段都只取一次，wave 内每个输入片段对应的外积数为 mn/(m+n)，整个 TG 的相应量为 (mu)(nv)/(mu+nv)。当 u、v 不相等时，两种指标对几何的排序可能相反。前者反映片段寄存器的复用，后者描述面板共享的潜力。两者都不能代替实际访问量和时间表证明。

对可能通过共享片段槽消除寄存器超限的父项，在每个物理分组分别保留两种优先顺序的极值。TG 队列仅接收 wave 队列没有的父项。两路各自在覆盖分组间轮转，按同一预算层级展开。只有共享分配的子项可以通过这两个入口参与评估。去重后保留首次来源，来源仅用于分配采样机会，不进入 IR 或精算。两路分别比较物理面板开销和补读窗口，和其余分配方式轮转，共用原有评估预算。这样能避免同一 TileK 和片段深度的两个极值在精算前互相淘汰。此处只保留端点，不能保证覆盖两者之间的全部取舍。

检查 automatic.coverage 中的 streamed_frontier、streamed_grid_frontier，分别为第一路和第二路新增的父项数。streamed_grid_pool 是第二路首次提出且进入精算的子项数，包含在 streamed_pool 内。小预算可能只覆盖第一路，任一路的父项数量都不代表合法子项数量。

### 完整向量包的分组服务与回放

整块面板的发射和通道占用若必须各自连续，可能无法穿过一连串短补读窗口。总需求小于周期只说明平均带宽足够。在计算顺序可行但整体服务求解尚未成功时，可对已有 TG 面板尝试更细的宏观服务组。先试仅分 LDS 写的 `whole-pack-writes-v1`，再试同时分全局加载及 LDS 写的 `whole-pack-transfers-v1`。已有整块证明保持不变，计算顺序本身失败时也不以分组掩盖。记录在每份成功证明的 `panel_policy` 中，缺省沿用原整体服务。

- 一包为 wave32 下整个 TG 按当前访问向量宽度同时搬运的字节数。要求面板能装入整数个完整包，发射计数与包数乘 TG 发射轮数完全一致，访问的 K 长度也能整分为计算切片。尾包、部分 wave、wave 私有读取和非均匀访问不作此拆分。
- 有 P 个包、S 个 K 切片时，第一轮按 gcd(P,S) 分为等长连续包组。若仍未解，按不超过 S 的最大 P 的因数分组（bounded-factor），最后允许每个完整 TG 向量包独立成组（single-pack）。每种粒度都先尝试只分写，再尝试加载与写同时分组。重复的图只求解一次。例如 P 与 S 互质，仍能按 P 自身的非平凡因数或独立完整包分组。每组的地址可以覆盖多个 K 切片。组数不代表一个组恰好负责一个切片。每组发射量及每条通道的工作量按等分计算，分别计入从组末次发射到就绪的延迟。原面板总发射量与各通道总服务量守恒。
- 每组继承全部原始前驱。后组在前组发射结束后才可发射。所有直接消费者按原依赖性质等待全部组，含周期边界另一侧的发布、复用和等待。保持原 copy、LDS、VGPR 容量及寿命，不能据此提早复用某一部分。没有放松屏障和控制预留。
- 回放从冻结 IR、硬件和策略重新构造包数与完整图，逐项核对服务量、键、交叠和周期边。保守需求窗口和扰动测试在同一张分组图上完成。四情景重放固定分组与开始时间。分组仅用于证明宏观时窗可行，不修改吞吐上界、名义搬运压力和物理 IR，不生成 ISA 顺序。实际穿插和计数器等待仍由后续阶段独立求解并真机确认。

### 服务证明完整性

新合成计划在快照内声明 `periodic-service-evidence-v1`。在排名之前，将物理 IR 摘要与网格遍历、物理周期、联合与保守服务证明、三组局部性对照和统一时间表检查一并计算摘要，写入归档成员的 `service_sha256`。排名和候选选择理由允许后续填入。提取成员时沿用冻结值，不能从编辑过的索引重新签发。

重建时先核验完整性，再从 IR 复算费用及重放证明。适用时，即使检查结果为未解或因周期超限而未尝试，也要保留结果。旧计划不包含该声明和证明摘要时仍可按旧格式重放。摘要用于发现遗漏、错误替换和归档漂移，不能代替依赖验证或硬件校验。

### 取消两种局部共享后的 GL2 必要带宽

`pressure_floor.continuous_math.separate_both_gl2` 只适用于连续满发射的完整 FP16 RCR 外积。固定采用对应候选的计算间隔、波数、物理容量与标定。每个逻辑片段只读一次，沿用独立的累加器、直读地址、整面板 copy 和 LDS 读写地址。允许混合深度和单侧池化，不限制几何目录。此诊断只输出下界和放宽案例数。不能作为候选输入，也不能用来拒绝未证明连续满发射的设计。

设一个 wave 内有 m 行、n 列片段，计算发射间隔为 g，每个子 K 有 mn 个乘积。若行片段用 S 个物理槽，列片段由全局直读，在首次使用第 i 个不同列之前最多完成 iS 个乘积（i 从零开始）。此时每个已用行都还要与尚未出现的列相乘，因此这些行都必须存活。倒序应用同一论证，可界定每列最后一次使用之后的乘积数。把首用之前与末用之后两端求和，所有列的平均首末间隔至少为 [mn−1−S(n−1)]g。其他切片的插入只会增加所占时间。单列还至少跨越 (m−1)g。

再加上直读最短就绪时间 T，每列的存储银行数至少为 ceil((T+(m−1)g)/(mng))。所有列的银行数之和还需达到 ceil(n(T+[mn−1−S(n−1)]g)/(mng))。按完整循环求和，因此允许不同列、不同相位的寿命不等。忽略末用后释放开销。对称地交换两侧。若两个操作数都走 LDS，因完整二部外积的寿命交叠，至少一侧仍需同时保存全部片段。若读取就绪慢于计算发射间隔，有多个片段的一侧至少需要两个共享槽。

以每个输出 16×16 片段所需 8 个累加 VGPR 为界枚举 wave 几何和 TG 分解。每个直读片段保留一个地址，LDS 侧按至少一套整面板 copy、每包两份地址及每 8 个 K 元素一份读地址计算。忽略对齐、额外环、容量和屏障，只得到必要条件。按整组实际行数 a、b，取消 SA 内 TG 共享及相邻 K 缓存行复用后，每个 TileK 至少请求 (a+b)max(行字节数, 2 TileK) 字节。这里的行字节数指缓存行大小，矩阵行跨度需至少为一行缓存。每行读量达到一行缓存后，按有效字节计的压力不再降低，最少存储也不会减少，因此更大的 TileK 无需继续展开。按快照 GL2 全芯片带宽换算每 WGP 服务周期再除以相应计算周期。

此下界不能用于名义共享情景、不同打包或跨面板部分复用 copy 和地址的实现。即使同一时间表恰好达到下界，也只说明在该放宽范围内进一步减少这一项压力没有空间。减少等待、缩短物理周期、改变存储契约或改善实际发射仍可能提高性能。

服务摘要通过后，还要从冻结 IR 的实际环、片段槽与切片数重推物理周期。峰值 Product 必须按搜索配置声明的网格方向重算每个方向的各层流量和优先级，再核对选定方向、保守控制策略及应有的局部性证明。是否检查由问题模式和物理 IR 决定。修改评估记录后同步重算摘要也不能跳过这些核验。

### 整行平移复用 LDS 写地址

新合成计划使用 `store_addressing=xor8-row-translation-v1`。仅在已标定的打包外积布局生效，冻结的 `operand_layout.store_period` 是地址周期，单位为 TG 向量包。它和 TileK 轮换周期是两个独立量。旧计划不声明时按每包独立地址处理。

设每行有 C 个 16 字节块，TG 有 T 个线程。第 i 包的线程 t 对应线性块 iT+t。P=8C/gcd(8C,T) 满足 PT/C 是 8 的倍数。相隔 P 包，块的列号相同，行号相差 PT/C。因此低三位 XOR 打包不受平移影响。对每侧有 Q 包的数据，只需 min(P,Q) 个 LDS 写基址。第 i 包使用第 i mod P 包的地址向量，将行差乘 16 并入该槽的 LDS 字节立即数。尾包仍按本包有效线程掩码执行。全局地址、LDS 读地址、copy 寿命、槽轮换和服务量不变。

物理准入和资源重建按压缩后的真实地址数。提案同时保留两种资源约束下的候选，防止地址节省改变原先需要共享片段槽的候选覆盖。对通过平移才可能满足独占存储要求的父项，按覆盖组单独轮转，独占子项优先有加载提前量的短物理周期和较高复用，再比较补读时窗。共享子项仍按共享槽的补读窗口参与原有竞争。查看 `address_frontier` 和 `address_pool` 可区分这一入口的父项数和实际进入评分的独占子项数。相同 IR 去重，所有来源共用评估上限。

无共享 GL2 放宽界允许所有 LDS 写共用一个基址。直读侧任一列首尾可排除的乘积数各至多 S(n−1)，因此单列跨度还应至少为 [mn−1−2S(n−1)]g。保守的 `full_group_gl2` 再为每次末用后的槽覆盖计入至少一个计算间隔，适用于完整操作组释放的连续发射证明。它比乐观末次发射释放更严格。两者都不是对存储策略变化前后真机性能的预测。

### 同容量的预取依赖覆盖

对一侧的加载提前量 d、写提前量 w、正 copy 容量 c，若 d−c=w，则新加载将复用本轮写入 LDS 所读的槽。必须先消费旧值再覆盖。若 d−c<w 且允许预取，则可先在空槽加载。两者可能具有相同的截断重叠窗口和相同的 VGPR 数，却会形成不同的发射依赖。零预取沿用同步路径，零容量也不表示复用。

独立提前量父项和物理环邻居按这个条件分层，后者保留每侧的状态。它只影响提案覆盖，不给评分加分，不放宽资源、依赖和服务证明。独立提前量前沿中的写后复用记录数为 recycle_frontier，实际进入合成评分且任一侧有这种复用的子项数为 recycle_pool。两者统计阶段和来源不同，均不保证小预算覆盖全部组合。

共享片段池在 wave 复用、TG 复用两个入口分别保留相同容量下不同覆盖依赖的父项。两路主队列各保留原始复用极值，另将未入两路的另一状态去重后合成补充队列。新增父项计入 streamed_alternative_frontier。仅通过共享槽合成、资源准入并且取得实际预算的新增子项计入 streamed_alternative_pool。其与 streamed_grid_pool 均属于 streamed_pool，首次来源互斥。

补充队列对有正本地补读窗口、有预取且独立面板需求未超过计算时间的子项，在每种 TileK 和深度内优先保留物理周期短的代表，再比较带宽余量和重填窗口。允许 d=w，写前加载仍须等待数据可用。其余子项仍参与按存储节省量轮转。队列只分配同一总预算内的提案机会，不取代算术、容量、等待、发布、跨轮 WAR 和保守服务核验。

### 全局读取按整行平移

新合成计划声明 `global_addressing=whole-row-scalar-stride-v1`。仅适用于已标定的完整 FP16 RCR 外积，且仅压缩 TG 暂存侧的整包加载。没有声明、包含尾包、直读片段或原地址分配已可容纳时，沿用原地址。按实际槽分配和 LDS 写地址平移后的保留量计算缺口。资源未超限不需要额外标量操作。

设每行 C 个 16 字节块、T 个线程、共 Q 个完整包，R=C/gcd(C,T)。可保留 G 个地址向量，G 为 R 的正整数倍且小于 Q。第 i 包的线程 t 使用第 i mod G 包的地址向量，列号不变。每到正整数倍 G 的边界，动态标量基址增加 (GT/C)×2×LD 字节。相同的 K 偏移、网格遍历与末轮截断保持不变。跨两侧枚举不压缩和所有合法 G 的组合。总节省达到缺口时，先最少化每轮的额外标量指令 2Σ⌊(Q−1)/G⌋，再最少化压缩侧数，最后最大化节省量。冻结 global_periods、global_saved、global_scalar_ops。前两项分别是按侧的地址周期和总 VGPR 节省，最后一项是单个 TileK 上每 wave 的增量。循环展开周期不受影响。

- 容量初筛采用每侧理论最小基址数，最终由物理分配负责选定实际数量。仅在引入全局平移才能容纳的合成子项进入专门的候选队列，按共享与独占两类与其他子项轮转，计入 scalar_pool。这个统计和提案来源可以重叠。
- 每次标量增量包含低位加和高位进位加。按 TG 发射轮数计入共享发射通道、占用跨度及末包完成时间。访存请求数、字节数、copy 寿命不变。分组以各自的包索引范围重算平移次数，不能均分标量操作。若首包恰好需要平移，求解和复验均检查地址前置时间。没有引入标量单元退休精度或逐指令调度的假设。
- 压力下界只计必要存储。按实际几何的地址下限为完整包周期或原始包数中的较小值，尾包保留原地址。跨几何的 GL2 放宽界允许每个暂存侧只保留一个全局和一个写基址，不计额外发射。比较统一时间表时应检查压力、控制和地址工作量，并区分模型可行与实际效率。

### 用寄存器约束枚举 FP16 外积

新探索配置使用 `"wave_repeat": "packed-fp16"`。仅在 peek-perf 的 FP16 情况展开。其他类型仍使用各自的指令轴。显式正整数对列表、其他配置和固定模式的含义不变。展开结果作为普通列表冻结，后续仍按用户指定的 wave、TileK、分组和布局等条件筛选。不要把该选项与同一范围内的 instructions 同时指定。

设 m,n 为每 wave 的 WMMA 行列重复数，每个累加片段占 8 个 VGPR，完整外积的累加器不能相互覆盖。每个 K 切片中每个输入片段只加载一次。若一侧有两段不相交的生命周期，对侧所有片段必须各自与这两段相交，因而同时跨过中间的切面。如果一侧所有生命周期两两相交，那么在该侧最后一个片段首次使用时，其余片段仍然存在。两种情况至少需要 min(m,n)+1 个输入片段。GFX11 的 wave32 可编码 v0 到 v255，因此只需考虑满足 8mn+8(min(m,n)+1)≤256 的正整数对，共 103 对。该必要条件不保证可生成。更严格的硬件快照限制、对齐、地址、分配深度、LDS 与其他资源留在实际准入环节。若将来允许重读或分批写回，需重新推导此界。

若仅共享片段槽不能弥补父项的存储缺口，还要加上 LDS 写地址与全局读地址可共同节省的数量，再判断是否有合成机会。这些新增父项按复用状态和资源类型分层，以 TG 复用、wave 复用和剩余空间择优，在原总预算内轮转，入口计数为 streamed_rebased_frontier。分配结果仍须通过实际布局和同步验证。

对独立面板的优先提案，除了核对带宽需求，还比较最短的全局补读间隔与对应层的依赖延迟。间隔以两次槽主间可发起的外积数乘以快照计算周期估算。这个粗略窗口仅限制优先权，所有未获优先权的备选仍参与按存储节省量轮转。实际吞吐及可行性仍由完整图、带宽服务与保守重放决定。

对独占存储和环邻居之外的名额，分三路轮转。地址平移减少独占占用的方案与补充预取父项分享一路，需标量基址平移的共享、其余普通方案和需标量平移的独占方案分享一路，较短轮换独立一路。这样增添预取状态时不直接削减短周期提案的轮转频率。共同去重，遵守用户的评估上限。

### 跨缓存情景的逐 TileK 控制检查

在 Product 的峰值保守构造通过后，另存 `assessment.control_calendar`。此检查不改变名义上界和旧证据。它用取消两种共享的需求构造一张表，再按四种流量分别重建服务量、依赖、分组与时限，保持每个起点不变。任一情景超过名义周期标记为未尝试。求解失败保留首个失败阶段，无法据此证明物理上不可实现。按波数保留此检查通过的名义与双去共享压力非支配点，并入正常交接。

`phase-local-scalar-budget-v1` 对当前 Product 基准生成约定做敏感性分析。动态基址按操作数与目标 TileK 连续复用，切换前等待上一组全部取址发射，无需等待其数据返回。安全增量选择、循环取模、字节偏移及双字地址加法按 2+4+1+2 个发射槽估计，整行平移的进位操作另随请求计费。每个物理 TileK 末尾为模更新、递减和条件回跳预留 3+1+2 个槽。每槽按 TG 的 SIMD 批数换算。后继 TileK 不能提前覆盖基址或越过控制边。首个消费者前移至上周期计费的等待位于上周期控制尾之后。仅控制尾可利用最后一次计算发射后的启动间隔，覆盖操作数的 WAR 仍按完整计算组释放。

上述槽数是参考实现的指令工作量假设。分支代价、部分 wave 掩码、DEPCTR、跨波竞争、组内逐指令发射和精确退休未由此证明。该检查不生成 ISA 排列，也不将任一算子的约束移入公共模拟器。修改标量工作约定时同时更新版本及对照测试。

**动态基址顺序。** 每个物理 TileK 单独抽取全局请求。参考序中连续使用相同操作数、相同目标 TileK 的请求共享一个基址，中间夹有非全局操作时仍可复用。先按参考序尝试，未解时再按每组最早目标 TileK、子片号排序，同目标时也保留相反的组间先后。每次只调整基址覆盖的先决条件。每个请求保留原来的地址组、读写槽、跨轮依赖、服务量和计算次序。组内的地址平移仍随独立整包分组收费。不得跨 TileK 合并基址，不假设额外的标量寄存器。

成功的表在 `control_calendar.address_order` 冻结所用规则，缺此字段的旧证明只按参考序回放。失败记录 `attempts`，相同依赖图只尝试一次。重放时按目标顺序重建独占边并逐情景核对。地址组顺序仅说明宏观上存在取址窗口，实际降低到 ASM 时仍须按真实请求重新计算 VMEM 与 LDS 等待计数，验证基址和源寄存器释放，不能挪用旧顺序的计数。

### 由片段最后一次消费派生直读补充时刻

合成轴 `leads` 中的 `last_use` 为现有方案添加变体。对每个直接读取的片段计算它在全部轮换相位中的最后消费者。若每一相位末用后仍有独立计算组、该片段深度 d 大于一且原提前量为 d−1，则允许在本次末用后立刻发出槽中下一代的请求。任一相位的最后一组仍会读取的片段保留原窗口。LDS 片段的发布、槽位、填充和覆盖不变。每侧和每片分别判断，未限定网格、矩阵形状、K 或静态分组。

新提前量必须保持父项的读提前量，即 min(每 TileK 子片数, 所有片段的最大提前量)。违反时不提出。生成器先给出可提前的变体，再给出原变体，共享同一每父项上限、去重和预算。有限前缀可能截断原变体。去掉此轴可单独核查原提案。任何补读都仍需要完整的跨周期 WAR、收尾符号执行和资源证明。此处不指定指令位置，不因存在后续计算就判定搬运可隐藏。

### 同一张周期表的计数等待检查

`control_calendar.counter_calendar` 对前一级有四情景固定表的候选再进行一次检查。时间单位沿用 GFX sclk，只检查宏观发射和完成窗口。保留原始表及 `original` 统计。成功时另有 `final` 及所用方法，重排后的 `schedule` 继承基址顺序、面板分组、周期和物理依赖。在同波数下额外交接通过该检查的名义与双去共享压力非支配点。两张表的成立与否均不修改名义上界。

**计数域。** 全局读使用独立 VMEM 域，按请求发射顺序检查必须完成的前缀。LDS 读写使用同一域，除原表的先发前缀诊断外，对照要求每一次实际保留的 LDS 等待都能全排空。每个请求的整组完成时刻取依赖延迟终点与各非固定服务终点的最大值。每一域按本周期起点重新排序，N 个请求中第 j 个在第 r 个周期的序号是 rN+j。要求完成到序号 b 时，第 j 族只需核对 floor((b−j)/N) 所指的最新实例。由实际生产者与目标的 TileK 差求周期号，不设固定展开深度。显式全排空的边界等于等待之前最后一个已发请求。

**重建。** 先检查原表 `fixed`。不成立时，按每个 LDS 等待的最小所需前缀构造单调边界 `repacked`，添加上一已覆盖实例完成到等待、等待到下一未覆盖实例发射的成对约束，允许通道重新排程。若前一个实际等待覆盖了本次所需的所有请求，`covered` 保留发射开销，将重复等待改为依赖前次等待的占位节点。`neighbor` 还允许顺带排空一个已经发出的相邻请求。边界要在周期接缝上满足不动点，禁止省略 IR 显式全排空。若一种基址顺序只有普通控制表，继续试其他顺序。未解保留已通过的控制表，不推出不可实现。

**核验范围。** 所有成功的表分别在名义、无 SA 内共享、不复用相邻 K 行和双去共享情景下重建并检查原始边、增补边、实际完成前缀和未省略的排空，不能只看一份求解状态。报告的 `grouped_suffix` 是从最早未完成组到最后已发组的最大整组后缀，按 TG 批数归一，用于识别对部分等待的依赖。数值受分组和部分 wave 影响，不是可直接编码的计数，也不是硬件 FIFO 容量。按实际指令重算计数、部分掩码、跨轮初始状态与 DEPCTR 仍由下游负责。

### 非等价 TileK 展开中的搬运压力

峰值新计划冻结 `transfer_phase_policy=equal-tile-issue-v1`。完整的 Product 周期内，每个 TileK 含相同有效计算量。对“计算时间置零”的压力对照仍保留这种发射节拍，避免某一相位临时借用其他相位的时间，进而让仅改变分组或展开因子的结构获得虚假优势。若整周期为 T、包含 Q 个 TileK，则第 i 段中每个宏组的起点下界为 iT/Q，终点上界为 (i+1)T/Q。归属由 IR 的发射相位确定，不能由被预取的目标 K 推断。请求返回与异步服务仍可跨边界，直至消费时限。求解在连续周期约束和通道容量上同时检查这些窗口。

等价平移仍可折叠为一个 TileK。新约束只影响峰值 Product 的搬运压力指标，普通计算与依赖上界、服务构造和历史无此字段的计划沿用原口径。压力是假设均匀节拍的成本比较，不代表硬件实测停顿，也不排除主动引入不均匀相位时长可能形成的其他调度。

### 部分 wave 的共同等待区间

每个 TG 面板先按完整向量包划分。若末包未覆盖所有 wave，同一条 VMEM 等待所能保留的年轻请求数可能因 wave 而异。当前连续分配下，用从最早尚未整组完成的请求到最后已发组的最大请求数作保守下界，用最后必需组之后各波均保证发出的请求数作上界。只有两者存在交集，才给可共用等待值的条件性证明。跨周期通过带符号前缀和计算，已被更早完成水位覆盖的非强制等待可跳过。显式全排空仍须满足。无法通过时记录 `partial_panel`、事件及上下界，可重试其他基址顺序。禁止直接从全组后缀导出一个立即数，也不假设掩码指令的实际计数行为。

LDS 排空边界还可重试 `issued`，即按原表将已发请求全部覆盖。与只包含必要前缀的 `covered` 一样，必须跨周期重建覆盖关系并独立核验所有原始边和增强边。省略重复等待仅在真实排空已覆盖所有必需请求且保留覆盖依赖时可用。

在原位不成立时，先试 `retimed`。固定每个发射和服务通道的周期顺序，补入 VMEM 必需前缀与 LDS 已发全排空的约束，联合求解各起点。该路径保留全部等待，回放时还要比较各通道顺序。仍然无解才试前缀分组重排。

### 名义流量单独构造

对峰值合成中具有保守表和遍历分析的候选，先尝试跨四种局部性假设的同一张控制和计数表。若成功，该表已在名义条件下重放，无需重复求解。否则，冻结配置中启用 `nominal_control` 的新计划另外按原始流量重建基址独占、循环控制和计数等待。遇到双去共享超出目标周期，仍可单独检验名义首选的依赖可行性。

`assessment.nominal_control` 仅在上述回退路径出现。每张成功的表按各自的流量、原始边、增强边、覆盖策略及部分 wave 共同后缀核验并绑定到证据摘要。单一流量成功不能替代跨情景验证。未解仅表明现有构造方法未找到见证。对每个 wave 数，在该组吞吐首档中按压力顺序额外交接首个具有任一计数证明的代表。原名义排名与跨情景交接条件不变。计数表的宏观可行性不包含实际队列深度和 ISA 发射间隙。

### 联合服务扰动与固定时间表回放

峰值合成的 `--service-stress f` 取值 0 ≤ f < 1，默认 0.05，显式设 0 关闭。它是可替换的敏感性假设，既不更改探针快照，也不参与名义得分。输入计划冻结 f。对已经在原始配置下通过四情景控制与计数检查的候选，另取一个联合不利端点。当前存储层的 chase 周期、LDS 完成周期、屏障成本乘以 1+f，已提供的 GL1、GL2、MALL、DRAM 读取和 LDS 流式带宽乘以 1−f。LDS 流式读写共享服务资源，读带宽同步缩放。计算吞吐、频率、容量、请求布局与依赖保持不变。单项比例变化不能解释为每条指令的固定延迟变化。

保留原周期，若任一去共享对照的理论周期已经超过目标，记录 `longer_period`。否则在不利端点重建动态基址与计数表。允许与先前找到的原始表顺序不同。新的最终表必须使用相同起点，在不利端点和原始端点分别通过全部四种局部性情景的核验。逐一重建请求、服务、原始及增强依赖、等待前缀、排空和部分 wave 后缀约束。时间相同不要求剩余工作量相同，原始端点不能冒用不利端点的完成统计。这里只证明实际重放的端点，不外推其他工作集或宣称达到真机峰值。

结果在 `assessment.service_stress`，成功表保留完整证据并计入摘要。失败保留阶段，回放时重新构造核查。仅将通过者按各 wave 数分组，额外交接各组最高吞吐档内原始名义与双去共享压力的非支配点。失败不淘汰已有代表。不使用历史设计或按实测赢家选择扰动幅度。

### 独立控制构造的适用范围

冻结 `independent_control=true` 的峰值 Product 计划对有遍历分析、计算占满名义周期的全部候选运行局部性、控制和计数检查。旧计划仍按普通保守构造成功后才继续的范围重放。普通资源求解使用启发式通道顺序，加入控制边后可能反而选中更好的资源顺序。因而普通求解未构造不再否决另一条独立路径。名义单表回退仍仅在四情景计数未通过时启用。

普通求解结果保持原样以供排查，报告中各类未构造都只描述该次求解。控制路径必须从冻结 IR 重建全组释放、等待、屏障、地址与循环边，并分别通过服务和计数回放。需要核查时可把最终表去掉新增控制节点，按键投影回相同的分包布局，在原保守依赖上独立复查。不能把未解写成物理不可行。

### 多次计算组内的周期发射占用

计算组含 n 次外积、服务跨度为 T、总发射成本为 C 时，原宏观表从组首连续预留 C，只能证明总量和组间依赖。新合成计划以 `math_cadence` 启用附加敏感性检查。最终计数表分散组首预留，检查从组首偏移 jT/n 开始的 C/n 时长与非计算组的发射占用是否有交集，j 从 0 到 n−1。端点相接允许。已在途的数据服务可以继续，不将整个计算跨度视为独占发射资源。该项只按已确定的计算节拍和组内数量核对窗口，不建立 ISA 排序或移动任一条指令。

若发生交集，原位表不再有效。对重建表固定每条通道的周期顺序，按原始和增强依赖求最早起点。对仍被占用的窗口，新增从计算组到受阻发射的下限边，要求后者推迟到冲突结束。每次求解重查其他组，直到消除全部交集或约束无法满足。原始服务表仍保留组首预留。最终计数表以均匀预留独立回放，避免重复计费。未解不代表不存在更好的排列。重放要从冻结 IR 重算所有占用，不能只读计数结果。约束只应用于最终计数表，普通控制表和名义计算上界不变。

### 服务通过后的分包重试

普通服务调用仍在首张可用表停止。控制与计数联合检查逐个尝试不重复的分包布局。只有候选表完成控制回放、VMEM 前缀、LDS 排空、发射节拍和部分波检查后才可提前结束。首张控制可行但等待未解的表留作失败证据。重试只能拆分完整向量包，仍须会合全部分组、保留发布边、跨代槽和实际地址开销。不能为了让失败表通过而调整标定参数。

## 多波数与预排布

在 `--mode peek-perf --portfolio --synthesize --materialize-seeds` 下使用
`--wave-range 1 16` 搜索闭区间内每种 TG 波数。该参数自动按波数分组，与显式
`--coverage` 和离散列表 `--waves-per-tg` 互斥。只给离散列表时仍共享一次搜索预算。
检查 `automatic.coverage.groups`，资源超限、缺少标定和预算不足要分别报告。

第一轮共享预算。按实际可用的计算证据分层，分别取名义吞吐并列第一的波数重新搜索。
`operand_layout` 有操作数布局标定，`tg_period` 有对应 TG 的 WMMA 周期，
`wave_scaled` 按单 wave 周期乘以向上取整的 wave 数与 SIMD 数之比外推。
缺少对应 LDS 发射周期时持续带宽只能提供上界。检查 P1/P2 探针缺口，并用真机验证。
`automatic.coverage.wave_search.refinements` 记录各轮候选池与去重后的新增量。
`automatic.budget.per_sweep` 限制每轮评估，布局对照另计。每个已评分波数保留代表，
各层领先波数再按存储路径保留代表，全局和有布局标定的领先组保留多样化组合。

`--pre-shuffle` 保留原始布局，为各存储路径和各证据层的首选追加 A、B、AB 三组对照。
按 `automatic.coverage.pre_shuffle` 从父 ID 找到对应子 ID。固定调度、几何和网格顺序，
重新计算缓存行流量并冻结布局语义。仅支持整块 FP16 RCR，输入行距按 8 个元素对齐。
预排布将逻辑 [R,K] 紧凑存为 [K/TileK,R,TileK]，A 的 R=M，B 的 R=N。
预处理时间独立于内核峰值，端到端比较应按输入复用次数分摊转换成本。

### 写回软件流水的设计口径

C 转存的 LDS 容量独立搜索。按每 TG 和每 WGP 的硬件上限及分配粒度枚举到整个 wave 的结果都能容纳。禁止以 A/B 用量、剩余空间、固定 KiB 或保留原驻留数截断。输入释放后复用同一地址区，最终分配按 max(A/B 同时用量, C 暂存用量) 向上对齐。驻留变化只参与资源核算和性能评估。

默认 N16 全 B128 写回在 Design 与 coreloop 一起设计。S1 比较合法容量下的串行对照和单槽、双槽流水，多片段冻结 writeback.pipeline.events。fragments_per_pass 是物理容量，逻辑批量为容量除以槽数。S2 和 S3 按同一事件表实现首填、稳态、短尾和排空，禁止推迟到 ISA 优化。释放输入后每 wave 独占暂存区。每拍开始等待上一拍 LDS 完成，双槽连续发射 W(t)、R(t−1)，再写出 S(t−2)，独立 W/R 之间禁止排空。单槽先 R 再等待并覆盖。核查同槽读后覆盖、回读后写出及 VS 地址复用。下文串行规则仅适用于无流水的归档或单片段。模型预测须与实测区分。
