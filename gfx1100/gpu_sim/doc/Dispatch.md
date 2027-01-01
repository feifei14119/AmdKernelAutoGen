# LDS 读分派和矩阵发射的联合实验

2026-12-17，RX 7900 XTX，gfx1100，wave32，48 个工作组，每组四波并预留 64 KiB LDS。全部独立于算子工程。

[实测归档](../reports/dispatch-20261217.json.xz) · [逐项评分与反转对](../reports/dispatch.json) · [探针](../../hw_prob/gpu_sim_prob/dispatch.py) · [CPU 回放](../audit/dispatch.py)

## 问题和对照

旧 odd 归档中实测差异超过 2% 的 101 对里，默认模型分对 19 对，剩余 82 对全部来自 11 条 LDS 读的四组。默认模拟给每个独立读预留一个向量发射槽，对从计算切到内存的突发另计转换时间。当计算遮住数据返回，两个读段只要总请求数和转换数一致，就容易预测为同速。

本轮新采 438 个窗口。每组入口 PC 模 128 为 4。相同工作量的比较要求读宽度、矩阵类型、各类指令数量及控制尾部一致。各读目的和累加器独立。b32、b64、b128 都按各自宽度连续访问，保持初始化覆盖所有读地址。所有循环末尾排空 LGKM，热 VMEM 另排空 VM。使用 SHADER_CYCLES 无追踪计时，每种轮数发射六次，丢弃首样，按同一轮数各波的中位数取 64 到 320 轮的配对斜率，192 轮复核线性。所有斜率和两段跨度应与中位数相差不超过 5%。另起进程用同一可执行文件采集 16 轮 ATT，检查六个 SE 的 PC、指令顺序和完整性。归档保留逐次时钟样本、ATT 逐指令间隔中位数及 trace 文件摘要，未内嵌原始 trace。首次 transfer 采集遇到 v_add_f32_e32 编码名差异，明确匹配 LLVM 紧凑编码后重新完整采集。预测保持冻结。

新对照里 11 条 b128 读和 7 条矩阵的两段读，分为 2+9 条时约 297 sclk，3+8 条时约 306 sclk。对应两处 D→M 的 ATT 发射间隔由 7、7 tick 变为 8、15 tick。b32 和 b64 在相同两个切分下均接近 306 sclk。可见只计 DS 条数、只计切分次数都会丢失信息。ATT 间隔用于定位变化，不换算成无追踪周期。

## 可证伪假设

仅 `engine.simulate` 的显式 `dispatch_experiment` 参数启用实验。默认硬件模型、设备参数、增量搜索和候选排序不变。实验限定单组四波且 LDS 无 bank 冲突。实验和旧 split_sensitivity 互斥。禁止据此晋升或淘汰候选。

- base 是当前事件引擎。
- coupled 在每个 SIMD 的连续读序列上再设一个分派端口。每次请求按 `next = max(next, edge) + 2` 预约，edge 为已有向量入口的预约开始。后继矩阵最早在 next 减一时开始服务，允许一拍重叠。切换到其他类型即结束当前读段。两拍有效间隔来自 depth 短读序列中随请求数增长的额外时间，是待检验的候选值。
- pressure 增加按 lane 累积的连续字节需求。首次超过 128 字节后，假设 SIMD 同相竞争被打散，余下模拟取消额外分派约束。128 来自 b128 连读 8 到 9 条的过渡，b64 和 b32 对照暂未观察到相同过渡。这个阈值和持续至模拟结束的假设均未获得物理 FIFO 证据。模型不读取算子名、面板、切点、实测间隔或排名。
- guarded 是审计侧的适用范围实验。对 LDS 读累计每组串行服务与一个返回尾部，按已给矩阵服务时间减去可隐藏部分。遇到全等待仍有未覆盖工作，或片段末尾仍有余量，就回退 base。其余使用 pressure。单独见 [dispatch_guard.py](../audit/dispatch_guard.py)。它没有重建真实队列的逐波到达和返回。

## 结果和拒绝原因

表中为显著配对正确数 / 显著总数，括号内为反转数。余下为并列或未能判断。相对误差取每个窗口的绝对相对误差均值。depth 的 84 个窗口包含 2 个时钟不稳定项，其他面板均稳定，所有模拟均收敛。

| 面板 | 窗口 | base | pressure | guarded | base → guarded 平均误差 |
|---|---:|---:|---:|---:|---:|
| depth 训练 | 84 | 无显著对 | 无显著对 | 无显著对 | 2.418% → 1.248% |
| dispatch 训练 | 108 | 0/157 (0) | 84/157 (0) | 108/157 (0) | 2.339% → 0.420% |
| BF16 两段 blind | 54 | 0/38 (0) | 38/38 (0) | 38/38 (0) | 1.917% → 0.199% |
| 异构及三段 transfer | 88 | 213/281 (0) | 204/281 (6) | 216/281 (0) | 2.886% → 1.500% |
| 三段 BF16 confirm | 104 | 72/237 (1) | 54/237 (0) | 136/237 (7) | 1.631% → 1.026% |
| 旧 odd 回归 | 96 | 19/101 (0) | 101/101 (0) | 101/101 (0) | 1.469% → 0.272% |

前两个训练面板只在采集前冻结了旧模型。pressure 和 coupled 在 blind、transfer、confirm 三组上均先冻结再采集。guarded 的设计使用了 transfer 的反例，只有 confirm 属于它的独立留出。上述样本已公开，后续版本只能用于回归。分项结果保留模型与 guard 的冻结匹配标记。

**三种实验均未达到通用晋升条件。** transfer 上 pressure 的 6 个反转均涉及 1、10、1 条 b128 读与各 2 条矩阵相间的循环。中间读段后记录到 23 tick，另外六条路径对应的间隔只有 7 tick。该反例否定了超过某个载荷就一直取消入口争用的简单假设。guarded 在 confirm 的 7 对反转里有 6 对来自 b64。硬切换会在任务接近暴露边界时引入新的错误排序。

后续[队列与错相启动实验](Ingress.md)已检查相同读量的不同启动相位与首次消费位置。仍需区分等待深度对发射间隔分布的影响。分别验证 LDS 请求能否进入、返回写回能否服务及矩阵能否开始。保留逐 SE、逐迭代时序，检验不同读段之间能否恢复同相竞争。不能根据当前反转对增加固定延迟补偿。

## 复现

在 gfx1100 目录运行。离线回放核对输入摘要、生成的循环、原始 ticks、ATT 长度、预测和入口对齐。

```bash
d=$(mktemp -d)
python3 -B -m gpu_sim.audit.dispatch replay --out "$d/replay.json"
python3 -B -m pytest -q gpu_sim/tests/test_dispatch.py
```

独立复采需真实设备，按顺序执行。新面板需在测量前固定模型与输入。重测已公开的面板只检查复现性。

```bash
set -e
d=$(mktemp -d)
for panel in dispatch-depth dispatch dispatch-transfer dispatch-blind dispatch-confirm
do
    python3 -B -m gpu_sim.audit.dispatch forecast --panel "$panel" --out "$d/$panel.json"
    python3 -B -m hw_prob.gpu_sim_prob.mixed --dispatch "$panel" --gpu --waves 4 --att --out "$d/$panel"
done
python3 -B -m gpu_sim.audit.dispatch pack --directory "$d" --archive "$d/captured.json.xz"
python3 -B -m gpu_sim.audit.dispatch replay --archive "$d/captured.json.xz"
```
