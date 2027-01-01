# 18　用同一次 dispatch 的计数器校验 WMMA 发射与稳态吞吐
n历史实验已移至 GEMM 回归工具。从本项目 wmma_issue 内层目录运行前执行 `export PYTHONPATH="$PWD/../../..:$PWD/../../../kernel_gen/gemm:$PWD"`。

2026-12-17，RX 7900 XTX，gfx1100，wave32。结论限定于本页列出的代码、寄存器用法和驻留条件。每个 TG 128 线程、49152 B LDS，48 个 TG。所有周期数字先在同一 wave 内相减，再跨 wave 统计。

## 三种读数和使用规则

- **ATT tick** 用于观察发射顺序、回压、等待及分支。按本机 ROCm 的 `experimental/thread-trace/trace_decoder_types.h` 第 130–134 行，成功发射取解码事件的 `time + stall`。保留解码值，即使接口描述使用 shader clock，当前实验也不支持把这些差值直接代入 sclk 方程。还不能定位差异发生在硬件、数据包还是解码环节。
- **sclk** 取 `HW_REG_SHADER_CYCLES`，20 位差值取模。依据 [GFX11 编程手册](../../../../manual/GFX11_Shader_Programming.pdf) §3.4 正文 p.48，跨 SIMD 不能直接作差。测量长序列的斜率，消除固定读数成本。限制单段 REALTIME 小于 100 µs，以避免本机频率范围内跨整圈。计数器给出 wave 经过的周期，不能由它直接得到某条指令完成时刻或全卡忙碌比例。
- **REALTIME** 以 64 位消息和 lgkmcnt 等待包围计数窗口。设备返回 hipDeviceAttributeWallClockRate = 100000 kHz。消息及等待也消耗时间。HIP event 另计整次 launch。两者不用于拟合单条指令。

§4.6.9 正文 pp.111–113 描述 WMMA 数据相关约束。固定 A/B，九组累加器轮转，同类型 D→C 或 C=0，避免 D→A/B。§4.6.10 正文 p.115 的 F16/IU8 32、IU4 16 是手册表值。实测长期间隔包含本机发射和操作数条件，不用表值替换实测，也不把差值解释为已经识别的物理开销。

## 两组校准与独立检查

[探针](../../../../kernel_gen/gemm/peekperf_regression/clock_study/clock_probe.py) 从 [prefix6.s](../../../../kernel_gen/gemm/peekperf_regression/history/experiments/four_slot/prefix6.s) 生成临时副本，固定源文件、重编父 CO 的 SHA-256。诊断版声明 SGPR 从 32 增到 45，保留 248 VGPR。先运行父 kernel，再跑诊断 kernel 做预热和校验，最后计时。独立 kernel-trace 检查了两次填充在 dispatch 1、3，父 kernel 在 2，诊断版在 4、5。351 份 ATT 都指向 5。归档时检查 CO、源代码、完整拼接、标记、指令和 SE 覆盖。变更工具链或 launch 序列后要重新确认编号。

每种配置无追踪运行 10 批，每批 512 次，只取每批最后一次的 192 个 wave，去掉前三批。另做 3 次单独 ATT 采集，每次同时取 192 份计数和 6 个 SE 的 CU1 SIMD0 共 6 份 trace。比较同一 dispatch 内两个样本群的中位数，未建立单个 trace 与输出 wave ID 的一一映射。回读检查 wave 内各 lane 一致。归档保留计数数组、选定事件和哈希，略去排空值及 LDS 实验未使用的内部标记，不包含完整 ATT 包。

### 裸指令和独立 VALU

60 组配置中 54 组用于指令校准。每轮 16、32、64 组，循环 5 次。两端长度求每组斜率，32 留出验证，另用总窗口斜率和三次追踪的内部间隔复核。尾部 ATT 间隔另与原 throughput.predict 对照。下表是特定重复模式下每组的稳定值。

|操作|C|sclk|ATT tick|
|---|---|---:|---:|
|F16、BF16（两种累加精度）、IU8|VGPR|34|17|
|同上|0|33|16|
|IU4|VGPR|18|18|
|IU4|0|17|17|
|F32←F16 后跟 k 条独立 v_add_f32|VGPR|34+k+1|17+k+1|

混排使用 k=1、2 拟合，3、4、8 留出。接口只开放这些 k。v_mov 控制组的 sclk 斜率为 1。IU4 和混排排除了统一乘二。原始 issue_trace 探针另测 16→64 条 F32←F16，192 个 wave 的计数差均为 1632，ATT 标记差为 816。不能据此按指令类型逐项缩放任意混排时间线。

### LDS 固定窗口

57 组配置复用 [原 19 种排列](../selfstudy/wmma_lds.py) 的 body。D 是 ds_load_b128，M 是 F32←F16。D 的目标与矩阵输入独立，循环末尾等待 lgkmcnt(0)，标记改用 s30，保留 s33 中的时间高位。沿用 prefix6 的地址、LDS 及前置初始化，循环分支与旧批量探针不同。按 16、48 轮总周期差除以 32，留出 32 轮。留出相对误差以及 7 个无追踪批次与 3 次追踪各自斜率相对主斜率的最大偏差均须 ≤2%。这是本次验收阈值，不能当作跨环境误差保证。

