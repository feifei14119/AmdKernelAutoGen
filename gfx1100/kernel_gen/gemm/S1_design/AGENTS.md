# Design · 流水与稳态上界

**Peek Perf 全宽路径**　先读 [转置 WMMA 与交替 TileN](../knowledge/epilogue.md#转置-wmma-与交替-tilen-的-b128-写回) 和 [预取期间清零](../knowledge/prefetch.md#用结果清零覆盖首轮预取)。所有 global_load/store 和 ds_read/write（含 ds_load/store）必须为 B128。优先零交换，确无可行映射才允许有说明的极少量 v_permlane 系列 swap，禁止 ds_permute 和 ds_bpermute。设计时联合考察转置、组内和跨 TileN 交替取列，冻结输出所有权、向量对齐、槽容量和首次预取至首次使用间的独立清零工作。列出后端缺口，不把不支持的组合当作已覆盖。

默认 Peek Perf 全流程自动使用 B128，不需传参。核对所有入队项冻结 `writeback.n_permutation=16`、compact 和 16 字节宽度。拒绝窄访存，禁止用旧对照路径替代。历史冻结计划仍可复验。N64 跨 Tile 交替与 XOR 写回仍是待扩展策略。

**第一准则**　依据 Algorithm 在宏观层分析依赖与稳态吞吐上界，保留合法流水多样性。具体机器指令的穿插、变换与反馈均交给公共 asm_opt。

先读 [gfx1100 GEMM 优化指南](../knowledge/README.md)。先对照原始 B、预排布和 LDS 转排，再从输出所有权推导网格、分侧环、片段释放与 wave 错峰。记录摊销、首触、热代码和 IR 缺口。各项策略的启用和证据要求见[根入口](../AGENTS.md#使用知识库重新实现-peek-perf)。

**知识应用检查**　把适用经验落实到可表达的策略、冻结参数和验证用例。检查真实入队覆盖与未启用原因，不能仅引用指南或把现有预取改名。保持原有基线可作对照。

**先读 [Algorithm](../S0_algorithm/AGENTS.md)。** 进入 Design 前运行 `python3 -B ../workflow.py algorithm --json`，结合 [数学参考](../S0_algorithm/gemm.py) 确认索引、独立输出、归约依赖、部分和活跃期及跨行列复用。不要把演示的切片顺序、尺寸或 tile 写死为流水。新 plan 须核对 algorithm、automatic.algorithm_sha256 及每项候选使用的具体问题。若数学语义超出 Design 能力，先扩展语义检查和独立验证，禁止静默沿用旧假设。

**输出**　正式 Online 使用 `S1_design/out/<batch>/` 保存本批机器证据。按照 [Web 报告契约](../AGENTS.md#报告与中间产物)，Design 页的下拉选项与入队 ID 一一对应。切换候选时同时核对 M/N/K、每 WGP 的 TG 数、每 TG 的 wave 数、每 wave 和 TG 的 M×N、每轮 K、资源用量与余量和图中的候选。引用本批硬件快照、明确估计口径，禁止把峰值、预估值或主候选几何复制到所有行。完整工作流结束后统一检查 `S7_report/out/index.html`。

离线 Design 只生成计划和流水，不能作为 HIP 或 ASM 的正确性证据。

**Pipeline 筛选标准**  新任务默认使用 `--objective steady`，固定 MNK 和 Peek Perf 均优先选择 coreloop 稳态有效吞吐最高的方案，同分再比较单位有效工作量的整核周期。Peek Perf 反推的 MNK 随候选变化，两种模式的 steady portfolio 都只交接主循环名义并列第一的代表。用户要求整核最快时，用相同的固定 MNK 和 `--objective kernel` 比较完整的首填、主循环、尾段和写回时间，考虑派发下界。通过 workflow 运行时把 Design 参数放在 `--` 之后。检查 plan.objective 和实际排序，不将此选项扩展到 S5 计时目标。旧 launch 与单片段写回数据保留原口径回放。

**知识审查**　设计前必须读取 [知识目录](../knowledge/README.md) 与 [策略清单](../knowledge/strategies.json)。检查物理打包对照集合、可配对轴和取指距离。使用 [knowledge_review.py](knowledge_review.py) 交接每项适用性、冻结证据、未入队原因、模型或后端缺口。禁止通过删条目或跳过校验继续。检查主报告“策略”表和实际验证队列，不能把可选开关、缺少标定或下游任务记成已启用。新增策略同时完善知识章节、清单、适用判断、搜索约束与正反测试。

**写回交接**　评估输出所有权、输入列置换、跨 lane 交换、LDS 转排、写出宽度和尾块。不能在 S1 选 C 地址寄存器、等待指令、排空分组或物理发射顺序。缺 IR、同步证明、模型或后端时记录缺口。保留单次逻辑写回，整核收益须独立验证。新 plan v3 的 schema_version 为 2，历史 schema_version 为 1 的计划按原字段回放，禁止把历史写回策略带入新计划。

整块 FP16 RCR Product 默认分析直接 b32、[LDS 转排](../knowledge/epilogue.md#经-lds-改变写出分工)后 b32/b64/b128 及硬件默认取指、取指前瞻 1/2/3 行。显式 `--inst-prefetch-distance` 固定该轴。检查索引 `product_space` 里的实际可行宽度、指令数量、额外流量、容量、驻留和取指距离。检查 `automatic.coverage.product_controls` 的每个单因素对照都带父代进入 `validation_order`。检查每个核心的直接写与预测最优写回均在队列内。选一个覆盖范围广的代表，在同一核心分别改变一个宽度、布局或片段批量维度，实际可用时覆盖单片、分批和整 wave。额外取指档保留对应的默认父代。查看 `automatic.coverage.control_budget`，未覆盖与严格排除分开报告。

核查输入释放、wave 独占区、TG 峰值用量、C 基址和 ldc 对齐。尾批按实际片段数计算，行填充不写入 C。对照 [有限 K 和写回](doc/DesignDoc.md#写回物理空间与整核周期)，确认仅替换一次旧写回、无重复流量。区间标记 `certified=false` 时只允许排序和预算取舍。取指距离不作为速度保证。检查页表触达、GL2 提示和指令预取各自的证据，不能互相替代。只做功能验证时交付流水、HIP、结构化和 Flat ASM 即可。

Design 本身已离线，无需增加另一套搜索逻辑或传 --offline。根目录的 `python3 -B workflow.py offline` 使用同一 gemm_design.py 和 plan v3。全流程中若已单独搜索，保留计划和全部同名 pipeline JSON，回到 GEMM 根执行 `python3 -B workflow.py offline --gpu --plan "$plan"` 并核验最终交付。后续生成器不支持的结构按原 ID 报告，不能倒推改动 Design 的验证队列。

在 CPU 上只读硬件快照，按 macro-bound-v2 求吞吐上界。Design 负责数据流、资源、依赖、窗口与同步，初版 HIP/ASM 实现保留语义和逐输出 K 顺序。完整流程由 [根入口](../AGENTS.md) 在 Online 或离线入口运行本阶段一次，交付后继续 HIP。ASM 负责操作组排程，isa_opt 调用公共 asm_opt 完成逐条指令穿插。下文命令用于独立设计。

用户未限定止于 Design 且具备真机验证环境时继续 HIP → ASM → isa_opt。逐项传递本次 plan 与 pipeline。ASM 输出唯一的结构化与 Flat 源码对，isa_opt 组织验收，指令级搜索由 asm_opt 执行。

以下命令的工作目录为 `gfx1100/kernel_gen/gemm/S1_design`。独立任务在本阶段 `out/` 新建工作目录，保存 plan、各候选流水、视图和硬件参数需求。完整 Online 不要求另跑一次独立设计。

## 1. 确定硬件快照

三项历史探针已停用。新增驻留和发射测量统一交给 [gpu_sim_prob](../../../hw_prob/gpu_sim_prob/README.md)。issue_trace、lds_residency 仍为兼容命令及快照键。wmma_issue 键只读冻结历史基线。

Design 默认只读 [hw_profile/rx7900xtx.json](hw_profile/rx7900xtx.json)，指定其他文件用 `--profile FILE`。缺少必要数据时报告原因，选配曲线的近似和风险记录到探针清单。不要在离线设计流程中运行硬件采集。

默认使用 [离线自动调度](doc/DesignDoc.md)。查看 `automatic.coverage`、automatic.stop 和各结构的反馈记录、场景前沿、资源权衡、校验摘要和待补探针。在本阶段保留 `.candidates.json`、`.search.jsonl.gz`、`.candidates.html`、`.missing_probes.json`。需要未进入主 plan 的候选时使用 `python3 -B gemm_design.py extract PLAN ID NEW_PLAN`，保留原宏观约束和参考程序。

### 检查参数与交付需求

- 独立审计先创建本阶段输出目录，再运行 `python3 -B hardware.py audit --report out/audit.md`。检查本次问题时在正式命令上加 `--check-profile`，使用独立报告名。完整契约不通过时仍按用户的实际组合检查。正式搜索自动执行同样的检查。
- 保留主报告旁的 `.probe_requests.json` 和 `.probe_requests.md`。核对快照 SHA-256、条件、来源、单位、替代依据、受阻范围和敏感性。P0 只阻塞缺参组合，部分可算时说明 `profile_check.coverage_limited`，禁止声称全局最优。无解时交付清单和失败原因，不沿用同名旧 plan。
- P1 标明首选集合变化，区分并列变化与完全替换。P2 记录近似与尚未验证的模型假设。P3 交给 ASM。多参数场景不得归因到单一字段，未评估项的影响未知。保留自动搜索的合法候选用于后续验证。
- 根据 action 区分输入校对、提取已有记录、补采、扩展测试、新探针、改进模型和 ASM 研究。禁止 Design 自动运行 ensure、refresh、任何探针、ROCm 或网络请求。新增模型参数必须同步更新 `requirements/` 的声明、来源、降级和离线缺项测试。详见[反馈契约](doc/DesignDoc.md#硬件参数需求与离线反馈)。

### 独立硬件标定

用户要求重测时运行 `python3 hardware.py refresh`，成功后原子替换同一文件。`python3 hardware.py issue_trace` 自动重复采集 ATT 和 shader 计数器，剔除跨次异常值，更新 1、2、4、6、8、12、16 wave/TG 的 WMMA 持续周期及 LDS b32、b64、b96、b128 发射曲线，详见[探针说明](../../../hw_prob/gpu_sim_prob/README.md)。`python3 hardware.py compute` 更新单 wave 计算指令节拍和同一累加器的复用间隔，`python3 hardware.py gl1` 更新 GL1 读带宽，`python3 hardware.py lds` 更新 LDS 分指令宽度的读写带宽、读写后立即等待的完成周期和各 TG wave 数的屏障节拍。仅在用户要求的独立标定中按清单补测，再用相同约束检查新旧快照。真机采集需要 ROCm 和目标 GPU，重放完整快照只需 Python。

LDS 驻留使用 [gpu_sim_prob residency](../../../hw_prob/gpu_sim_prob/README.md) 探针。用户要求补测时运行 `python3 -B hardware.py lds_residency`，再离线审计。核对 `captures.lds_residency.derived`、按 WGP 计数的原始分布和 HIP API 对照，禁止直接把 HIP shared_per_mp 当作 WGP 容量。

## 2. 生成 plan v3

- 在本目录按下方[独立 Pipeline 合成](#独立-pipeline-合成)示例新建目录。固定形状用 `python3 -B gemm_design.py M N K --json "$out/plan.json" --report "$out/plan.md"`。FP16 峰值交接按下方完整命令执行。固定峰值问题时另加 `--mnk M N K`。尊重用户指定的数量、布局、类型和约束。
- 独立运行须显式指定本批输出路径，不要在当前源码目录留下计划。以成功命令输出的 plan 为准。不要改写冻结行、沿用其他轮次或按几何替换候选。
- FP16 峰值完整流程的默认组合读 [探索几何](search_space/exploration.json) 和 [合成轴](search_space/synthesis.json)，联合交接分区和未分区 Product。单独调用 gemm_design.py 只传 --portfolio 而省略 --synthesize 则读 [独立字典](search_space/portfolio.json)。必须把整个 validation_order 交给 HIP。Peek Perf 先按全局名义吞吐并列第一筛选，再在同分集合中按设计排序取至多 8 个基础代表。显式预排布对照也必须同分。分组覆盖留在 CPU 评分和归档中，禁止低分组冠军补位。直读每片深度和单套延迟片段通过 `fragment_depths` 配置，详见 [DesignDoc](doc/DesignDoc.md#多路径与片段级轮转)。指定独立 --search-space 会替换交接字典。
- 单独执行设计而不传 `--portfolio` 时沿用通用大空间搜索。此时 `--representatives N` 从全量已评分集合的名义第一中选至多 N 个代表。使用 `validation_order` 交接，说明请求数、同分数和实际数。普通 `--candidates N|all` 和 `--diverse` 用于查看更多方案，默认仅交接首选。两种选择方式互斥。明确要求某个 ID 时，可从归档提取为单独 plan 后验证。
- `--log [PATH]` 可保存 gzip JSONL 和摘要。资源初筛按原因聚合。检查 `automatic.coverage`、停止原因、场景、候选索引及 `assessment`，说明未搜索的范围。
- 搜索空间由 [默认字典](search_space/default.json) 或 `--search-space FILE`（兼容 `--strategies FILE`）指定。峰值默认 4 wave/TG。联合搜索加 `--waves-per-tg 4 8 12` 或用 [联合字典](search_space/peak-4-8-12.json)。多值轴覆盖同名列表，显式 wave_grid 等其他约束仍生效。通过 `--list-strategies` 检查配置。
- 重新做开放波数的峰值设计时，在完整 FP16 Product 参数上追加 `--wave-range 1 16 --pre-shuffle`。逐组检查合法率、三类证据的加深搜索和 A、B、AB 匹配对照，参见 [多波数与预排布](doc/DesignDoc.md#多波数与预排布)。禁止把外推上界当作实测或沿用上批赢家。
- 峰值搜索按 wave 分组，需兼顾各 LDS 槽数时指定 `--coverage waves_per_tg lds_buffers`。逐组核对 `automatic.coverage.groups` 的初筛、尝试、合法数、最佳 ID 和未覆盖原因。预检或失败时查 `.probe_requests.json` 的 `search_groups`。需要每个有评分的组都实施时用 `--group-winners`，允许组间不同分，不与其他选择选项同用。
- 新增依赖或结构要同步改图生成、槽检查、独立验证、上界、标定需求与测试。禁止硬编码指令插入顺序或用 AI 分数替代模型。

## 3. 核对交付

1. 对每个入队 ID 分别核对 `problem`、`launch_contract`、`implementation.paths`、块与 wave 几何、LDS/copy/fragment 槽、资源、关键链、窗口余量、稳态主循环单轮上界。标明是否存在不完整轮和掩码。
2. 首选对应 `*.pipeline.json`，其余对应 `*.<symbol>.pipeline.json`，各有配套离线 HTML。核对 plan、语义和 IR 摘要，保证 `order_role=reference_only`。指定 ID 重导用 `python3 -B gemm_pipeline.py build PLAN OUTPUT --symbol ID`。旧流水缺少 `model_timing` 时从原 plan 重新 build，再用 `python3 -B gemm_pipeline.py web INPUT.pipeline.json OUTPUT.pipeline.html` 导出。检查模型时间轴、逻辑顺序和理论调度窗口，切换轮次与时间单位核对首填、跨轮预取、等待及写回。示例时序只用于解读步骤，不得用于排名或指定 ASM 发射顺序。只读预检用 `python3 -B ../S3_asm/validate.py PLAN --stage all --dry-run`。
3. 在本批输出目录保留 plan、完整归档、索引、设计与缺项报告、所有入队流水文件和验证顺序。缺少真实实现或测量时只报告模型结果。离线回归用 `./test/run.sh`。

单 LDS 槽不等于单片段。若流水存在下一轮首读与本轮末次计算的合法重叠窗口，检查参考顺序是否保留该窗口，具体见 [单槽说明](doc/DesignDoc.md#单槽参考顺序与实测反馈)。变更参考顺序应以相同语义、资源、上界和短 K 路径回归。不要用单个实现的 ATT 停顿改写理论上界。

派发标定使用 [dispatch](../../../hw_prob/dispatch/README.md) 外部 CO。确需独立补测时执行 `python3 -B hardware.py dispatch`，只更新已有快照中的该项。先看 1 TG/32 线程和 48 TG/128 线程对照，以及预热和批次。历史 ASM host 的 --dispatch-probe 使用不同的加载与计时条件。不得把它当作当前 isa_opt 的恒定派发代价。Design 搜索与审计只读快照。

### 峰值验收

默认 peek-perf 按稳态有效吞吐排序，同分先比较整核单位工作周期，再比较 transfer_pressure 与资源。检查 math_fraction 与 uncovered_cycles，不能把资源效率等于 1 当作 WMMA 饱和。默认 portfolio 在预算内遍历字典，报告尝试数、资源拒绝数、未覆盖数及方形和矩形代表。对照真机使用 DRAM 场景和轮换地址测试，同址预热只作独立对照。

候选 assessment.lifetime 用周期展开后的 copy、A/B 片段逐版本检查先定义再读取、末用早于覆盖、活跃峰值不超过物理槽。只按 coreloop 计算，理论吞吐和重叠搬运压力仍优先。同分再比较紧邻复用比例、可用片段余量、平均存活量。这里是宏操作位置，不能当作 ISA 周期、可安全省略等待的依据或保证能分配的连续寄存器数。

## 独立 Pipeline 合成

用户明确只做 FP16 峰值 Design 或探索 Pipeline 时默认执行以下命令。只读、固定条件复核或用户明确指定字典、范围、预算时遵从用户要求。完整实现由 GEMM 根入口生成同样的冻结计划。

```bash
mkdir -p out
out=$(mktemp -d out/synthesis-XXXXXXXX)
python3 -B gemm_design.py --mode peek-perf --portfolio --synthesize --materialize-seeds \
    --json "$out/plan.json" --report "$out/plan.md"
```

1. 峰值合成默认读 [探索几何](search_space/exploration.json) 和 [合成轴](search_space/synthesis.json)。用 `--search-space` 和 `--synthesis-space` 独立配置。内置 FP16 探索字典默认按硬件快照扩展一层流水参数。用 `--pipeline-probes N` 调整各轴探测层数，0 保留基础网格。检查 `--list-strategies`、`strategy_dictionary`、实际评分集合和交接集合，分别记录入池前后覆盖。显式指定 `--tile-k`、`--stagger` 或其他流水轴会锁定相应值。控制每个父项的逻辑结构提案上限用 `--synthesize N`，控制共享总评估预算用 `--evaluations N`。多 wave 使用 `--waves-per-tg 4 8 12`。详见 [合成规则](doc/DesignDoc.md#独立-pipeline-合成)。
2. 检查 `automatic.coverage` 中的 groups、synthesis_paths、derived、derived_pool、derived_rejected、derived_deferred 和 derived_legal。分路径检查实际评分的 TileK、混合深度、非对称环、不同提前量、跨 TileK 换组。明确未生成、初筛淘汰和因预算暂缓的差异。按稳态有效吞吐、重叠搬运压力、生命周期和资源排序，禁止为单个尺寸指定胜者。
3. 重放首选和至少一个非代表方案，检查 cells、phases、release、跨轮 RAW 与 WAR、每侧环和发布。若扩大预算或定向探索找到同吞吐低搬运压力的方案，先检查机制和剪裁是否漏选，不要将某个候选 ID 写进搜索规则。
4. `war_release=last_issue` 是设计上界。不能将发射结束当作真机源寄存器安全复用证明。探索的 validation_order 用作代表索引。仅做 Design 时交付独立报告和视图后停止。若用户明确要求验证合成代表，使用 [独立真机验证](../S3_asm/AGENTS.md#合成代表的独立真机验证)。完整流程默认带 --materialize-seeds。仅验证分区合成代表时可显式改用 --products-only，不要同时传两者。

### Online 同时交接未分区与分区结构

对 FP16 peek-perf 使用 `--portfolio --synthesize --materialize-seeds`。在构造依赖图和计分之前，把未分区候选表示为一组覆盖全部输出的乘积单元。每个操作数各自声明片段深度、提前量和 LDS/copy 环。分区候选继续使用合成得到的单元分组。两类共同经过资源估计、生命周期、等待验证、模型评分、冻结和后端生成，按来源分别选代表。查看 assessment.uniform_seed 和 rejected_counts.unsupported_seed。单槽在写入前额外执行跨 wave 释放，无预取必须等本块所有累加器完成后才能发起下一块的共享加载。仅做抽象探索时可省略此选项。不能由一个入选方案推导出其他形状也已通过真机准入。

Mode 2 操作数布局由 hw_profile 中的 operand_layout 独立标定。离线只读取快照，缺项时报告采集需求并保留原有计算口径。显式硬件校准可在 Design 目录用 `python3 -B hardware.py operand_layout --json 新快照路径` 更新快照副本，避免覆盖冻结的试验输入。使用三次独立标定，按相对 VGPR 余数合并，轮换源验证不参与分类。仅用有实测依据的 ISA、wave 数和布局，不外推到其他配置。

评审计算满覆盖的设计时检查 `assessment.joint_service`。同时报告最低搬运压力代表和有联合时间表的代表。未构造不意味着不可达，已构造也只是在宏观资源假设下成立。比较时区分物理可驻留上限、网格分配的 TG 数和实际测得的驻留分布。

对满覆盖候选还要审查 `assessment.conservative_service` 和 `assessment.reuse_window`。前者要求计算组完全结束才释放且每条搬运通道按请求顺序服务。后者在 K 切片顺序执行的假设下给出与组内排列无关的必要窗口。报告中区分名义上界、两种时间表和窗口上的反例。保守求解未成功不能解释为硬件不可能，也不可把时间表翻译成强制 ISA 顺序。

检查 `leads` 时区分 LDS 片段读取与全局预取。片段提前量 0 表示在消费切片前部发起读取。应复核物理槽旧消费者、发布、读完成和多相位首组依赖，特别检查单槽、最后一次循环和非整批收尾。查看 `automatic.coverage.refill_frontier` 和实际评估数，不能将初筛的父项数当作可用设计数。

比较保守对照时核对 `conservative_service.control_policy`。有 `blocking-barriers-and-explicit-waits-v1` 的见证还对屏障阻塞及每个抽象等待组预留发射时间。旧证据只检查完整释放和按序服务。不同版本的构造比例不可直接比较。

检查 `independent_frontier` 的探索机会，以及 A 经 LDS、B 经 LDS 两种单侧路径的真实评估数。`interior` 为直读侧保留一代释放间隔，支持与 boundary 联合。审查高复用者时还要核对物理轮换周期和寄存器余量。不能把上轮几何、片段深度或提前量抄入新一轮策略。

对照 `conservative_service.demand_windows` 和 `sensitivity`。分别报告全周期平均压力、局部必要区间、固定时间表的依赖余量和独立扰动后是否能重建。严格区分固定顺序的反例、启发式没有找到解、模型构造和实际执行。

检查 `assessment.rotation_tiles` 和交接理由。合成代表集包含每种波数在保守构造最高吞吐组内的搬运压力、物理周期、VGPR 非支配点。逐项核对逻辑 TileK 数、真实物理轮换周期和完全展开后的代码规模，尤其注意物理周期大于或等于实际 TileK 数的实现。

审查同一机制在不同 copy 容量下的实际评分数量。若容量变化只留下最大槽数，检查父项和派生项的双重筛选。等成本点同时报告扰动重建和局部窗口差异，不可把个别测量值或历史胜者写入分配策略。

有 `pressure_floor` 时，按声明的 wave、操作数布局和独立物理槽分配契约核查路径下界。报告首选与放宽域下界之间的百分点差。放宽问题不提供可执行方案，不得据此直接生成候选、标记达到真实硬件上限或跳过下游验证。

峰值 Product 合成时 `search_space/synthesis.json` 的 `grid_orders` 可限制 TG 扫描为 ["N"] 或 ["M"]，默认比较两者。检查候选索引 traversal 的服务量、冻结 m_fast 与下游的坐标映射。不得把模型中相邻 TG 共享面板当成实际驻留或命中证据。

峰值合成的保守构造成功时，核对 independent_panels 对照中的压力、周期及服务证明，按 scheduler.locality.independent_panels(profile) 和原周期回放。约束在本地去除跨 TG 面板共享，不改变物理矩阵或名义排名。不得把该对照称为 DRAM 实测。

除 independent_panels 外，峰值 Product 还需查 separate_k_lines（相邻面板不复用缓存行）和 separate_both（同时去掉两种共享）。每个成功时间表按 scheduler.locality.scenario(profile, name) 和名义周期重放。不要混用情景或用最乐观／最悲观的一组替代实测。

## 共享片段槽

默认合成同时比较独占分配与跨片段共享。用 `allocations` 限制物理派生轴，未声明此轴的自定义配置只派生独占方案。物理扩展也占用总评估预算。检查 `streamed_proposals`、`streamed_pool`、`streamed_legal`，核对各路径及 wave 的数量、保守构造和代表。对共享侧以 `fragment_pools` 判定槽位，不能直接相加逻辑深度。每个相位从末次使用验证覆盖，包含跨 K 切片和排空。独占槽压力下界及复用窗口诊断不得外推到共享侧。详见[共享槽分配](doc/DesignDoc.md#共享槽分配)。

`pressure_floor.assumptions` 为 `one-staged-pool-packed-fp16-rcr-v1` 时，下界已包含单侧共享与独占的放宽域，按[共享压力约束](doc/DesignDoc.md#共享侧的搬运压力下界)解释。检查提取后的 wave 数和布局。上界或下界不能用来代替保守时间表与真机复验。

核查全情景联合非支配点是否交接，按 wave 分开比较名义与各对照压力、轮换周期、VGPR。情景分别构造仅说明存在相应资源安排，不能宣称已找到跨情景统一的指令排序。

统一 Product 路线可通过 `--vgpr-buffers` 显式比较更深的片段环。对比压力放宽域时区分不附加发射条件的 minimum 和连续满发射必要条件 continuous_math.minimum。二者都只用于事后分析，不作为候选、超参或跳过验证的依据。

若要判断多个情景是否能共用同一份时间表，查看 `assessment.common_calendar.sources`。必须从同一个来源取固定时间表，按名义配置及每个对照重新验证，不能拼接不同来源的局部结果。

检查低预算下是否也能进入少依赖缓存复用的候选。物理面板补充采样属于预算分配，不要把它当成新的访存代价或硬件准入门槛。对照实际使用的硬件快照、候选访问范围、保守时间表和固定时间表。

当服务证明含 `panel_policy` 时，按 [完整向量包的分组服务与回放](doc/DesignDoc.md#完整向量包的分组服务与回放) 从冻结 IR 重建对应组。确认跨周期消费者会合全部组，检查所有情景使用同一时间表的证明。不能把分组当作额外 copy 槽、提前释放许可或已实现的 ISA 排程。

新合成计划将服务证明摘要随候选一起冻结。重建时同时验证 `service_contract`、`service_sha256` 与实际证明，禁止补造缺项。仅在整面板分配、连续满发射并取消两种共享时，才可与 `continuous_math.separate_both_gl2` 比较，不能把 GL2 必要带宽当作实测效率。

对声明 `store_addressing` 的新合成计划，核对 [整行平移复用 LDS 写地址](doc/DesignDoc.md#整行平移复用-lds-写地址) 的物理容量与 `address_pool`。比较分组完整释放的统一时间表时，使用同口径的 `full_group_gl2` 下界。

核查 [同容量的预取依赖覆盖](doc/DesignDoc.md#同容量的预取依赖覆盖) 时区分写后复用与空槽预取，分别检查实际依赖和预算覆盖。禁止据 recycle_frontier 或 recycle_pool 单独推断性能。

整面板无法构造时允许按切片公因数、切片数以内的包数因数、单个完整 TG 向量包依次细分。查看 panel_policy 并从物理访问重放。模型按面板平均带宽分配服务，不能把拆分解释成独立的缓存命中测量。

对共享片段池，另查 streamed_alternative_frontier、streamed_alternative_pool 与实际环依赖。极小预算计数允许为零。若扩预算后整类仍为零，分别排查父项去重、物理容量、提案轮转和服务构造。

新合成计划的 [全局读取按整行平移](doc/DesignDoc.md#全局读取按整行平移) 需核对按侧地址周期、VGPR 实际节省和额外标量发射。分组后复验首包地址依赖、累计发射量及独立的访存请求总量。不得把地址平移视为免费。

探索配置的 [FP16 重复范围](doc/DesignDoc.md#用寄存器约束枚举-fp16-外积) 按完整外积的必要 VGPR 条件展开。核对 --list-strategies 与冻结的整数对列表，并检查 streamed_rebased_frontier 与 scalar_pool。不能把通过几何准入视作可用流水。更改几何或提案排序时，除首选和统一表，还需检查短物理周期、VGPR 占用与搬运压力的取舍。

峰值交接核查 `assessment.control_calendar`，单列动态基址及逐 TileK 控制下的四情景同表结果和未构造原因。与原保守表、名义上界和实测效率分开报告。检查默认交接包含同波数通过该检查的名义与双去共享压力非支配点。见 [逐 TileK 控制检查](doc/DesignDoc.md#跨缓存情景的逐-tilek-控制检查)。

控制表成功时核对其 `counter_calendar`，区分原表、重建和已覆盖等待。复核逐情景 VMEM 完成前缀、LDS 全排空与周期接缝，不得把估计后缀写成硬件队列容量或沿用为 ISA 立即数。原始成功与重建成功分开报告。见 [计数等待检查](doc/DesignDoc.md#同一张周期表的计数等待检查)。

跨情景计数未通过时，另查 `assessment.nominal_control`。只在名义流量下重建和重放的时间表须单列。按 wave 数核查各自吞吐首档中通过计数检查的最低压力代表是否已交接。不得把名义单表计作四情景同表。

对四情景控制和计数均通过的计划，另查 `assessment.service_stress`。说明 `--service-stress` 的假设比例、成功数和失败位置。核验同一最终表在原始及不利端点各四种情景的起点与依赖，并检查额外交接的压力前沿。敏感性假设不能替代探针或真机数据。

启用 `independent_control` 的新计划，全部具有遍历分析且名义计算满发射的 Product 都应具有局部性及控制检查。不得用普通保守求解失败剪去整项。检查普通路径未解而独立控制表通过的情况。

新计划回放计数表时，检查每个计算组的内部发射节拍与其他组共享通道的交集，尤其是屏障和基址更新。按 `math_cadence` 处理新旧计划。未解不能作为 ISA 无解的结论。

某种分包能满足服务约束但不能满足等待和节拍时，继续尝试其他不重复的完整分包，直至得到经回放的计数表或用尽可选布局。不得把首张普通服务表当作唯一可能的顺序。

C 转存的 LDS 容量独立搜索。按每 TG 和每 WGP 的硬件上限及分配粒度枚举到整个 wave 的结果都能容纳。禁止以 A/B 用量、剩余空间、固定 KiB 或保留原驻留数截断。输入释放后复用同一地址区，最终分配按 max(A/B 同时用量, C 暂存用量) 向上对齐。驻留变化只参与资源核算和性能评估。

新计划冻结 B 的 N16 置换位置。经过 LDS 的 B 在 global_copy 置换全局源行，保留高位与原 LDS 坐标，直接读取的 B 在 fragment 置换。预取后清零，在 prologue 末尾执行一次 depctr_va_vdst(0)，放在首次尾跳判断之前，避免 96 条清零等长 VALU 序列令 WAR 证明跨回边失效。检查稳态部分等待能否通过 CFG 和二进制证明。禁止硬编码历史排程。

默认 N16 全 B128 写回在 Design 与 coreloop 一起设计。S1 比较合法容量下的串行对照和单槽、双槽流水，多片段冻结 writeback.pipeline.events。fragments_per_pass 是物理容量，逻辑批量为容量除以槽数。S2 和 S3 按同一事件表实现首填、稳态、短尾和排空，禁止推迟到 ISA 优化。释放输入后每 wave 独占暂存区。每拍开始等待上一拍 LDS 完成，双槽连续发射 W(t)、R(t−1)，再写出 S(t−2)，独立 W/R 之间禁止排空。单槽先 R 再等待并覆盖。核查同槽读后覆盖、回读后写出及 VS 地址复用。下文串行规则仅适用于无流水的归档或单片段。模型预测须与实测区分。
