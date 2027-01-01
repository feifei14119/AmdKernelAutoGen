# gfx1100 离线 ISA 排程

操作组参数、硬约束、软保序、Flat 搜索和计数口径见[搜索空间与剪枝](SearchSpace.md)。本入口支持 operation_groups 和 relax_soft，原有 chains 始终是硬约束。

## 快速使用

从 gfx1100 目录运行。只需 Python 3.10+ 标准库，输入是已经验证过的直线汇编片段。完整 kernel 保留在原目录。本页的穷举和最优结论只覆盖给定片段与约束。

```bash
work=$(mktemp -d)
python3 -B -m asm_opt schedule --input asm_opt/examples/packets.json --out "$work/search"
python3 -B -m asm_opt schedule-replay --input "$work/search" --out "$work/replay"
python3 -B -m asm_opt.test.schedule_audit --out "$work/audit.json"
```

[四包样例](../examples/packets.json) 包含两条 LDS 读、两条矩阵指令、一条全局读、一条 VALU、一条 SALU 和固定的全等待。最后两条计算指令构成一条额外保序链。可删掉这条限制来扩大搜索空间。独立读的地址和寄存器需要由调用方确认。例子只演示排程，没有初始化寄存器和分配内存，不能直接启动。

```python
from asm_opt import schedule
from asm_opt.core import read

request = read("asm_opt/examples/packets.json")
request.update(algorithm="exact", budget=630, top_k=5, pc=4)
report = schedule(**request)
for i in report["representatives"]:
    row = report["ranked"][i]
    print(row["order"], row["score"], row["warnings"])
```

## 输入、合法性与边界

- instructions 按父版本顺序，每行一条已展开指令，编号从 0 起。dependencies 是附加的前向边列表，如 `[[0,3],[2,3]]`。chains 为任意数量的有序 ID 列表，允许交叠。后向硬边表明输入并非给定约束的合法父版本，直接拒绝。
- 自动推导 RAW、WAR、WAW、隐式寄存器和等待依赖。固定同步、特殊状态、写请求和不支持移动的指令。矩阵指令保序。只在全部访存都是普通、可移动的 global_load 与 ds_load 时，允许两种独立地址空间的读相互穿插。每类计数器内的请求仍保序。出现其他访存则所有请求保序。缺少硬件解码的指令报错。scope.predecessors 为每个 ID 的直接前驱位图，含固定锚点限制。
- 每个完整顺序都经 reorder.verify 复核指令守恒、寄存器版本、请求顺序、硬边和已知 WMMA 危险间隔。调用方仍须保证父片段合法、外部活跃值、跨轮数据寿命、发布语义及边界处额外安全距离。需要跨等待或屏障时使用 [micro 的证明接口](../micro/README.md)，提供精确作用域。禁止用片段搜索跳过该证明。新入口拒绝标签和控制流。接入完整 kernel 用 optimize 或插件。
- waves 默认每组 4 波，groups 默认同时驻留 1 组，active_wgps 默认 1。pc 是入口字节地址，按估计编码长度更新。cache 默认 GL2，auto 需要真实的全局访存地址。addresses 按原始 ID 传入每条访存 32 个 lane 的字节地址，重排时一起移动，重复执行沿用同一组地址。未给地址时保留模型的假设和警告。profile 可由 Python 调用方传入 gpu_sim.profile.load() 的设备字典，CLI 默认使用仓库快照。
- objective 默认 steady_throughput，按 iterations 轮测算每轮稳态 sclk，默认 12，最少 4。只重复输入片段，未包含的循环控制或尾部不会自动补齐。elapsed 比较从冷启动到所有操作完成的单次 sclk。两者均由 gpu_sim 计算。首轮完成时间、阻塞汇总和收敛性另列。任何未收敛项都阻止全局最优声明。

## 搜索与输出

| algorithm | 行为 |
| --- | --- |
| exhaustive | 按就绪集深度优先遍历所有拓扑序，复用父前缀 |
| exact | 单轮目标用严格下界剪枝，同时保留 Top-K 及容差内并列。仅在所有波已消费前缀、已排 ID 集和完整继续执行状态相同的情况下复用下一条转移。仍逐条复核合法性。稳态禁止用单轮下界或状态合并 |
| beam | 保留 width 条前缀，优先不同的已排集合。估计的完成时间和发射时钟只引导探索 |
| local | 从父版本出发，按相邻交换、远距离交换、双向插入拓展，最多探索 width 个中心 |
| hybrid | 默认。组合完成时间和发射时钟两类 beam、可复现随机拓扑序、最多四条的局部穷举、交换与插入。未走完的窗口不计入 windows_complete |

budget 默认 256，限制不同的完整排列尝试数，含父版本和复核拒绝，前缀扩展单独计数。width 默认 12，seed 默认 1100。小窗口可先计算保序多项式系数设置预算。6 条 DS 和 4 条 WMMA 无跨包约束时有 210 种。四包样例有 630 种。大窗口建议先用 hybrid。只有 exhaustive 或 exact 完成且稳态收敛时，model_optimal 才可为真，范围仅限当前目标、模型和硬边限定的搜索空间。

input.json 保存原输入。report.json 记录模型和参数摘要、父序列、所有已评分排列、复核失败、剪枝和停止原因。ranked 按周期和 ID 顺序稳定排序。top_k、near_ties、representatives 使用零基下标。默认 top_k=4，tolerance=0.02。近似并列中优先保留不同搜索来源，余位按排名补足。rank-1.s 等按一基排名保存 Top-K 与代表的并集。重放会重跑搜索，检查报告和片段。建议锁定同一 Git 版本。

## 分开验收

[联合验收原始结果](schedule-audit.json) 由上面的 schedule_audit 命令生成。两包和四包穷举分别验证搜索覆盖、精确搜索和预算内损失。另外对公开的 odd 快照按入口对齐、指令数量、首段矩阵长度、尾部同步分组。检查组内 ISA 及固定尾部一致、合法性和原始归档摘要。模拟时加入完整控制尾部。所有结果只用于回归，不能充当新盲测。

每组的预测排序按周期和模式名确定，报告实测最佳是否进入预测前三、前三召回的并列范围、首选周期相对已测最佳的损失和 2% 并列范围内的可能损失。真实差异超过 2% 才计显著对。预测并列、未收敛和不稳定均不给正确分。推荐仅供后续真机验证，不能按单次模拟直接替换生产内核。
