# gfx1100 GEMM 工作入口

**Peek Perf 全宽路径**　先读 [转置 WMMA 与交替 TileN](knowledge/epilogue.md#转置-wmma-与交替-tilen-的-b128-写回) 和 [预取期间清零](knowledge/prefetch.md#用结果清零覆盖首轮预取)。所有 global_load/store 和 ds_read/write（含 ds_load/store）必须为 B128。优先零交换，确无可行映射才允许有说明的极少量 v_permlane 系列 swap，禁止 ds_permute 和 ds_bpermute。新 Peek Perf 设计、HIP 和结构化 ASM 交接时逐项核查。保留旧路径仅供回归对照，不能把窄访问候选算作本次合格交付。

默认 Peek Perf 全流程自动使用 B128，不需传参。核对所有入队项冻结 `writeback.n_permutation=16`、compact 和 16 字节宽度。拒绝窄访存，禁止用旧对照路径替代。历史冻结计划仍可复验。N64 跨 Tile 交替与 XOR 写回仍是待扩展策略。

历史实验与算子专用探针仅放在 [回归目录](peekperf_regression/README.md)。测试样本随测试维护。正式代码不得依赖文档、测试样本或历史实验。旧版输入摘要由 workflow 维护，仅供历史身份核验。

阶段目录按执行顺序为 `S0_algorithm` → `S1_design` → `S2_hip` → `S3_asm` → `S4_preSchedule` → `S5_isaOpt` → `S6_bench` → `S7_report`。保留 workflow.py 子命令、报告锚点和批次内部目录名。

多个阶段共享的算子实现放在 `common/`。修改 [输入预排布](common/preshuffle.inc) 时，同步核对 HIP、ASM 和 ISA 计时插件的编译依赖及工具指纹。

根目录只保留 `workflow.py` 命令入口。跨阶段编排、检查点与校验契约归 [workflow](doc/README.md)。各阶段实现放到对应的 S0 至 S7 目录。禁止正式流程导入 peekperf_regression。S7_report 的源码与 out 产物分开，发布只能替换带生成标记的 out。

## 固定性能回退参考

RX 7900 XTX 上 4 wave Peek Perf（1152×512×320，FP16 RCR，AUTO 短预热）的主循环标称参考为 **118.325 TFLOPS**（批次 1798522525012911163，7918.25 Core SCLK，外窗 7160 ns，见[原始对照](peekperf_regression/history/short_auto_ablation.json)）。代码修改后的回归验收中同时对照此固定值和动态历史最佳，单列外窗变化。低于参考须排查。仅用于事后审查，禁止作为搜索目标、停止条件或排序依据。
S2 HIP 和 S3 结构化 ASM 同时供人阅读和建立功能基准。每条生成路径都要遵守 [HIP 源码规范](S2_hip/AGENTS.md) 和 [ASM 分段与函数规范](S3_asm/AGENTS.md#汇编源码分段)。验收时打开生成的源码检查入口、调用链和分段，覆盖直读、LDS 中转和预排布变体。仅检查模板或数值通过不足以验收可读性。展开和调度使用单独的 Flat ASM，禁止把展开结果替代结构化源码交付。

Flat ASM 验证后执行 [Preschedule](S4_preSchedule/README.md) 阶段，保存同批复测最佳的预排布汇编。ISA Opt 继承已验证排布与基准。result 页展示 ISA 搜索耗时，预排布和独立确认时间单独统计。
**第一准则**　按照[公共调度设计](../../doc/architecture.md)分工。Algorithm 定义数学语义，Design 搜索流水和稳态上界，HIP 与 ASM 建立正确性基准。[GEMM 插件](asm_opt_plugin/AGENTS.md)提供语义、附加证明、执行和校验。[isa_opt](S5_isaOpt/AGENTS.md)设定目标、总预算并组织独立确认和交付。通用搜索、剪枝、变换、反馈和预算分配归 asm_opt。禁止按具体流水、几何、指令排布、候选 ID 或历史答案特化。不接入在线 AI。

先读 [gfx1100 GEMM 优化指南](knowledge/README.md)。按输入布局、任务划分、流水和 ISA 四个方面记录已支持的优化与待验证假设，保持冷启动隔离。 对照 [B 预排布](knowledge/layout.md)、[页表、GL2 和指令预取](knowledge/prefetch.md)、[四 wave 配对与 LDS 段冲突](knowledge/lds-pairs.md)，区分适用、已实现和缺证据的策略。
C 转存的 LDS 容量独立搜索。按每 TG 和每 WGP 的硬件上限及分配粒度枚举到整个 wave 的结果都能容纳。禁止以 A/B 用量、剩余空间、固定 KiB 或保留原驻留数截断。输入释放后复用同一地址区，最终分配按 max(A/B 同时用量, C 暂存用量) 向上对齐。驻留变化只参与资源核算和性能评估。

现行 S1 必须在搜索前加载知识库并逐候选记录适用性、实现状态和缺口，缺失或不一致时停止交接。S1 冻结多片段 N16 的 LDS 写回流水，S2/S3 逐拍实现，禁止依赖 S4/S5 补建流水，S3 在复用地址前显式排空 VS。新任务的 S4、S5 分两轮执行。先完成所有入队设计的主循环预排布、搜索和独立确认，冻结唯一主循环胜者。再对该胜者的 epilogue 与 store 建依赖图，重新预排布、用 gpu_sim 预筛并在真机配对确认。第二轮禁止改变第一轮排名、机器码前缀或借用第一轮的计时结论。

**知识应用检查**　在启动 fresh 前核查下游生成器和测试，列出本轮实际新增的知识应用、对照与验证方式。若现有字典不能表达可行方案，先扩展并验证通用实现。单独重跑原搜索不能算应用新策略。

命令在 `gfx1100/kernel_gen/gemm` 执行，Python 使用 `-B`。新实现和重新实现默认执行 **Algorithm → Design → HIP → ASM → isa_opt → Web 报告**，并核验交付。用户明确限定范围时才提前结束。检查、讨论、维护和审计不自动启动实现。不要对同一任务重复 fresh，不并发启动两个真机工作流。

## 报告与中间产物

[LLM 固定问题流程](../../mlop/gemm/AGENTS.md)将源码、Host 和测量结果合并到[模型交付目录](../../mlop/gemm/out/)。本目录的 [out/](out/) 单独保存 Peek Perf 发布的独立 Host。

正式 Online 冷启动报告由 [S7](S7_report/README.md) 发布后才有唯一入口 `S7_report/out/index.html`。交付时先给这个链接，说明批次、最终指标和限制。报告应能在本地打开，使用相对链接，不依赖 `out/` 中的临时文件。正式报告只包含展示和下载所需的资源，不放搜索记录、编译缓存、检查点或旧批次。

按 [S7 页面与验收指导](S7_report/AGENTS.md) 和[数据契约](S7_report/README.md)生成 01 Design、02 result 和 03 bench。S5 负责证据核验，S7 只读冻结结果。不得混用批次、用主循环外窗替代整核时间或把有效带宽当作 DRAM 实测。
按 S0 指导维护同布局、同精度的 PyTorch 参考实现。[S6_bench](S6_bench/AGENTS.md) 在同批验收后配对测量，S7 在 bench 中给出整核时间和有效带宽对照，既有批次只补测对照并重建报告。不要将对照结果用于候选筛选。
03 bench 还须独立展示最终 ASM、llama.cpp / Ollama 的 hipBLAS 调用复现和 rocWMMA 示例核。按照 S6 指导补测，不能跨测试组复用 ASM 耗时。

| 机器工作区 | 内容 |
|---|---|
| `S0_algorithm/out/` | 需要保存的独立演示与自检输出 |
| `S1_design/out/<batch>/` | 本批计划、候选、流水和参数缺口 |
| `S2_hip/out/<batch>/`、`S3_asm/out/<batch>/` | 各阶段生成的候选源码与验证相关产物 |
| `S4_preSchedule/out/<batch>/` | 本批预排布汇编及回放信息 |
| `S5_isaOpt/out/online/<batch>/` | 批次、基线交接、搜索、独立复测与审计证据 |
| `S5_isaOpt/out/hardware/`、`peekperf_regression/out/` | 已发布机器包、历史回归审查 |
| `S5_isaOpt/out/offline/` | 离线模型包和离线检查点 |
| `S6_bench/out/<batch>/` | 同批整核对照实测记录 |
| `S7_report/out/` | 本地网页和交付资源 |
| `out/<程序目录>/` | 入库的独立程序，跨批次保留 |

[阶段导出](workflow/stage_outputs.py)按同一批次保留 Design、HIP、ASM 的工作副本和基线交接包，续跑与校验始终读取冻结证据，不修改工作副本替代重新生成。

独立小程序复制到 `gemm/out/<程序目录>/` 并提交，fresh 不清理该目录。所有阶段 `out/` 由 Git 忽略。不要强制加入版本库、把实验输出写入源码或文档目录、手改清单，或把历史结果复制进新批次。提交前核对 `git status`，只提交代码、文档和独立小程序。旧报告和失败日志随工作区移出，未通过新批次核验前不得宣称已更新。若仅需重建已交付 Online 的 Web 报告，保留对应批次的基线包和机器验收包，运行 `python3 -B workflow.py online report`，不要重做搜索。

## 重新执行与历史纪录

正式 `online fresh`（含省略动作）和手工 `fresh` 在写锁内清空 S0 至 S7 的受管 out，整目录移至仓库外的恢复区。包括旧检查点和旧报告，恢复中断任务必须用 resume。默认完整 `offline fresh` 仅清理离线工作区与对应的阶段副本。外部 --out、resume、optimize、verify、report、status 不做全阶段清理。先用 --dry-run 预览。禁止手动清理回归目录。详见[清理和恢复](doc/README.md#清理和恢复)。

正式自主 Peek Perf 在交付验证及网页发布成功后，通过独立进程自动保存严格超过同口径历史最佳的批次。按[纪录说明](peekperf_regression/README.md#最高纪录)查找所需证据。搜索和设计阶段不读取历史成绩或实现。排查历史成绩使用回归目录，当前一轮的数据由 S5 提供。若归档失败，在再次 fresh 前先复核当前交付并重试归档。

## 完整 Online Peek Perf

先读 [算法指导](S0_algorithm/AGENTS.md)、[数学说明](S0_algorithm/README.md) 和 [Python 算法](S0_algorithm/gemm.py)。从部分和依赖和复用关系推导可并发操作，禁止将示例参数用作搜索种子。

```bash
python3 -B workflow.py algorithm
../../clock_control/clock.sh status
python3 -B workflow.py online fresh --gpu
python3 -B workflow.py online verify
```

1. **时钟与设备**　先核对设备、权限、空闲状态及 hw_prob 的时钟域证据。默认 AUTO、无管理端。提前提醒用户自动调频可能影响排序。每个采样块准备输入前等待 5 ms，预排布、筛选、复测、独立确认与其 pilot 均覆盖至少 128 次派发，按最少完整输入环短预热，块内连续派发。仅在用户明确要求时按[锁频协议](../../clock_control/README.md)使用 STANDARD 或手动三域管理端。验收失败停止，禁止自动切换策略。
2. **冷启动**　默认 `online_joint.json` 使用 gpu_sim。仅显式选择 `--preset online_joint_trace` 时开启在线 TTrace 反馈。默认 Peek Perf 使用 `--portfolio --synthesize --materialize-seeds`。只读问题约束、通用硬件知识和本批反馈。不得输入旧 plan、历史流水、源码、排程、排名或反馈，不据此设置配额、种子、剪裁和回退。禁止用缩减预算或 `--products-only` 专项成绩代替全量验收。
3. **候选交接**　按 [Design 指导](S1_design/AGENTS.md) 核对 plan v3、`macro-bound-v2`、Algorithm 与冻结 IR 摘要。全量处理 `validation_order`，每项使用自己的 problem、launch_contract、kernel_symbol 和 Pipeline。禁止按时间或相似几何猜测计划。显式 Design 参数放在 `--` 后。默认 `--objective steady` 优先 coreloop 最高吞吐。固定 MNK 需要整核最快时指定 `--objective kernel`。多 wave 组合核查 `automatic.coverage.groups`，要求各组入队时用 `--group-winners`。只做 Design 时用[独立合成入口](S1_design/AGENTS.md#独立-pipeline-合成)。
4. **真机准入**　逐项执行 [HIP](S2_hip/AGENTS.md)、[结构化和 Flat ASM](S3_asm/AGENTS.md) 三份独立真机全量校验，覆盖输出与 padding，核对源码、CO、ABI 和计划摘要。HIP 保持编译器默认，仅 [LLM 固定尺寸研究](../../mlop/gemm/llm_study/README.md#固定尺寸调度安全性) 的 dense、decode 汇编使用显式 Mode 0。Peek 和其余 ASM、ISA 变体遵守 [Mode 2](../../doc/architecture.md#汇编调度模式与数据依赖)。ASM 按依赖图生成唯一基准的两种表示，不做择优。缺失或失败时不得用模拟、编译、抽样或旧证据代替，不发布不完整批次。
5. **优化与独立确认**　S5 只按稳态主循环吞吐排名，与 S1 的筛选标准分开。默认 DRAM 场景，轮换 A/B/C，检查地址复用距离、逐次输出、A/A、双时钟与独立配对复验。实测失败保留候选和日志。最终 Flat ISA 与同批 ttrace、报告、回执相符。标明未锁频，区分标称折算与实时外窗吞吐，读取请求含缓存命中，不能当作实测 DRAM 带宽。详见[计时协议](S5_isaOpt/measure_core.md)。
6. **验收**　`online verify` 必须成功且公布的批次与本次一致。对照 `S7_report/out/.generated` 与 `S5_isaOpt/out/hardware/manifest.json` 的批次号。打开 Web 报告，切换各设计并按 S7 指导核对胜者的七项交付。修改代码后，结果冻结时从 GEMM 根执行 `python3 -B -m peekperf_regression`，查看 `peekperf_regression/out/latest.md`，分别对照可比的全部交付与自主 fresh 最佳。报告性能下降、首轮相同基准的可插入位置差异和实际采样变化。检查协议、噪声、搜索覆盖、交接、准入、依赖与剪枝，修复通用原因后独立 fresh 复验。禁止把历史最佳注入搜索。

### 跨 wave 数与输入预排布

对 FP16 RCR 全块任务，从 1 到 16 个 wave32 逐组搜索并保留原输入及 A、B、AB 对照时，冷启动命令如下。

```bash
python3 -B workflow.py online fresh --gpu -- --mode peek-perf --wave-range 1 16 --pre-shuffle
```

两项可分开使用。核对 `automatic.coverage` 中的波数组、加深搜索和预排布对应关系。逐项检查实际入队的 wave 数、线程数、冻结布局与主机打包标签，不能只报告搜索范围。每项按其物理 wave 数核对完整时钟记录。参见[任务划分](knowledge/grid.md)及[输入布局](knowledge/layout.md)。保持 1 TG/WGP，按整卡峰值评价周期效率。报告选中项、各布局的稳定性与外窗，注明打包时间不计入 coreloop。扩大预算时在冷启动前确定上限，并披露实际测量数。

### 使用知识库重新实现 Peek Perf

常规 Product 搜索要同时检查输入预取深度、指令预取距离、输出路径和每 lane 写宽。保留硬件默认取指与直接写回对照。显式取指距离只用于限制实验范围。区分理论合法、实际评分和已交接的组合，披露预算未覆盖项。需要归因时核对相同主循环的资源、频段及确认结果。整核写回成本与主循环吞吐分开报告。

检查 `automatic.coverage.product_options` 的 scored 和 selected。逐个核对冻结 IR、HIP 坐标、ASM 的实际 DS 地址、取指设置、链接后填充、计时程序与正式报告。没有配对入队时报告限制并查清原因，不要声称已测配对。只在配置和工作量可比时归因。页表、GL2 预热和输入预排布分别检查，不能由取指距离或普通 VMEM 预取推断它们已启用。

## 续跑、固定基准与离线

| 任务 | 命令与边界 |
|---|---|
| Online 续跑 | `python3 -B workflow.py online status` 核对原批次，随后 `python3 -B workflow.py online resume --gpu`。成功后仍须 verify。工具、协议或冻结输入不符时不篡改检查点 |
| 用户明确指定已验证 ASM | 按[固定基准独立复验](S5_isaOpt/doc/DesignDoc.md#固定基准独立复验)运行 `online optimize --from-asm "$BASE" --gpu --preset online_joint --out "$NEW"`，使用新的仓库外实验目录。只复用授权基准和回执，不用旧胜者排程。外部实验不覆盖正式报告 |
| 查看已有 ISA 效率 | 先按 [ATT 离线回放](S5_isaOpt/AGENTS.md#wmma-吞吐与-ttrace)核验同一未插桩程序。整核提速另需独立 bench |
| 离线新实现 | `python3 -B workflow.py offline fresh --gpu`。Algorithm、Design 和 ISA 优化可用 CPU，三份基准仍须真机验证。无 GPU 时去掉 `--gpu`，在 Design 后按实际提示暂停，记录检查点 |
| 离线续跑 | `python3 -B workflow.py offline resume --gpu`。纯优化续跑去掉 `--gpu`。默认检查点在 `S5_isaOpt/out/offline/history/.active.json` |
| 已有验证包的离线优化 | `python3 -B workflow.py offline optimize --from-asm "$BASE"`。只接收完整真机证据包。以打印路径执行 `python3 -B workflow.py offline --verify "$NEW" --replay`。报告模型局限、跳过项及回退，不把预测当实测 |

## 兼容入口

传统手工工作区仅用于明确要求的分步任务，详见[分步说明](doc/README.md#传统分步工作区的运行)。不带 `online` 或 `offline` 的 `workflow.py fresh --gpu`、`resume --gpu` 与 `optimize --plan "$plan" --gpu` 属于这个入口。手工步骤先用 `python3 -B workflow.py --dry-run` 核对归档范围。使用 `--until` 指定截止点。打印待补文件或待上机时按实际提示完成后续跑，参数错误也可能返回 2。使用 `python3 -B workflow.py online verify` 核验传统交付。

正式流程使用同批次路径，不能从手工目录、归档或 Git 找回旧实现。自动归档范围见 [workflow/clean.py](workflow/clean.py)。禁止 `git clean`、`reset`、全目录删除或擅自永久清理历史。仅当用户明确要求永久删除时才使用 `--purge`。不要在 `gfx1100/kernel_gen/` 增加上层指导。

## 计时协议变更的回归审查

更换工作点或预热节奏必须保留原协议的回放能力和历史业绩。在正式交付后看 `peekperf_regression/out/latest.md`，分协议追踪同一任务范围内的标称吞吐、周期、有效频率和实时外窗。禁止用新协议首次记录替代旧目标。若历史成绩与新成绩跨协议，仅离线回放[历史双协议证据](peekperf_regression/history/protocol_crossover.md)。新增对照只使用 AUTO 短预热，核验两版本 A/A、双时钟、跨面板工作点和完整逐波原始记录。缺证据时注明未核验。判决不确定不能宣称等效。历史程序、交叉数据和复测成绩只用于事后诊断，不得流入搜索、模型参数、正式排名或替换已交付的 ASM。