|窗口|无追踪 sclk/轮|48 轮 ATT 标记间隔中位数|
|---|---:|---:|
|9M|306|153|
|12D 9M|342|291|
|6D M 6D 8M|367|282|
|6D 4M 6D 5M|366|281|
|交替后补齐 D|620|415.5|

ATT 间隔跳过前三轮再按每次采集求中位数，表中再取三次中位数。按 ATT 排序会把比 342 慢的 367 排到前面。18 个非空窗口通过；空对照从 24 变成 26 sclk，拒绝查询。不能从这些值减掉空循环再相加，也不能把独立读模型用于 D→M 真依赖。尤其不能把两段 342 直接拼成 GEMM 的预测。

## 用真实 coreloop 检验

另 6 组配置为 M=576、N=768、K=640/1152/1664 的两种插桩。两种均与原始 CO 的全部 FP32 输出逐位比较，未另做 CPU 数学参考。取最后的累加器读回后再读结束计数。计时排除入口准备和结果写回。

- 每四个 TileK 加一次内部时间戳。K=640 的四个间隔为 3153、3067、3067、3067 sclk，去掉启动段得 766.75 sclk/TileK。三次追踪同时读取计数，四步间隔约 3069 sclk，ATT 约 2321 tick。
- 仅测端点，循环正文保持原样。20、36、52 个 TileK 的计数中位数为 15203、27422、39678。斜率 (39678−15203)/32 = 764.84375 sclk/TileK，中间点比线性预测少 15.5 sclk。核对两种插桩和追踪前后总周期差低于 2%。
- 每 TileK 有 18 条 WMMA，裸计算基准 18×34 = 612 sclk。两种方法得 612/766.75 = 79.82% 与 612/764.84375 = 80.02%。多出的约 153–155 sclk 是相对裸计算的净差，不能全部归给某个等待。这里比较的是固定 wave 的稳态周期中位数，不是全卡利用率。
- 仅端点 K=640，三次 ATT 中相邻 TileK 首条 WMMA 间隔为 579、579、580 tick。REALTIME 无追踪约 5.72 µs，追踪时 13.40–13.48 µs。实际频率和采集条件不能假定相同。整核 K 斜率得到的 94.7% 和截图换算的时间都不能作为该段利用率。

## 使用、复现与验收

在 wmma_issue 内层目录执行。Python 3.10+。离线回放检查固定证据哈希，重新计算报告。ATT 查询保留历史默认值。sclk 只能查询上述探针。

~~~bash
set -eo pipefail
python3 -B -m peekperf_regression.clock_study.clock_model | cmp - selfstudy/results/clock_model_v1.json
python3 -B -m peekperf_regression.clock_study.clock_model --lds | cmp - ../../../kernel_gen/gemm/peekperf_regression/clock_study/results/lds_clock_model_v1.json
python3 -B -m selfstudy.throughput wmma_f32_16x16x16_f16 --unit sclk --valu 3
python3 -B -m selfstudy.throughput wmma_f32_16x16x16_f16 --unit att --valu 3
python3 -B -c 'from peekperf_regression.clock_study.clock_model import lds_window; print(lds_window("cluster",grid=48,threads=128,wave_size=32,lds_bytes=49152))'
~~~

新采集在独立目录执行，保留完整 UI 文件。每个配置下 att0、att1、att2 对应三次复测。新测不自动覆盖已审核的模型。

~~~bash
set -e
r=$(mktemp -d)
cp -r selfstudy/results "$r/results"
export SELFSTUDY_RESULTS="$r/results" SELFSTUDY_WORK="$r/work"
python3 -B -m selfstudy.target --force
python3 -B -m pytest -q tests --run-environment-checks
python3 -B -m peekperf_regression.clock_study.clock_probe "$r/base" --gpu
python3 -B -m peekperf_regression.clock_study.clock_model --collect "$r/base" --evidence "$r/base.xz" >"$r/base.json"
python3 -B -m peekperf_regression.clock_study.clock_probe "$r/lds" --gpu --lds
python3 -B -m peekperf_regression.clock_study.clock_model --lds --collect "$r/lds" --evidence "$r/lds.xz" >"$r/lds.json"
~~~

旧通用时间线另用 `python3 -B -m selfstudy.evaluate --check --worst 0` 验收。当前整例精确 1352/6126，逐行精确 73200/175435，低于 90% 门槛。保留失败结果。query、sim 及旧 steady_throughput 只能作为 ATT 候选分析。任意 VMEM、屏障、依赖、分支和多 wave 竞争组合的逐指令耗时仍未验证，不能用旧模型的分数宣布真实性能或排除候选。新窗口必须重新做长度留出、重复采集和真实循环交叉检查。
