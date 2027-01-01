# gfx1100 使用方法

公共模块可独立测试。以下命令以 [GEMM](../kernel_gen/gemm/AGENTS.md) 为例，从仓库根进入 `gfx1100/kernel_gen/gemm`。先确认设备与 ROCm 环境，真机任务串行运行。完整流程见[流程图](workflow.md)。

## 选择运行方式

| 目的 | 命令 | 结果 |
|---|---|---|
| 检查数学定义 | `python3 -B workflow.py algorithm --json` | CPU 上的小矩阵示例 |
| 预览默认任务 | `python3 -B workflow.py online fresh --dry-run` | 显示设计参数、配置与输出位置，不运行搜索 |
| 真机调优 | `python3 -B workflow.py online fresh --gpu` | 从头设计，真机验证、候选计时、独立确认和发布 |
| 离线调优 | `python3 -B workflow.py offline fresh --gpu` | 新基准仍需真机验证，ISA 候选由模型评估 |
| 已验证包的纯离线检查 | `python3 -B workflow.py offline --verify "$bundle" --replay` | 复核清单、证明与模型，不能证明实测性能 |

Online 和 Offline 省略动作时均为 fresh。未给 Design 参数时使用 Peek Perf，默认 FP16 峰值组合会加上 `--portfolio --synthesize --materialize-seeds`。不要把预览当作正确性验证。Offline fresh 会归档旧工作区，预览可用 `offline fresh --dry-run`。

## Online 示例

以下示例显式限制为每 TG 四个 wave。命令中的双横线分隔工作流和 Design 参数。

```bash
python3 -B workflow.py online fresh --gpu -- --mode peek-perf --waves-per-tg 4
python3 -B workflow.py online verify
python3 -B workflow.py online report
```

发布到 [S7_report](../kernel_gen/gemm/S7_report/out/index.html)。verify 核验已发布的清单与证据，report 从同批证据重建页面。正式 Online fresh 先移出 S0 至 S7 的 out，保留入库的 gemm/out 独立程序。缺少回归目录时仍可完成搜索及交付，存在时在发布后自动独立归档新的 Peek Perf 纪录。修改代码后需要复核历史最高值时，另按[算子回归说明](../kernel_gen/gemm/peekperf_regression/README.md)执行。

| 工作流参数 | 默认值与约束 |
|---|---|
| `status`、`resume --gpu` | 查看活动批次或按冻结配置继续。恢复时不能更换工具、工作点、预算或 Design 参数 |
| `optimize --from-asm "$base" --gpu --out "$new"` | 显式复用已验证的基准。用仓库外新目录隔离实验，另用 `online verify --out "$new"` 核验 |
| `--plan`、`--device`、`--out` | 默认生成新计划、设备 0、正式输出。指定计划或外部目录的实验与正式冷启动区分 |
| `--preset`、`--isa-config` | 二选一。fresh 峰值 portfolio 选择 [online_joint](../kernel_gen/gemm/S5_isaOpt/config/online_joint.json)，其他任务未指定时选择 default。另有 smoke、quick、standard、deep、peak_perf、research 等预设 |
| `--max-seconds`、`--max-gpu`、`--max-fast`、`--max-rounds` | 实验预算覆盖。online_joint 默认时间上限 7200 秒、GPU 8200、快速评估 900000，收敛可提前结束 |
| `--first-round-fast`、`--round-fast-cap` | online_joint 每设计首轮 2048，后续每轮 4096 |
| `--prefetch-workers`、`--round-prefetch-workers`、`--prefetch-seconds` | CPU 预生成，首轮与后续默认各 4 个 worker，设为 0 可关闭对应并发。超时丢弃推测结果 |
| `--strategy`、`--history`、`--reference`、`--symbols` | 用于受限对照实验，正式 fresh 不导入历史、不指定赢家或子集 |

## 选择 TTrace

默认 **gpu_sim 搜索，关闭在线 ATT 反馈**。最终 TTrace 诊断与在线候选生成分开，默认仍采集交付证据。要让停顿和依赖分析指导搜索，显式指定 [online_joint_trace](../kernel_gen/gemm/S5_isaOpt/config/online_joint_trace.json)。

```bash
python3 -B workflow.py online fresh --gpu --preset online_joint_trace -- --mode peek-perf --waves-per-tg 4
```

两套峰值预设只差 trace_policy。轨迹不能直接用于候选晋升。消融实验不随正式运行启动。

## Design 和 Offline 选项

- `--mode fixed` 配合位置参数 M N K 指定问题。峰值模式用 `--mode peek-perf`。类型、布局、填充和缓存假设分别由 `--dtype`、`--layout`、`--pad`、`--cache` 约束。设计能表示的组合仍需下游生成器支持。
- `--waves-per-tg` 可给多个值。`--wave-range 1 16` 表示闭区间，不能与前者或 `--coverage` 混用。`--pre-shuffle` 在 FP16 RCR 追加 A、B、AB 布局对照，保留原布局。范围和预洗牌需要 materialize-seeds。`--wave-pair-lds` 和 `--inst-prefetch-distance` 只在可表达时使用。
- Offline 的 `--until asm` 停在基准交接，默认 `isa_opt`。`offline optimize --from-asm "$base" --out "$new"` 复用已验证包。`offline status` 查看状态，`offline resume --gpu` 恢复新基准验证。
- Offline 默认 `--search-mode standard --isa-limit 16 --seed 21100`。可指定 `--sim-profile`、`--search-limits`、`--cache GL0|GL1|GL2|MALL|DRAM`。`--compile` 增加二进制等价检查。详见[离线手册](../kernel_gen/gemm/doc/README.md#单次离线生成)。

## 时钟与预热

| 模式 | 选择和适用范围 |
|---|---|
| AUTO 短预热 | 正式 GEMM 固定协议。两个时钟环境变量均未设置时默认 auto，不锁频。批前额外等待 5 ms，预热次数为 128 向上取整至最少完整输入环。预排布、筛选、复测、pilot 和独立确认一致 |
| AUTO 长预热 | 历史协议使用至少 40 ms。仅保留旧证据的识别与回放，没有用于正式运行的长预热开关 |
| manual | 仅在用户明确授权的独立工作点实验中设置 GFX1100_CLOCK_POLICY=manual，依赖时钟管理器和设备校验 |
| standard | 显式提供 GFX1100_STANDARD_MHZ 的 GCLK、MCLK、FCLK 三元组时选择 standard。不能与 auto 或 manual 同时使用。只限用户授权的独立实验 |

时钟策略与预热是两个不同维度。运行前检查继承的环境和[时钟管理器](../clock_control/README.md)。未经明确授权不得改动正式协议。异常排查见[已知问题](known_issues.md)。

## 查看全部选项与公共维护

```bash
python3 -B workflow.py online --help
python3 -B workflow.py offline --help
python3 -B S1_design/gemm_design.py --help
```

维护公共代码并提交后，在 gfx1100 根执行 `./test/check_generalization.sh "$(mktemp -d)/results"`。目标目录须不存在。脚本使用已提交的 HEAD，输出 commit、tests.log、schedules.json 和 generic.json。软件测试、调度审计与硬件模型精度分别判读。
