# asm_opt · gfx1100 汇编调度

[调度架构](../doc/architecture.md) · [搜索空间](doc/SearchSpace.md) · [通用 Online 引擎](online.py)

先按输入选择入口。所有命令都从 `gfx1100/` 执行。普通离线排程不需要 GPU。编译、真机、ATT 和测试依赖另列。

| 场景 | 入口 |
|---|---|
| 指令片段、前驱边与操作组 | [schedule 与重放](doc/Schedule.md)，示例见[四包输入](examples/packets.json) |
| 完整汇编的本地实验 | 下文 `tune`、`replay`、`evaluate`、`confirm` 与 `report`。L1/L2 是这里的变换范围 |
| 完整汇编的独立离线排程 | [optimize](#7-独立离线排程)，输出已证明的候选归档 |
| 新算子接入 Online | [设计与接口](doc/DesignDoc.md)、[动作与证明](micro/README.md)、[验收指南](doc/ImplementationPlan.md) |

公共引擎管理合法变换、组合、去重、搜索和反馈。算子插件提供语义、独立证明和执行适配。工作流冻结目标与预算，负责独立验收及交付。独立 CLI 的实验目录不作为生产准入包。参见[历史验收](VALIDATION.md)和[维护约定](AGENTS.md)。

## 1. 从一个独立算子开始

离线需要 Python 3.10+ 标准库。所有新目录都拒绝覆盖，`work` 是本次实验的父目录。

```bash
work=$(mktemp -d)
python3 -B asm_opt/test/kernels/generate.py "$work/inputs"
python3 -B -m asm_opt tune --offline --target gfx1100 \
    --seed "$work/inputs/lds_transpose.s" --plugin asm_opt/test/transpose_plugin.py \
    --level L2 --budget 3 --width 3 --out "$work/run"
python3 -B -m asm_opt report --run "$work/run" --out "$work/offline"
```

浏览 `$work/offline/report.html`，选择顺序和指令，检查当前读写、硬边、映射、等待和静态 ID。离线结果统一待测。只有 `.s` 时使用默认 `--plugin generic`。只分析不搜索用 `analyze` 或 `inspect`。有多个入口时为目标单独准备一个源文件，单入口标签可用 `--symbol` 选择。

| 参数 | 含义 |
| --- | --- |
| `--level L1` | 按插件给出的连续操作组调度，组内顺序固定。Generic 默认每条一个组 |
| `--level L2` | 可细化到指令，不能拆开显式不可拆组 |
| `--region ID` | 限制到 `analysis.json` 中某个可动区的首个静态指令编号 |
| `--width`、`--proposal-limit` | beam 宽度与提议上限，默认 3 和 256 |
| `--budget`、`--random-seed` | 物化的不同源码上限和稳定排序种子。离线预算不发起 GPU 任务 |
| `--model FILE` | 显式读取 `hw_prob/gpu_sim_prob/baseline/steady_throughput.json`。仅作历史 ATT 诊断 |
| `--advisor FILE` | 录入外部建议 JSON，默认关闭，不发网络请求 |
| `--protect DIR ...` | 增加只读树清单，包含被 Git 忽略的内容。若源文件在 asm 目录下，自动将该树加入只读清单 |
| `--allow-redundant-vm-wait` | 仅 Generic L2，试验两个完整 VM 等待之间只有独立 ALU 的单一证明规则。默认关闭 |

tune 按区域与实际编辑结构轮询选择，按生成的源码摘要去重。策略名只记录来源。search.json 的 gpu_sim 字段给出孤立窗口的一次执行时间，单位为 sclk。仅在同一桶内全部支持且允许用于建议排序时按模拟时间排序。prediction 保留历史 ATT 诊断，不参与选取。查看未入选的合法候选、拒绝原因和空白区域时，应区分窗口时间与整核吞吐。

## 2. 重放与分级交接

```bash
variant=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["selected"][0])' "$work/run/search.json")
python3 -B -m asm_opt replay --run "$work/run" --variant "$variant" --out "$work/replay"
sha256sum "$work/replay/kernel.s"
```

示例中首个入选项仅用于练习。对于无入选项的运行先看拒绝记录。重放支持 `archive` 中未物化的候选。原始输入、版本和插件必须保留，核对失败应建立新实验。已记录的动作不需要重新搜索。编号 `baseline` 表示本轮输入源码。已有 L1 运行可指定 `--parent-run PATH --parent-variant ID --level L2` 作为 tune 输入，继续使用相同插件，省略 `--seed` 时读取其已物化的候选。子运行的计时分母为直接父版本，原始 ASM 另作独立对照。

## 3. 编译和实测

编译需要 ROCm LLVM。默认 `ROCM_PATH=/opt/rocm`。独立测试 host 使用 HIP、OpenSSL 开发库和 gfx1100。ATT 另需 rocprofv3 与解码库，支持 `AMDGPU_ATT_DECODER_DIR`。在同一终端继续执行。

```bash
python3 -B -m asm_opt evaluate --run "$work/run" --variant "$variant" --compile-only
"${ROCM_PATH:-/opt/rocm}/bin/hipcc" --offload-arch=gfx1100 \
    asm_opt/test/kernels/host.cpp -O2 -lcrypto -o "$work/host"
python3 -B -m asm_opt batch --run "$work/run" --evaluator "$work/host" \
    --device 0 --elements 131072 --rounds 3 --repeats 512 --trace
python3 -B -m asm_opt report --run "$work/run" --out "$work/observed"
```

测试 host 仅适用于随框架生成的六个 kernel。其他 kernel 需要自己的评测器。单项执行时将 `batch` 换成 `evaluate --variant ID`。默认只编译和验证，轮数大于零才计时，`--trace` 另行采样。批处理先跑 baseline，然后按冻结的 selected 队列逐项评测。对照失败停止该批次，其他失败保留证据并继续，下游不可沿用之前成功结果。

- `manifest.json` 冻结输入摘要、上下文、版本、配置和父链。`ledger.jsonl` 追加记录。中断重试用同一个 run 的新 attempt。
- `analysis.json`、`mapping.json`、`advisor_context.json` 是可供外部工具读取的离线上下文。
- `candidates/<id>/` 保存生成的源码与动作。评测从已登记动作重放，不能通过编辑该源码替换实际评测对象。
- `attempts/<id>/<attempt>/` 包含原版与候选的 CO、反汇编、metadata、PC 映射、命令、验证及按需采集的计时和 trace。确认时明确指定 attempt，不能按时间猜测。
- `batches/<id>/screening.json` 的排序只用于筛选。报告目录包含 JSON、Markdown、离线 HTML、待测和补测需求。
- 已有解码目录可独立执行 `python3 -B -m asm_opt trace --input DIR --out NEW_DIR`。一次读取一个 dispatch。独立导入没有绑定 CO 时静态 ID 为空，不能当成已证明的跨版本映射。

## 4. 配对确认

选中确定的 baseline 和候选验证记录后，使用新样本进行确认。下方两个 attempt 名来自 batch 输出的 `attempts[].attempt`，按实际显式选定。此命令使用[测试政策](test/policy.json)，生产工作点应先用 A/A 评估噪声再冻结参数。

```bash
python3 -B -m asm_opt confirm --run "$work/run" --variant "$variant" \
    --reference "$baseline_attempt" --attempt "$candidate_attempt" \
    --evaluator "$work/host" --elements 131072 --device 0 --repeats 512 \
    --policy asm_opt/test/policy.json
```

冻结族预算，预扣确认次数。使用随机平衡 AB/BA，按 A/B 延迟比的中位数计算精确符号区间，用最大确认数分配错误预算。每次启动的 host 自行预热。区间下界超过最小改善比时 WIN，上界低于退化界时 LOSS，其余为 INCONCLUSIVE。结果仍依赖配对样本可比性和独立性，温度、频率、后台负载及不同 workload 的回归需要另外核查。不会自动晋升或发布 kernel。

## 5. 插件和评测器

参照 [transpose_plugin.py](test/transpose_plugin.py)。传入 Python 文件或含 `plugin.py` 的目录，入口为 `Plugin()`。声明 `name` 和 `api_version=1`，可在 `resources` 列出需要绑定摘要的相对资源路径。插件和评测器都是本地可信代码，文件清单用于检查意外修改，不提供执行沙箱。

| 方法 | 返回与约束 |
| --- | --- |
| `groups(program)` | 所有指令按顺序、恰好一次分组，名字唯一。显式不可拆组在 L2 保持连续 |
| `constraints(program)` | 附加 Edge。零距离必须前向，循环距离正值，不能删硬件边 |
| `identify(program, context)` | 可选，核查算子上下文。传入 plan、candidate 或 baseline 时必须实现 |
| `mapping(program)`、`diagnostics(trace, mapping)` | 可选，静态语义映射和 trace 归因 |
| `strategies(program, level)` | 可选，生成 `(family, actions)`。继续经过公共检查 |
| `advisor_context(program)` | 可选，补充可供外部工具使用的算子信息 |
| `make_evaluator(manifest, path, device)` | 可选，提供带 identity 的 verify、measure、capture 适配器，详见 [harness.py](harness.py) |

外部评测器按 `HOST MODE CO SYMBOL REPEATS DEVICE` 调用。MODE 为 verify、bench 或 trace。最后输出一行 JSON，含 `mode, symbol, device, target, co_sha256, verified, latency_us`。对实际加载的字节求 SHA-256。verify 完成整个输入的独立参考和边界校验后填 verified 元素数。bench 返回单次发射的正数微秒。trace 先预热两次，再发射第三次目标。失败必须返回非零码，不能在评测中重编译或替换二进制。

Advisor 输入是 JSON 数组，元素包含 `hypothesis`、`evidence`、`falsify` 和 `actions`。例如给上述样例的坐标计算提议一次交换。

```json
[{"hypothesis":"交换独立行列计算","evidence":"两个结果在不同寄存器","falsify":"独立配对未改善","actions":[{"op":"swap","source":12,"target":13}]}]
```

动作以零基静态 ID、连续 ID 列表或组名寻址。支持 move_before、move_after、swap、hoist、sink、permute、schedule_region、split_group、interleave 和受限 recompute_waits。重排失败保留原程序。完整动作样例见 [测试](test/test_engine.py)。

## 6. 支持边界与测试

本节仅指独立 CLI 的 tune 路径，面向受支持的 LLVM 汇编子集。支持 .set、宏、.irp、.rept、整数条件与直接标签跳转。寄存器按整寄存器保守分析。固定存储、状态写入、未知指令、分支与同步边界，保留所有访存之间的相对顺序。跨迭代读取和活跃集用于诊断，不能跨循环移动。默认不放松等待。未知指令需要人工核查上下文，工具无法证明任意手写种子本身无竞态。需要寄存器版本分配或跨同步操作时，使用[受限的专门变换及证明](micro/README.md)。复杂汇编无法对齐时拒绝构建后的候选。

```bash
python3 -B -m pytest -q asm_opt/test
python3 -B -m asm_opt.test.zero "$work/zero" "$work"/inputs/*.s
python3 -B -m asm_opt.test.integration "$work/gpu" --device 0 \
    --model hw_prob/gpu_sim_prob/baseline/steady_throughput.json
```

第一项需 pytest，第二项需 ROCm LLVM。最后一项串行使用 GPU，生成六类独立样例、编译 host、跑 L1 和 L2、重放、批量校验、筛选计时、配对和报告。没有 ATT 环境可显式加 `--no-trace`，此时采样验收仍待完成。未提供模型时省略 `--model`，工具仍可运行。

## 7. 独立离线排程

从 gfx1100 执行。输出使用尚不存在的目录。仅解析、分析、投影、证明和导出，不启动 GPU、网络或探针。

```bash
tmp=$(mktemp -d)
python3 -B -m asm_opt.test.kernels.generate "$tmp/src"
python3 -B -m asm_opt optimize --input "$tmp/src/vector_add.s" --out "$tmp/vector"
python3 -B -m asm_opt optimize --input "$tmp/src/lds_transpose.s" \
  --plugin asm_opt/test/transpose_plugin.py --out "$tmp/transpose"
```

默认目标 gfx1100。可指定 --width、--budget、--random-seed、--waves、--groups、--cache。默认从 gpu_sim 加载设备参数，--profile 只添加历史 ATT 诊断目录。analysis.json 记录图、分组、模型指纹、循环和配置，archive.json 记录合法与拒绝项。每个合法项保留独立的 ID/kernel.s。Generic 使用保守的 reorder.verify，支持的无环区域中允许独立 VALU、标量和存储请求联合调度，控制流、等待、未知操作等仍为边界。插件可增加顺序约束、不可拆组。只自动识别有直接回边的单基本块循环，复杂控制流请用显式提交完整路径的 [ScheduleContract](contract.py) 接口。没有评测器时不作真机承诺。

详见[动态排程与覆盖边界](micro/README.md#动态排程与覆盖边界)。
