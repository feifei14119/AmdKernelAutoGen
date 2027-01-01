# GEMM ISA 优化与在线验证

## 调度器与工作流

按[三方职责与数据流](../../../../doc/architecture.md)执行。[GEMM 插件](../../asm_opt_plugin/doc/DesignDoc.md)解释操作身份、别名与数据生命周期，适配输入、数值验证和执行。isa_opt 校验输入、指定目标和预算、创建批次、组织确认并发布。通用生成、候选去重、反馈及收敛由 [asm_opt](../../../../asm_opt/doc/SearchSpace.md) 完成。以下搜索选项描述引擎能力，不能作为在 GEMM 内另写策略的依据。

## 固定基准独立复验

在 GEMM 根执行。BASE 指向已授权的基准包根，包含 design/plan.json、结构化源码、原始 Flat、语义文件和 HIP、ASM、Flat 三份真机验证材料。SYMBOL 取冻结队列的候选标识。OUT 是仓库外尚未创建的新实验目录。不要传最终推荐源码、上次优化父项、--reference、--history 或已存在的搜索目录。

```bash
python3 -B workflow.py online optimize --from-asm "$BASE" --gpu \
  --preset online_joint --symbols "$SYMBOL" --out "$OUT"
python3 -B workflow.py online verify --out "$OUT"
```

核对基准源码摘要和配置。online_joint 禁用离线候选导入，只用本批测量。对照同一实际工作量的独立确认周期、外窗、工作点和 ttrace，报告固定范围。外部试验只写 OUT 下的 audit、delivery 及运行记录，不覆盖正式交付。仅在上游证据已通过时跳过 Algorithm 到 ASM。整流程回归仍用 fresh。

**Online 当前交付协议 v4**　从 GEMM 根打开 `S7_report/out/index.html`。仅交付一个最终 `recommended.s`，显示主循环吞吐、峰值比、设计比、读取请求和等效带宽，链接对应的 Design、Pipeline、HIP、结构化 ASM 和 ttrace。多候选详情及原始采样留在 `S5_isaOpt/out/online/<batch>/audit`，外部 --out 使用同级 audit。读取请求含缓存命中，不能当作实测 DRAM 带宽。旧版多候选交付布局仅供历史回放。

