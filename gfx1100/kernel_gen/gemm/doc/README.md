# GEMM 工作流编排

在 GEMM 根目录通过 [workflow.py](../workflow.py) 启动。命令行参数与工作点策略见[使用说明](../../../doc/usage.md)。

| 模块 | 输入与职责 | 输出 |
|---|---|---|
| [online.py](../workflow/online.py) | fresh、resume、optimize、status、verify、report。冻结任务配置，组织工作点、基准、实测和发布 | 每批 Online 工作区与验证后的正式或外部交付 |
| [offline.py](../workflow/offline.py) | 创建、恢复或重放离线任务，管理模型、缓存和输入约束 | 可移植离线包和版本对比 |
| [baseline.py](../workflow/baseline.py) | 调用 S1 计划生成或校验，组织 S2/S3 的源码生成和正确性检查，冻结工具摘要 | 按设计索引的源码、回执和静态预测 |
| [replan.py](../workflow/replan.py) | 新计划冻结前按已有预算预演 Flat ASM，向 S1 请求合格备选 | 预演证据，必要时追加同级代表 |
| [bundle.py](../workflow/bundle.py) | 校验可移植基准的身份、内容、评分与交接队列 | 清单、候选和推荐记录 |
| [handoff.py](../workflow/handoff.py) | 校验手工阶段的资产与签名，定位已验证基准 | 受摘要约束的输入引用 |
| [clean.py](../workflow/clean.py) | 互斥锁、输出边界检查和旧产物归档 | 可追溯的本地工作区 |
| [stage_outputs.py](../workflow/stage_outputs.py) | 从已验证批次导出阶段副本，委托 S7 构建页面 | 各阶段 out 及发布后生成的 `S7_report/out/index.html` |
| [manual.py](../workflow/manual.py) | 兼容历史分步命令，检查人工交接、失效与恢复 | 独立的 .workflow 检查点 |

## 阶段边界

- [S0](../S0_algorithm/gemm.py) 提供数学语义。[S1](../S1_design/fresh_design.py) 统一决定冷启动参数。[S3 真机验证](../S3_asm/gpu_baseline.py) 同时核验 HIP、结构化 ASM 和 Flat ASM。
- Online 的基准构建止于 ASM。通过验证后由 [S4](../S4_preSchedule/stage.py) 和 [S5](../S5_isaOpt/online.py) 在同一会话共享 GPU、计时预算与恢复记录。S5 不启动上游工作流。
- Offline 可止于 ASM，或进入 [S5 离线搜索](../S5_isaOpt/offline.py)。回放会重新证明父项和变换，不能把模拟排名当作实测值。
- S5 负责在线审计，[S7](../S7_report/README.md) 生成离线摘要与正式交付网页。正式发布替换带标记的 `S7_report/out/`，并将独立 Host 按名称复制到 [GEMM 根目录的 out](../out/)，保留其他程序。冻结原始证据仍保存在 S5_isaOpt/out 内，不能用导出的副本替代。
- [事后回归](../peekperf_regression/README.md) 只消费已发布结果。旧版交付、耗时分解与历史竞争分析工具均归该目录，正式命令不依赖它们。

迁移改变了工具指纹。旧交付可独立核验，旧执行中的任务不能通过改写指纹续跑。新任务从 fresh 开始。

从[运行入口](../AGENTS.md)执行完整 Online 任务，按[任务选择与验收](../../../doc/usage.md)区分冷启动、固定基准、续跑和离线验证。模块职责见[公共调度架构](../../../doc/architecture.md)。以下路径相对于 `gfx1100/kernel_gen/gemm`。

| 阶段 | 交接证据 |
|---|---|
| [Algorithm](../S0_algorithm/README.md) | 数学定义、自检、独立参考和归约次序 |
| [Design](../S1_design/doc/DesignDoc.md) | plan v3、冻结流水和 `validation_order` |
| [HIP](../S2_hip/AGENTS.md) | 每项的源文件、设备、二进制及全量数值验证回执 |
| [ASM](../S3_asm/doc/DesignDoc.md) | 同一基准的结构化与 Flat 表示、语义映射和两份独立验证回执 |
| [isa_opt](../S5_isaOpt/doc/DesignDoc.md) | 调用公共引擎搜索，独立确认、核验和导出 |

