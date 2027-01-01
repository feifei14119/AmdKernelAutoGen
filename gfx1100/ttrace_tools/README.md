# 通用 ATT 采集与离线分析

在 gfx1100 目录运行。离线工具只依赖 Python 标准库，直接读取 rocprofv3 已解码的 JSON。

```bash
python3 -B -m ttrace_tools /path/to/dispatch > events.json
python3 -B -m ttrace_tools /path/to/run --summary > summary.json
```

默认模式要求目录中只有一份 code.json，输出完整 wave 的指令事件、PC、停顿中位数和拒绝原因。汇总模式允许多个派发，按操作码和等待位置统计，保留旧报告字段名。两种模式均使用原始 ATT tick，字段名中的 cycles 不代表 SCLK。

- capture_command 接受调用方指定的 profiler、解码库目录、程序参数、符号、采集范围和硬件选择，返回可交给 subprocess 的参数列表。调用方负责启动程序和核验对应的二进制。
- decode 可接收同一二进制的 PC 表。未提供时指令 ID 留空。bindings 按已证明的排列或唯一编码关联指令。observations 仅聚合给定窗口内已绑定事件。
- 指令移动、证明和搜索由 [asm_opt](../asm_opt/README.md) 完成。算子自定义的窗口和语义由算子插件解释。

本目录不检测或加载架构补丁。需要 gfx11 分块时间轴修复时，单独按照 [ttrace_patch](../ttrace_patch/README.md) 采集或重放，再把输出目录交给本工具。离线导入不会修复已经生成的时间戳。

## 单 wave 动态依赖与停顿链

```bash
python3 -B -m ttrace_tools /path/to/dispatch --causal --profile gfx11 > chains.json
python3 -B -m ttrace_tools /path/to/dispatch --causal --edges dependencies.json --details > graph.json
```

两类边可组合。省略两者时仅保留孤立节点和未知原因。离线边文件使用同次派发的 PC，例如 `[{"producer":24,"consumer":28,"kind":"RAW","distance":0}]`。Python 接口 `analyze(decoded, ids, window, edges, profile="gfx11")` 沿用 observations 的映射与半开窗口，传入边使用原始映射 ID，窗口使用当前机器码的指令索引。调用方负责核对映射和二进制。

- 每个动态实例为一个节点，重复经过同一 PC 时独立计数。省略 distance 选此前最近一次匹配。地址不递增时分段，distance 为 0 只找本段，1 找上一段。遇到嵌套循环或间接跳转，段号不一定等于算法迭代号。
- 默认不假定硬件计数器。可选 gfx11 规则仅识别常见请求和显式等待。全量等待保留多个可能来源，部分等待试探同类请求的 FIFO 边界。实际完成顺序、跨 wave 争用、屏障对端和精确服务时间均不可由此确定。未映射或缺证据的来源保留为空。
- `chain_ticks` 是所给依赖图中路径上观测 stall 的最大累加值。`slack` 衡量经过该节点的最长停顿链距最大值差多少。独立 wave 不相加，图未覆盖的资源和隐式依赖可能改变结果。不能用该值替代真实延迟或预计加速量。
- 每次停顿按候选边均分，每 wave 汇总后再跨支持该解释的 wave 取中位数得到 `ticks`。`support` 是支持 wave 数。`confidence` 是每个 wave 分得的停顿占该解释相关原始停顿的比例在窗口内所有 wave 上的均值，缺席计零，未知来源记零。它反映重复性和歧义，不能解释为归因正确的概率。`critical_fraction` 为支持 wave 内零余量停顿份额的平均值。
- `--details` 展开各 wave 内节点，parents 每项为上游节点索引和边类型。原始事件发生时间和停顿量来自 ATT，依赖、关键性、潜在原因均为分析推断。

在整个 wave 上解析依赖，再裁剪计时窗口。指向窗口外生产者的解释归为 `outside_window`，不提供可调度 ID。完整窗口的 `chain_ticks` 保留所有停顿。另算 `local_chain_ticks`、`local_slack`、`local_critical_fraction`，沿用窗口内的边，只累计有可映射窗口内前驱的已映射节点停顿。这让入口等待和无法绑定的事件仍可诊断，且不会独占局部优化排序。可映射不代表可以移动，移动前仍需调度器证明。