**[gfx1100 调度模式](../../../../doc/architecture.md#汇编调度模式与数据依赖)**　入口选择 Mode 2，真实访存依赖用显式 DEPCTR 保护。普通重排固定模式、控制流和 DEPCTR，专项调度例外仅限已证明安全的 VA_VDST。每次候选重排后先做跨迭代静态检查，再验证机器码。最终 WMMA 后插入 VA_VDST 排空，结束时间戳置于排空之后，核对整个计时主体的 PC 与指令字节。执行日志写回之前再次保护。Online 的 context 和 summary 都记录 dep_mode，复验时重新解析入围源码。旧包保留自己的时钟边界，不能与新结果直接归因比较。

## 当前的 online 工作流

正式命令见 [ISA 工作入口](../AGENTS.md#当前的-online-工作流)。`fresh` 在 `S5_isaOpt/out/online/<batch>/baseline` 运行 Algorithm、Design、HIP、结构化及 Flat ASM 准入，`search` 保存本批排程，`audit` 保存逐项证据。核心目标从预装排空后的时标开始，含最后一轮有效 WMMA 和末端排空，不含派发、首填、C 地址计算和写回。固定问题与 Peek Perf 都使用该边界。跨问题比较归一化有效吞吐，同一工作量比较周期及实时外窗。

[在线入口](../../workflow/online.py)读取 `--isa-config`、显式 `--preset` 或由任务选择预设。完整 fresh 峰值组合使用 [online_joint](../config/online_joint.json)，其他未指定的在线任务通常使用 [default](../config/default.json)。`--` 后传 Design 参数。固定计划和历史交接还需要 Baseline 与 handoff 校验。禁止直接执行外部 CO。只有允许 `include_offline` 的独立配置会导入已有 predictions.json 中的变体顺序，导入后仍需从 Flat 基准重新生成、证明、编译和验证。

### 冻结主循环再优化写回

现行设计在主循环预排布、反馈搜索与全部入队设计的独立确认完成后才进入写回阶段。[冻结记录](../stages.py)将各轮及全部确认回执、停止原因、胜出源码和 CO 摘要绑定到 search/core-freeze.json。恢复时若已冻结，跳过主循环的候选生成和计时，按原始回执验证胜者身份。禁止把第二轮候选带回第一轮竞争。

[写回调度](../store_selection.py)从确认胜者生成后缀预排布，利用操作依赖和模拟周期分配单独的真机名额。预排布保存为 search/writeback/preschedule.s，发布时导出到 S4_preSchedule/out/批次/胜者/writeback.s。写回阶段单列预算和耗时。每个候选执行功能校验，反汇编检查到最后一条矩阵指令为止的编码与冻结核心一致。排布不受支持时保留串行父项。两个独立写回面板通过后，另用整核面板比较初选项和父项。未满足条件时继续交付原主循环胜者。最终 ATT 和推荐源码都对应通过复核的版本。

search/writeback.json 记录冻结摘要、模拟筛选、上机排布、A/A 对照和整核复核。独立窗口使用相同的短预热和输入轮换。报告分别给出冻结主循环成绩、写回窗口周期与整核派发中位数。旧版交付保留其原有证据格式和回放边界。

### 配置与预算

[通用策略](../../../../asm_opt/online_policy.py)先读取基础配置和引擎缺省值，再应用配置文件的 `online` 对象和显式覆盖项。确认实际冻结值，不能把顶层整核参数当作 Online 预算。下表记录当前预设，修改时同步查验配置文件。

| 项目 | online_joint | default |
|---|---:|---:|
| 新 GPU 排程上限 | 8200 | 2048 |
| 快速估算上限 | 900000 | 500000 |
| 搜索软时限 | 全搜索 7200 秒 | 首轮之后的反馈 1200 秒 |
| 独立周期预排布名额 | 6 | 关闭 |
| 常规首轮名额 / 竞赛前轮数 | 72 / 3 | 32 / 2 |
| 预排布及常规首轮 / 后续每设计 fast 上限 | 2048 / 4096 | 按剩余预算动态分配 |
| 首轮 / 后续 CPU 预取进程 | ATT 反馈启用时均关闭 | 0 / 0 |
| A/A 试测块 / 每组确认块范围 | 16 / 32～128 | 8 / 18～64 |

`--max-seconds` 显式指定后按全搜索时长计算。首轮工作始终计入 GPU 与 fast 配额，首轮完整性保护、独立确认和 ATT 可能使总耗时超出软时限。配置反馈时限时，完成首轮最后一个检查点才冻结起点，恢复沿用原起点。基准、复测和独立确认不算新 GPU 排程。可通过 `--max-rounds`、`--max-gpu`、`--max-fast` 约束专项实验。预算不保证穷举。

启用[周期预排布](../../../../asm_opt/micro/README.md#周期预排布)时，首轮在普通搜索前对各设计单独采样。查看同一设计的每步周期、预排布实测数和设计目标，切勿将搜索复测当作最终达成率。预排布进入确认历史，扣除相同的总预算和显式轮数，不消耗普通竞赛轮数。无可行预排布时只测原始基准，保留常规探索。

### 实验流程

1. 按 validation_order 逐一冻结基准，重建 Flat ISA、组与指令依赖。只允许通过同步、counter、地址、寄存器版本及逐路径证明的重排，禁止跨循环和非核心区域。S_CLAUSE 单独验证插入位置、编码和分支重定位，缩小 vmcnt 的对照必须重新验证。
2. asm_opt 用有界 DAG、分层模拟、局部邻域与跨窗口组合生成提案。按实际资源序列、生产消费间隔、等待位置、优化族、模型分数及随机抽样分配上机名额。对同一父设计统计模型同分、成对准确率、Top4 召回及相对损失，按本次测量反馈调整模型份额。模拟只能提议。模型误差报告不自动修正硬件参数，也不触发探针或 AI。
3. 在 CPU 并发编译。校验 metadata、指令编码、分支、计时窗口 PC 和字节。按顺序和最终 CO 去重。GPU 串行，按不同循环出口、padding、额外 K 和多 TG 进行基准 CPU 全量比较，候选与基准进行两种输入的逐字节对照。计时版与原版还需在目标问题逐元素验证。不得用采样正确性或未验证二进制替代。
4. 每个候选先测两批。online_joint 对独立预排布全部复测，常规首轮复测初筛前列及波动大的候选，后续轮全部复测。用六块正反配对采样与同批 ASM、上轮领先者比较。每次发射取 TG 内全部波的最大周期，检查 48 WGP、每组 min(4, wave/TG) 个 SIMD、所有 lane 及时间戳，再取批内 TG 中位数。调度器优先给吞吐高、近期收益大、测量较少的设计分配下一轮名额。确认收益持续不足或预算耗尽时停止。
5. 冻结各设计决赛名单。独立执行两套随机配对复验，输入、地址起点、执行顺序分开生成。相邻两批反转顺序。每批中位数为一个统计样本，禁止把同一次发射的全部 wave 当作独立样本。符号检验分配全局显著性预算，两套均需通过 A/A 和相对 ASM 的最小加速门槛。挑战者未通过时保留 ASM，工作点不稳定的设计不能参与跨设计排名。搜索中的反馈采集与关闭 GPU worker 后的最终 ATT 分开，后者只覆盖全局第一名及其 ASM 对照。两者都不能替代周期测量。
6. 按轮和独立确认保存检查点。断点重启校验冻结配置、输入、模型、工具、设备及已完成记录，重建并复核仍需使用的候选。未完成的轮次重新执行。验收时核对正式目录的 summary.md、recommended.s、ttrace.html、wmma.html 和 index.html。多候选 kernels、changes、evidence 和 probe_requests.json 查看批次 audit。verify 会从决赛的逐波 CSV 重算时间戳差、TG 最慢波和批中位数，并复核两批 A/A 与晋升判定。正式包用 `python3 -B workflow.py online verify` 验收。历史包只供复核。


### 多代微调、历史对照与消融

`--strategy full` 是默认选项，所有流程均可在无 AI 服务时工作。外部接口见 [asm_opt.core.Advisor](../../../../asm_opt/core.py)，调用 Space.generate 的 advisor 参数可传只提议 order 和 hypothesis 的对象。默认值为 None。接口只接受既有指令的合法排列，不能提供二进制、改写寄存器、绕过 CPU 与 GPU 验证或执行任意源码。CLI 没有加载插件脚本或网络服务的选项。

#### 变换与证明

1. asm_opt 在插件交付的每个 scope 内再按基本块、不可移动指令分区，建立严格和可放开软分组的两种依赖图。识别连续标量与向量 RAW 链、地址生成前驱、操作数请求束、生产者及消费者。用 opcode、组内 RAW 拓扑、目标资源和带符号的间隔匹配重复阶段，寄存器编号不参与模式身份。正数后移，负数提前。尝试不重叠实例联合移动，也保留独立尝试。
2. 若单个提案违反就绪约束，按该提案排序优先级从就绪集合重新取指，遵守原子链。修正后的排程作为新候选独立认证。联合移动失败时整体拒绝。不能证明的等待放宽、寄存器冒险、跨迭代和边界移动一律不做。不得从 gfx942 搬入固定 NOP 或延时。
3. 除原有交叉同步、保序与 S_CLAUSE 变换，允许单独收紧纯 VM 或 LGKM 等待。对经过证明的优胜排列，可再组合 VM 收紧或 S_CLAUSE。计数器修订保留原指令 ID 到新位置的映射，提示插入后重新映射每条动态路径。每次重建都重新证明并校验机器码。仅在完整等待证明成立时移动独立指令。
4. gpu_sim 的简化模型提供末轮发射受阻的指令、生产者、端口或等待原因。保留回边上的生产者信息，不授予跨回边移动权限。多个原因可能对应同一段延迟。诊断仅引导提案，不等于实测瓶颈，更不能将其相加作为收益。未收敛的路径不提供方向。快速评估列是候选搜索预算口径，不是所有模拟器内部 step 调用数。

#### 搜索与测量

- 初筛每个候选与同批基准得到逐块比值。按配对中位数扣除 MAD 除以样本数平方根排序，初筛未复测的收益降权。保留复测领先者、不同动作以及探索分支。跨代按资源间隔和相邻距离继续搜索，结合区域重组、单指令移动、交换和重启。机制配额采用含收益、代价和试验次数的 UCB 项，另留模型、随机、并列和多样性配额。
- online.search_epsilon 默认 0.001，决定多轮搜索何时趋于停滞，独立于交付要求。进入决赛前，单独以 online.pilot_blocks 个 A/A 配对估计相对波动，公共缺省值为 8，实际以冻结预设为准。按离散程度与 online.resolution 的比值平方估算所需偶数样本数，截断到 blocks 和 max_blocks 之间。默认目标 0.005，缺省上限为 32 与 blocks 的较大值。此为预算启发式，无法保证达到指定精度。两个最终面板的批次数事先冻结，禁止看到结果后补测至显著。晋升使用原有的精确符号检验，配对组独立于 pilot。pilot 保存汇总，决赛保留逐波原始数据。
- B0 为当前已验收 ASM。B1 可来自同一 ASM 的既有在线优胜者。B2 需另有独立专家或充分调优后冻结的来源证据，不能因速度高自动升级。外部汇编必须有同一 ABI 的已验收证据。
- --reference 读取已验证的 delivery，校验清单并复算证据。仅导入已胜出的指令顺序与身份，核对当前 ASM 源码，重建并重新测量。对照占一个上机名额，强制进入复验。新挑战者必须在两组复验中同时显著超过 ASM 和上版。旧优胜者也须重新通过本批 ASM 比较。只有原 ASM 获胜的设计沿用 B0。--history 只导入可移植的动作、资源和间隔提示，不携带旧指令号、算子名称、寄存器号或分数。两者互斥且仅用于 optimize。生产 fresh 不读取历史。
- 查看批次 audit 中的 feedback.json 可追溯动作、父子关系、筛选与复测的相对表现和模型瓶颈。summary.md 和网页给出各决赛面板的配对比值和裁决。初筛报告的命中率不能当作最终晋升率。

在 GEMM 根目录使用下列命令，BASE 为已验收的 ASM 包，PREV 为上次独立 delivery，OUT 为仓库外新目录。

```bash
python3 -B workflow.py online optimize --from-asm "$BASE" --reference "$PREV" --gpu --out "$OUT/next"
python3 -B workflow.py online optimize --from-asm "$BASE" --history "$PREV" --gpu --out "$OUT/hints"
python3 -B peekperf_regression/compare_online.py --from-asm "$BASE" --gpu --out "$OUT/suite" --per-design 32 --seeds 11 29 43
python3 -B peekperf_regression/compare_online.py --verify --out "$OUT/suite"
```

消融工具固定输入、预算和种子，按种子打乱策略顺序，串行执行。random 仅随机抽样合法排列，legacy 保留原提案路线，structural 加入从初始排列出发的结构变换，feedback 用实测父代，full 加入受阻事件。各策略共享当前证明、统计和准入代码，legacy 并非历史 Git checkout。独立实验可用 --symbols 限定设计和 --max-seconds 约束软预算。对照关闭 ATT 和离线变体导入，结果不替换正式交付。comparison.json 的 first_screen_hit 只表示复测提名中首次观察到的表观收益。必须同时看最终配对判定、实际测试数与墙钟。多个策略和随机种子的对照只作研究，不得跨批挑最好的一次作为正式结果。

### CPU 提案预取

首轮用 `--first-round-fast` 和 `--prefetch-workers`，后续轮用 `--round-fast-cap` 和 `--round-prefetch-workers`。进程数为 0 时关闭，1～4 时按预算尝试并行。首轮要求同一上限且预算能覆盖整个队列。外部历史或强对照不预取。零上限表示动态分配，比较并行与串行时须固定相同的上限。CPU 提案预取与 GPU 数据、取指预取分开统计。

[预取器](../prefetch.py)用本批已完成的反馈和假设配额用尽的顺序预测后续任务。占位结果不写盘、不进入子进程反馈。正式调度按实际消耗重算。每个子进程使用 spawn，禁用设备访问，临时输出独立。输入、工具、模型、设计、轮次、种子、配额、反馈或提案重放不匹配时丢弃预取结果，主进程重新生成。超时受 `--prefetch-seconds` 约束。主进程仍须独立证明、编译、校验与实测。查看 round 文件中的 `stats.prefetch`。换轮、停止和恢复时丢弃未用任务，软时限和测量噪声仍会影响后续结果。

已启用 ATT 时，首轮仅在预排阶段无需采集的情况下并发。后续轮逐设计检查采集条件，待采集项由主进程抓取并串行生成。其余任务用本批已存档的最近有效反馈重建提案，将 ATT 摘要和历史一起绑定到任务。主进程按实际触发器重算反馈，再检查任务票据和返回的 trace 摘要。未命中时回到串行路径。

已编译指令仅在硬件数据和驻留配置未变时复用。动态路径的周期估计按有序的完整模拟操作序列和步数缓存，逻辑评分仍按原配额计费。

保护期内启用 `plateau_tolerance` 时，连续两个耐心窗口无晋升且每轮相对增益低于搜索阈值，才检查剩余空间。最近一个窗口内同一晋升父项的每轮复测中位数不得低于模型资源下界，加入中位绝对偏差后也须在配置容差内，才终止后续提案。未晋升、缺数据或明显模型失配均不触发这项停止。所有基准仍进入最终独立确认。

## 限次返回 Design 与周期差距

正式 fresh 自动峰值 portfolio 在首次冻结 Design 前调用 [Flat 预演](../../workflow/replan.py)。只读当前硬件快照，在临时目录生成原代表的 Flat，按每个完整路径计算简化资源下界与 Design 目标的比值。出现任一反例、路径缺证据或共享 SIMD 代理时停止预演，按原队列验证。没有归档余量、预算不足、外部指定 plan、关闭周期预排布或未设置 `design_feedback` 时跳过。恢复已冻结任务时不重选。

`online_joint.json` 中 `design_feedback.margin` 是再次探索的相对差距，`trials` 是额外静态预演上限。仅所有原代表的所有路径均超出容差时，从[本批归档](../../S1_design/scheduler/replan.py)依次检查未入队的全局名义并列第一。若新方案最差路径的比值低于原队列最好路径，最多追加其中一项。保留原队列、算法与用户约束、搜索总上限，重建每份流水绑定。所有入队方案仍执行 HIP、结构化 ASM、Flat 校验和独立确认。模型不能直接替换基线。查看 Design 的 `plan.preflight.json`，发生追加时同时检查 `plan.initial.json` 和最终计划的 `automatic.preflight`。

独立复验后 `intervals.json` 以 SCLK / TileK 汇总目标、最终代码必经发射下界、原 Flat 模型资源和 RAW 下界、首轮最佳预排布的稳态估计与同批初测、胜出项的稳态估计与最终复验。稳态取收敛预测，有限区间按实际 K 块数归一化，不能逐列相减归因。缺失值为 null。时钟不可比、模型不收敛或共享 SIMD 代理不能触发模型失配结论。误差超过 `trace_policy.error` 时写入审计目录的 `probe_requests.json`，交独立探针复核，不修改排名、原模型或冻结的交付。

## 候选覆盖与证据

在 `candidates/<symbol>/asm/kernels/` 核对 `<kernel_symbol>.s`、`.flat.s` 和 `.semantic.json`。静态 ID 绑定指令、分支目标、控制边界和 metadata。[公共静态编排](../../../../asm_opt/micro/static_portfolio.py)负责搜索及模型评估，[GEMM 静态投影](../../asm_opt_plugin/static_search.py)绑定路径与工作量。[Online 绑定](../../asm_opt_plugin/online_space.py)负责语义契约和构建回执。关闭软分组不解除硬依赖。按[搜索空间](../../../../asm_opt/doc/SearchSpace.md)比较同输入、模型、种子和预算下的 strict、adaptive 和 free。

### 同步切点与真机预算

#### 同构段识别

asm_opt.micro.cuts 从 Domain 已认证的可调度区间内提取连续计算段，使用资源类别、操作码、局部 RAW 前驱相对位置、同步形式与插入位置匹配。地址生产链由访存请求的寄存器前驱反向切片获得。寄存器编号、算子、矩阵形状、生成器内部名称和历史获胜排程都不参与匹配。一个联合动作在每个实例内独立执行相同的前缀移动，不能把指令从某个实例转移到另一个实例。所有实例都需要通过本地和整体检查。特征相同仅表示值得联合尝试，不能推断等价或同时可行。不同长度或拓扑仍保留独立方向。原邻域、重组、启发式、控制变体和随机提案继续工作。

从上一同类运算段末尾或当前区域开头到计算段之前，选择请求、等待和屏障作为插入点，包括请求束内部。在边界位置额外尝试把相关地址生产链放在前缀之前或之后。原顺序代表不移动的对照。宽度从 1 到计算段总长。默认 cut_threshold 为 16，允许 3 到 256，短包的候选宽度表覆盖所有宽度。长包按区间中点分层取样并保留端点，后续轮次加入同组实测优胜宽度附近的近邻和较大步长。不同结构交替取宽度，每轮最多尝试 cut_attempts 个组合，默认 4096，另受快速评价和提案池预算限制。生成完整的宽度表不保证实际枚举或测量每个宽度。

#### 正确性

Domain 在基本块和作用域内检查硬依赖、组限制、异步待完成集合与寄存器版本约束。提名后重新 certify，回读每条 ISA，执行插件动态路径校验。一般纯寄存器运算跨内部同步须通过 prove_crossing。提前使用未完成目的寄存器始终拒绝，部分等待不推断具体请求完成。逐片映射额外保护所有请求与同步的相对位置，允许同一同步区间内目标互斥并有所有路径全排空证明的全局读反转。首条入口、步进、分支、循环回边和末轮保持固定。新变换不改 waitcnt 阈值。通过后继续检查 CO、计时窗口、回归输入、逐元素结果和逐波证据。

#### 名额与反馈

默认 full、feedback 和 structural 启用同步扫描，legacy 与 random 保留为对照。显式强对照和可完整回放的离线候选先占名额。余量以最大余数法按 online.shares 分配。以下对象可放进配置的 online 层。

```json
{
  "cut_threshold": 16,
  "cut_attempts": 4096,
  "shares": {"model":35,"sweep":25,"sync":15,"local":15,"explore":10}
}
```

按结构覆盖、同步与地址链、已测优胜附近细化、模型、随机探索依次提名。探索覆盖优先考虑已测次数少的结构。模型校准弱时将约一半模型名额移向探索。首轮尚无父代或方向不足时用已有模型、随机、UCB、并列和多样性选择器补位。证明失败后从余池再提名，编译后重复 CO 不计新实测。目标比例不是最终比例。单独调节名额只影响提名，不能改变合法性和晋升规则。在线不连接 AI，原 Advisor 入口只传送提案。

#### 覆盖证据

每份 round 记录保存 cuts 和 reservations。coverage.json 按设计和轮次汇总。group 是本地结构摘要，starts 和 offsets 分别标记重复计算块起点和各自插入位置，chain 使用局部相对编号。mode 为 plain、before、after，后两者指地址链相对于计算前缀的位置。widths 给出计划，attempts 给出尝试及结果。coarse 表示长包粗扫略过，truncated 或 eligible 表示因限制未继续，dependency 表示未通过依赖域，duplicate 表示同一顺序已见，score_error 表示评估异常，budget 表示进入候选池但未获得名额，proof 记录独立证明拒绝原因，binary_duplicate 是重复二进制，measured 保留上机周期与初筛确认标志。model_rank 表示同轮可排序提案池中的名次，缺失时不填补分数。算法没有单独的模型硬淘汰线，不能将所有预算淘汰都归因于模型。

endpoint 表示组内实测最佳在宽度 1 或总长，sampled_edge 表示落在已测宽度边缘。只有一个实测点也会触发后者。覆盖按每轮提案数计算，结构间、轮次间允许产生同一 ISA。新交付 verify 从已核验的 round 证据重算并比对 coverage.json，历史包保持原校验路径。网页和 Markdown 展示汇总，明细与决赛证据分别查看。

在 index.html 打开 coverage.html，按设计、轮次、状态或采样边缘过滤。每个数字对应一个前缀宽度，点击查看尝试状态、模型排名、证明拒绝理由或实测记录。页面内嵌本批数据，允许离线阅读。模板静态指令 ID 仅用于复核，不在不同设计间转移。

## 逐位置真机搜索

按冻结的 online.batches 逐轮分配，可因停滞、时间或全局上限提前停止。full 和 feedback 每轮最多选择 position_parents=3 个父版本。复合父项必须重建控制变换并重新证明，无法匹配时拒绝，禁止直接复制旧位置或丢弃控制动作。position_attempts=1536 限制提案次数。在保留强对照和离线回放后，按 position_share=0.25 对剩余名额取整，有余量时至少预留一个。缺额允许其他方向补齐。原 shares 作用于其余名额。可将 position_attempts 或 position_share 设为零做关闭对照。具体动作见 [调度编辑器](../../../../asm_opt/doc/SearchSpace.md#逐指令编辑)。

对合格候选做完整语义证明、汇编和二进制去重，按相同主循环协议比较。记录同批 incumbent 的增量 increment，正收益且超过 parent_epsilon=0.0005 的优胜者可记为 advance 并继续探索。search_epsilon=0.001 用于停滞判定。探索允许噪声，不把多轮初筛相乘当作性能证明。交付仍按原基线、两次独立面板和 min_speedup_ratio=1.01 判定，未达标保留基线。

positions.html 内嵌 positions.json 的数据，可切换设计、轮次与父版本，过滤指令文本或只看实测，点击目标查看动作、拒绝原因或速率。位置区间是硬依赖域。复合动作单列，重复路径不重复计为独立上机。verify 从证据重算位置汇总、回放上机编辑并核验探索增量。旧交付按原证据校验。没有外部 AI 依赖。

### 变换与证据索引

变换的约束和算法只在[公共引擎](../../../../asm_opt/micro/README.md)维护。[注册表](../../../../asm_opt/micro/composite.py)决定已证父项能继续应用哪些动作，禁止由输入中的名称动态装载。单个开关仅表示允许提议，实际生成还受策略、wait_level、父程序、release_share 和剩余预算约束。区分引擎缺省值与 online_joint 实际启用的开关。

| 核查方向 | 入口与证据 |
|---|---|
| 跨等待与屏障 | `cross_wait`、`cross_barrier` 查 proof.crossings 的原始 ID、实际反序对、基本块和 step 边界。访存不能跨屏障。跨越同步点不授权修改等待计数 |
| 请求与计数器 | [普通等待](../../../../asm_opt/micro/README.md#分段等待的多级阈值重建)逐路径复核 VM、LGKM 在途请求、首用和覆盖。控制变体的插入、删减、重定位和提示须核对各层二进制。S_CLAUSE 对照按 proof.control 关联 |
| 释放、换色和地址链 | [寄存器版本](../../../../asm_opt/micro/README.md#地址寄存器版本与首批完整消费者)核对 CFG 活性、完整消费者、回边与下一次覆盖。检查 lead_cut、lead_color、lead_queue、local_release、va_window、edge_lead 的父链和计数器投影 |
| 复合调度 | [多层变换](../../../../asm_opt/micro/README.md#多层变换后的位置映射)按 Frame 恢复当前 PC 和作用域，核对 demand_wait、braid、gap_cover、ready_gap、entry_wait、reuse_tail。末层 prune_wait 还需验证删除后保留指令和时钟窗口 |
| LDS 与同步位置 | lds_order 需要[全 TG 地址互斥](../../asm_opt_plugin/doc/LdsAlias.md)。barrier_slot 和 release_slot 各自需要已验证的置换证明，不能用屏障作请求已排空的证据 |

`race_after` 控制开始分层的轮次。`protected_leaders` 只在限定轮次内保护本批已确认的领先项，不增加配额或绕过耗尽和时间上限。决赛提名启用 `panel_diversity` 时在 top 名额内兼顾稳健增益、最少周期和最近晋升项。只用已复测变体。是否替换原版由[独立确认器](../../../../asm_opt/confirmation.py)及[工作点](../workpoint.py)判定。计时超窗、设备错误和恢复规则见[故障与恢复](../AGENTS.md#故障与恢复)。

### 固定交付后的搜索空间审查

只在交付冻结、完成核验后单独运行。不要将输出传回优化器。OLD 为含有 baseline 与 search 的已完成批次，OUT 为独立固定实验根目录。均从 GEMM 根执行。

```bash
export PYTHONPATH=../..:S1_design:.
python3 -B -m S5_isaOpt.test.replay_fixed "$OLD" "$SYMBOL"
python3 -B -m asm_opt.test.lineage_audit "$OLD/search" "$OUT/search" "$SYMBOL"
```

第一项只使用旧动作和排列，按当前引擎重新构造 Flat 源码和证明并核对摘要。第二项按实际机器码摘要比较已测父子关系，独立列出无法追到基准的投影父项。已测关系有变化时先核查预算、轮数、其他候选的竞争和证明拒绝记录。能够重放不保证搜索器会在固定预算内发现该变换。两项检查都不取代真实硬件的独立确认。

## 离线搜索与回放

从 GEMM 根目录执行。BASE 为真实 GPU 验证包，包含同一计划的 HIP、结构化 ASM 和 Flat 三种回执。已有完整离线交付也只继承原始 ASM 基准。NEW 是命令打印的新目录，以下两个入口择一运行。

```bash
python3 -B workflow.py offline optimize --from-asm "$BASE" --search-mode standard --isa-limit 16
S5_isaOpt/run.sh --offline "$BASE" --isa-limit 16
```

`python3 -B workflow.py offline resume` 沿用离线检查点。`python3 -B workflow.py offline --verify "$NEW" --replay` 复核冻结的工具与模型、来源、真实基准证据、变体证明和模拟结果。检查每个父项的 predictions.json、proposal、proof、recommendations、实际导出源码和 handoff。保留原始 ASM。未收敛变体不评分、不推荐、不导出为首选。使用 `--search-limits` 调整模拟预算时遵守[公共评估配置](../../../../asm_opt/doc/Fidelity.md)。`--isa-limit` 只计去重且认证成功的子版本。

[Flat 独立审计](../../peekperf_regression/flat_audit.py) 的 freeze 需要 LLVM，`--limit` 含父项。`--infer-groups` 可用于关闭插件软分组，`--limits` 指向含 `{"structural_hints":false}` 的 JSON 时关闭结构提示。`--sweep` 单独检查详细模型首选的邻域。measure 和 [confirm_flat](../../peekperf_regression/confirm_flat.py) 仅在显式授权下用新目录串行执行。独立的 [K32 主循环测量](../measure_core.md#离线候选的真机主循环复核) 有自身 ABI，不会发布为 Online 胜者。

<a id="7-回归测试"></a>

## 回归测试

在 GEMM 根目录运行。第一组默认仅需源码和必要的编译工具，不设置真机专用环境变量。第二组的 BASE 指向与当前模型匹配的完整真机 ASM 包，测试在隔离副本中重建并比较一键及分阶段结果。超时可按环境调大，不得缩减生产搜索预算。依赖旧工作区的测试需另设 [GEMM_TEST_ASM](../../asm_opt_plugin/doc/DesignDoc.md#p8--完整展开路径)，没有匹配材料时报告跳过项。

```bash
PYTHONPATH=../..:.:S1_design python3 -B -m pytest -q --import-mode=importlib ../../asm_opt/test asm_opt_plugin/test S3_asm/test S5_isaOpt/test
GEMM_TEST_VERIFIED="$BASE" GEMM_TEST_TIMEOUT=3600 python3 -B -m pytest -q test/test_offline.py
```

核查错误控制流、越界动作、同一父项的路径与物理版本、二进制、配额、反馈、预取失效、时间窗和证据篡改。修改公共模块时另按 [gfx1100 验收](../../../../AGENTS.md)对已提交快照做隔离检查。纯 CPU 验证不能替代独立真机确认。

## 历史兼容说明

旧整核工作区通过 [engine.py](../engine.py)、[audit.py](../audit.py)、[replay.py](../replay.py) 和 [selection.py](../selection.py) 解释。其四父项、固定模板、整核 HIP event、K 拟合、L1/L2 和 selected 分版仅用于对应交付。原有数据、审批标准及重建要求见[历史验收记录](../VALIDATION.md)。禁止将旧成绩与主循环双时钟结果合并排名或借用旧输入补齐新证据。

### 跨轮反馈

新 AUTO 记录用 `feedback_protocol=paired-feedback/1` 标识排序规则。仅在本设计同一已晋升候选的原确认块和后续在任复测块各自稳定、工况不再可比且复测与最近在任确认可比时启用。沿用 `workpoint.comparable`，不指定目标频率。父项、探索伙伴、切点和多样性提名中的绝对周期排序优先使用可比证据。旧工况候选有可比复测时，使用最近一次在任确认中位数，基准也可比时按同块配对比值更新相对排序。没有可比复测的候选保留相对探索机会。此视图不更改原始记录、晋升、实测预算和最终判定。

串行生成、预取和回放仅消费该设计当时已完成的轮次。旧归档缺少此字段时使用原规则。测量协议与反馈版本独立，修改反馈不能证明跨工作点的性能等效。