正式批次在 `S5_isaOpt/out/online/<batch>/`。检查 `baseline/candidates/<symbol>/verification/` 中 hip、asm、flat 三对 JSON 和 CO。各阶段机器产物和正式交付入口见[报告与中间产物](../AGENTS.md#报告与中间产物)。通过验收后可用 `python3 -B workflow.py online report` 重建 Web 页面。

## 单次离线生成

只接收 `gemm-offline/3`。旧包缺少真机验证证据，可导入其 Design 计划重跑验证，禁止改版本或用抽样替代。

在 `gfx1100/kernel_gen/gemm` 执行。Algorithm、Design 和 isa_opt 可离线。新基准需要 ROCm 和 gfx1100。未传 --gpu 时完成 Design 后退出 2，可用 `offline resume --gpu` 继续。外部 --out 无检查点，需用新目录和 --gpu --plan 继续。

每项先真机运行 HIP，成功后分别汇编并真机运行结构化和 Flat ASM。检查 `candidates/<symbol>/verification/` 下 hip、asm、flat 的 JSON 与 CO，核对设备、冻结计划、语义、launch、全部输出、padding、源码和 CO 摘要。失败不发布。报告中的 baseline_validation 对应基准正确性，gpu_verified=false 表示离线优化结果未验证，性能仍是模型预测。

~~~bash
python3 -B workflow.py offline fresh --gpu
~~~

默认完整离线流程会移走旧离线任务和相应的阶段副本，保留 Online 交付。两种流程共用写锁。清理边界见[清理和恢复](#清理和恢复)。

~~~bash
# 预览离线归档范围
python3 -B workflow.py offline --dry-run
# 中断后按原配置继续
python3 -B workflow.py offline resume --gpu
# 中断的是 optimize 时用 offline resume，不传 --gpu
# 基于当前离线交付的 ASM 再搜索
python3 -B workflow.py offline optimize --seed 42 --isa-limit 32
# 基于指定离线包再搜索
python3 -B workflow.py offline optimize --from-asm "$bundle" --isa-limit 32
~~~

- `fresh` 默认重新搜索。显式 --plan 保持原计划及逐项流水 JSON 不变，校验同名候选索引、搜索归档和探针记录，在包内重新生成报告与网页。缺少可选证据时在 design/plan.md 注明，不补造搜索数据。指定外部 --out 适合独立试验，不归档、不刷新交付、不创建活动检查点。只到 ASM 的分步命令也不归档，不覆盖最新完整结果。
- `resume` 只读取 `S5_isaOpt/out/offline/history/.active.json`。Design 完成前中断会重新执行 Design。之后按候选恢复，校验计划、流水、模型、工具和已完成候选的摘要，未完成候选从 HIP 开始重做。中途失败的候选可重试，已有检查点发生漂移时停止。交付成功后删除活动检查点。若无活动批次，重新调优用 optimize。
- `optimize` 校验输入包及其冻结的模型和缓存配置，只读继承已验证的 HIP、结构化 ASM、Flat ISA 和证据，重算证明与基准预测。逐指令搜索只以各候选原始 ASM 为父项，忽略上一轮 ISA 变体的排序。新包通过核验后更新稳定入口，旧批次仍可从 history 打开。

一键命令默认到 isa_opt。分步时用相同的 Design、HIP/ASM 模板和单基准生成器和指令调度器。分步不会归档旧离线结果。以下为外部隔离实验，不会更新 result。工作目录为 GEMM 根。

~~~bash
base=$(mktemp -d)
python3 -B S1_design/gemm_design.py --mode peek-perf --representatives 4 --plan "$base/plan.json"
S3_asm/run.sh --gpu "$base/plan.json" --out "$base/asm"
S5_isaOpt/run.sh --offline "$base/asm" --out "$base/peek"
python3 -B workflow.py offline --verify "$base/peek"
python3 -B workflow.py offline --verify "$base/peek" --replay
~~~

ASM 脚本必须传 --gpu。将验证包复制到 CPU 主机后即可离线搜索。isa_opt 通过摘要和确定性回放核对 ASM 组调度输入，继承模型与缓存假设。禁止传入任意 .s。也可使用 `workflow.py offline --gpu --until asm` 和 `workflow.py offline --from-asm DIR`。正式交付使用 `workflow.py online verify` 核验，离线包逐包独立核验。需要独立保存时指定外部输出目录。

第一条 workflow 命令默认执行 `--mode peek-perf --portfolio`。直接查看 `$base/peek/index.html`、`recommended.s` 和 `summary.json`。`--verify` 核对包内清单、摘要、父项及推荐关联。`--replay` 还会只读复用已验证基准并重新生成指令变体、运行证明及模拟，逐文件比对，要求模型和生成行为一致。复核不运行包内代码，不需要重新搜索或重新编译。清单只检查完整性，不能认证外部包的来源。

~~~bash
# 独立运行，导入冻结计划和同名的逐候选 pipeline JSON
python3 -B workflow.py offline --gpu --out "$base/dram" --cache DRAM --plan "$base/peek/design/plan.json"
# 限制每个父项的 isa_opt 尝试数。分隔符之后的参数交给 Design
python3 -B workflow.py offline --gpu --out "$base/quick" --isa-limit 4 -- --mode peek-perf --waves-per-tg 4
# 可选交叉编译，要求 ROCm。逐项核对 ASM 元数据和重排后的指令编码
python3 -B workflow.py offline --gpu --out "$base/build" --compile --plan "$base/peek/design/plan.json"
# 观察跨 wave 能力缺口，当前预期返回 2
python3 -B workflow.py offline --gpu --out "$base/mixed" -- --mode peek-perf --waves-per-tg 4 8 12 --group-winners
~~~

- `--cache` 在分隔符前指定模拟情景，新建 peek-perf 默认 DRAM，其他模式默认 GL2。peek-perf 在分隔符后使用 Design 的小写场景参数，GL2、MALL、DRAM 仅在一端指定时另一端沿用，理论工作量和模拟命中假设应分别核对。`--sim-profile` 指向 gpu_sim 紧凑档案，`--seed` 默认 21100，`--isa-limit` 默认每个父项最多接收 16 个去重且证明通过的排程。只读档案，不自动补测。
- FP16 rcr、FP32 输出、full_tiles、4 wave。双侧 LDS 支持 96×96 的四个结构。BK32 支持 1、2、4 槽，BK16 支持 3 槽。其余字段须匹配 [生成规则](../S3_asm/generate.py)。模板由四族动态 HIP/ASM 基线抽取，运行时经共享片段和计划参数展开，无需读取已有 kernel。
- `candidates/<symbol>/` 保存 HIP、ASM 基准与 isa_opt 源码和 `static.json`、`predictions.json`。每份变体的 order 指向原始 ASM 展开指令，父项 ID 在 symbol 内解释。isa_opt 从唯一基准派生，冻结 wait 数值。联合窗口、读算切分、拓扑与束搜索按族轮转，逐项验证寄存器、等待、控制流、跨轮语义、屏障和展开结果。模板及 CPU 枚举只能检查一部分程序性质。交叉编译也不能证明数值正确。
- `gpu_sim` 复核设计下界、驻留和真实生成顺序。按一个 WGP 一个四波 TG、估计源码 PC、连续访问、LDS 无冲突模拟 8 个展开，不收敛时尝试 16 个。排除首填和写回，同组按 2 × M × N ÷ (sclk/K) 降序排名。按实际路径分别回放并取较慢值。合成流水即使 TileK 为 16 也可只有一条循环路径。不同假设分组，不把模拟周期换算为实测 TFLOPS。
- `kernels/<group>/` 给出分组代表。同分优先ASM 基准，再 isa_opt。根目录优先复制有预测的单路径代表，无法评分时保留 `fallback.s`。`alternatives.json` 包含全部合法项，`handoff.json` 提供待真机验证顺序，`probe_requests.json` 记录补测建议。`manifest.json` 最后生成，缺失时不可当成完整包。
- 返回 0 表示全部入队结构完成源码生成，返回 2 也可能是部分覆盖或参数错误，结合 `summary.json` 判断。无可用源码时失败。另查 `simulation_status` 和 `scored`，生成成功可能只有静态回退。所有离线产物为 `offline_proposal`，不进入正式 selected 或 S5_isaOpt/out/hardware。ISA 变体后续需真机编译、数值与性能验证，使用 Online 流程取得独立真机结果。

## 传统分步工作区的运行

本节至“真机门禁回归”保留分步工具和旧导出格式的说明。Online 按上方现行入口执行，不从 selected 或旧工作区读入历史赢家。

工作目录为 `gfx1100/kernel_gen/gemm`。省略模式时按 fresh 执行。命令末尾的 `--` 将后续参数交给 Design。默认搜索为 peek-perf 多路径代表集。显式 --representatives 4 可限制为最多四个名义并列第一。搜索只使用现有快照，不自动补测。固定问题、wave 约束和分组选择见 [Design 指导](../S1_design/AGENTS.md)。

```bash
python3 -B workflow.py --dry-run
python3 -B workflow.py fresh --gpu -- --mode peek-perf --representatives 4
python3 -B workflow.py status
# 按输出清单编写当前阶段文件，使用同一条 resume 持续推进
python3 -B workflow.py resume --gpu
python3 -B workflow.py online verify
```

只有加 `--gpu` 才启动验证、计时、采样和优化实测。原生验证需 ROCm 和 gfx1100。没有 GPU 时仍可完成设计、编写源码和查看当前检查点。已有完整真机父链时，独立优化可使用 [asm](../S3_asm/doc/DesignDoc.md) 与 [isa_opt](../S5_isaOpt/doc/DesignDoc.md) 的 run.sh。原始验证用默认设备，工作流的 `--device` 指定优化阶段设备。默认使用设备 0。

- **fresh** 启动新任务。先在仓库外创建唯一归档，移出工作区中旧的输出和生成源码，再用 `S1_design/plans/run.<本次编号>/` 生成新计划。显式 `--plan FILE` 会先验证并保留这份计划和配套流水，仍然移出先前实现。只要求独立 Design 时直接运行 Design 工具，避免清理其他阶段。
- **resume** 使用 `.workflow/active.json`。每个步骤成功之后原子更新摘要。按计划、源码、验证产物、实际 run、选用包和交付文件核对输入。源文件变化时，后续检查点失效。冻结计划变化时要求显式开始新任务。检查点以阶段为单位，失败时重新执行该阶段的队列，历史失败记录保留。优化器重试写入新目录。中断后不会在原目录里补写旧的测量样本。
- **optimize** 要求 --plan FILE。核验现有 HIP、ASM、实现说明、CO 和 ATT，直接从 isa_opt 开始。它不重新生成 ASM。

generate 是内部检查点，不能单独作为终点。只要汇编基准时使用 `--until verify --gpu`。使用 `--until` 限制终点。可选 design、hip、hip_impl、verify、bench、ttrace、report、impl、asm、isa_opt、result。脚本负责调度，agent 负责编写 HIP、维护 ASM 模板和两个 impl.md，执行边界回归。脚本列出缺失文件或实机条件时返回 2，补齐后继续 resume。命令行参数错误也会返回 2。检查每一步返回码。不要从文件名、时间或历史最优倍率推断“当前版本”。

## 清理和恢复

| 动作 | 清理范围 |
|---|---|
| 正式 online fresh、手工 fresh | 清空 S0 到 S7 的 out，包括未完成批次、离线任务和受管网页。手工入口还会归档旧分步产物。 |
| 默认完整 offline fresh | S5 的 offline、offline-versions.js 和 S1 至 S3 的 isa_opt-批次副本。保留 Online 工作区。 |
| resume、optimize、外部 --out、单独的分步离线生成 | 保留已有工作区，不触发全量清理。 |
| status、verify、report | 无 fresh 清理。report 仍以已验证批次重新发布 S7。 |

用 `python3 -B workflow.py online fresh --dry-run --gpu` 或 `python3 -B workflow.py offline fresh --dry-run` 查看实际移出范围。显式指定的旧计划或离线配置随树移动后从原位置对应的备份读取。受管 out 根目录不得是链接，非空 S7 目录必须有 .generated 标记。移动整棵输出树时不跟随内部链接。所有动作均保留 peekperf_regression。

`python3 -B workflow/clean.py` 与 `--dry-run` 均只列清单。单独归档用 `--archive`。永久删除用 `--purge`，仅在用户明确要求时执行。fresh 仅归档。它会移出匹配的 Git 已跟踪生成物，因此在重建前 Git 可能显示这些文件已删除。归档不影响 Git 索引。测试只在历史夹具存在时使用指定样本。工具拒绝经符号链接清理。

默认归档为 `~/.local/state/ff-rocm-play/gemm/<时间与随机后缀>/`，可通过 `GEMM_ARCHIVE_DIR` 指定仓库外根目录。inventory.json 记录原始根与相对路径，files/ 保留相对布局，完成后写入 complete。移动异常时尝试回滚。若意外断电，检查 inventory 和两侧目录。仅在用户要求恢复时，将原有活动产物另行归档，核实 complete 和原始根后恢复 files/ 下相对路径，不能合并不同实验。归档不会自动过期。

## 重跑与审计

单阶段入口仍是 `python3 -B S3_asm/validate.py "$plan" --stage <步骤>`。all 覆盖 HIP 至 ASM 报告，dry-run 只打印命令。每个入队 ID 以自身的 problem、launch_contract 及流水为准。多组问题不能跨形状排名。验证失败保留失败证据。verify 依次验证结构化和 Flat 汇编，保存 verify.json、verified.co、flat.json 和 flat.co。已有同计划 HIP 和结构化 ASM 真机证据时，可用 --stage flat 补验 Flat ASM。bench 和 ttrace 只使用 verify 通过的同一份 verified.co。HIP、ASM 在本轮记录源码摘要，源文件变化时返回上游重新校验。

重跑时失效 JSON、CO、说明与汇总移到 previous-*。重跑 hip、verify、ttrace 时，旧 att/ 整体移到候选的 previous-*，新采样根只保留一次 dispatch。单独调用 S3_asm/run.sh 采样时给出独立的新目录。不要把多个采样手工合并。

仅 isa_opt 导出正式包。使用实际返回的 S5_isaOpt/selected 路径，不猜测版本或以初筛结果替代确认。

## 传统分步导出与历史复核

正式 Online 由 [S5 审计](../S5_isaOpt/diagnostics/online_report.py)冻结交付，再由 [S7](../S7_report/report_web.py) 生成网页。仅在隔离的历史工作区使用[旧版导出器](../peekperf_regression/deliver.py)复核旧格式。旧版发布会替换所在工作区的交付，不能在当前正式工作区运行。

```bash
python3 -B -m peekperf_regression.deliver --plan "$plan" --isa-opt "$isa_selected"
python3 -B -m peekperf_regression.deliver --verify
```

生成时需要本次 isa_opt 实验与正式包、冻结计划及同一 ASM 基准的证据。核对完整队列、证据摘要、配对结果、变换动作和源码后才发布。

- index.html 内嵌数据。切换候选、耗时与吞吐，查看模型、原生验证、实测、确认区间、ATT 和回归。isa_opt 轨迹链接需要保留本机 runs。
- kernels/ 只收各 ID 最终采用版本，保持原始符号名。evidence/ 保存两级精简回执和样本。manifest.json 记录父清单、证据摘要、采用版本和各文件 SHA-256。
- summary.md 与 summary.json 区分受测变体和最终选用项。最终耗时取 isa_opt 主确认中被采用的一侧。isa_opt 晋升用实测 isa_opt，回退用配对时的直接父版本。相对 ASM 倍率使用对应级别的独立配对中位数，原 ASM 记为 1。各批次时间独立，不能用表内不同列直接相除。

回归测试从 GEMM 目录执行 `python3 -B -m unittest discover -s test` 和 `S1_design/test/run.sh`，再按 [isa_opt 测试说明](../S5_isaOpt/doc/DesignDoc.md#回归测试) 运行各级测试。

## 真机门禁回归

`test/test_offline.py` 在隔离副本中禁用 ROCm、设备、外部编译器和网络。无包时仍测试暂停、缺少设备与旧格式拒绝。完整回归需要真实验证包，按上文分步命令生成 `$base/asm`。以下第二份包模拟 gpu_sim 档案缺失，仍须完成基准真机校验。

~~~bash
S3_asm/run.sh --gpu "$base/plan.json" --sim-profile "$base/absent" --out "$base/unranked"
GEMM_TEST_TIMEOUT=7200 GEMM_TEST_VERIFIED="$base/asm" GEMM_TEST_UNRANKED="$base/unranked" python3 -B -m pytest -q test/test_offline.py
~~~

[历史验收与复测](../peekperf_regression/history/workflow.md)仅供回归排查。
