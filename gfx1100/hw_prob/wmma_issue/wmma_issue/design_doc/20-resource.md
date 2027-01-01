# 20　四 wave 资源与真实循环扫描
n历史实验已移至 GEMM 回归工具。从本项目 wmma_issue 内层目录运行前执行 `export PYTHONPATH="$PWD/../../..:$PWD/../../../kernel_gen/gemm:$PWD"`。

延续[双时钟实验](18-clock-domains.md)的主机、源代码和驻留条件。保留 10 批无追踪计数，每批取最后一次 dispatch，每次包含 192 个 wave。去掉前三批，在剩余各批取 wave 中位数。两种长度同序号批次相减除以 32，报告七个斜率的中位数、范围。中间长度留出，只对该长度另采一次 ATT，检查 6 个 SE 的 dispatch 5、拼接、循环次数和 CO。各批斜率相对中位数的最大偏差和中点相对误差均 ≤2% 才算稳定。追踪扰动单列，不能当作训练特征。范围是观测范围，不是置信区间。

- 152 个固定微循环，长度 16/32/48。V 为独立加法，A 为依赖加法，S 为标量依赖加法，G 为固定输入地址的 global_load_b128，D/W 为 LDS 读写，T/F 为 lgkmcnt/vmcnt 清零，B 为 barrier，M 为独立矩阵，R 消费 D。每轮带等待、标记及循环控制。G 使用重复地址，不能外推到冷缓存。短循环包含取指、分支等成本，不能直接除以条数作为单指令吞吐。
- 10 个 GEMM 变体，长度 20/36/52。每步第一个 9 条矩阵组中前 k 条放在分支前，其余放到 .Lcomp0，第二组原样。无循环内插桩，完整输出与原 CO 比对。prefix0、prefix1 的批间波动超过门槛。prefix4/5/6 结果接近，不能依靠中位数的小数强行排序。
- 原始采集保留在本机临时目录。版本库的压缩证据包含逐 wave 计数差、选定发射序列与哈希。用以下命令离线核查或在相同环境创建新记录，不覆盖旧结果。

~~~bash
python3 -B -m peekperf_regression.clock_study.resource_data | cmp - ../../../kernel_gen/gemm/peekperf_regression/clock_study/results/resource_v1.json
r=$(mktemp -d)
python3 -B -m peekperf_regression.clock_study.resource_probe "$r/train" --gpu
python3 -B -m peekperf_regression.clock_study.resource_data --collect "$r/train" --archive "$r/train.xz" >"$r/train.json"
~~~

## 独立复测的预登记

在新采集前固定 execution.py 和 blind_predictions.json。预测 50 个未用于本次资源拟合的微循环与 10 个新 GEMM 变体。部分切点与更早的 19 窗口重复，不作为全新切点。GEMM 用不同的累加器顺序，同一 k 位置仍有相同条数的独立指令。这检验的是同一模板内的迁移能力。prefix6 旧时长已经公开，不能称为未知 kernel 的盲预测。

按全部窗口及各类别分别报告 ≤2%、≤5% 命中数和最差误差。稳定性沿用上述标准。排名比较限相同工作量，预测或实测相差不足 2% 记为无法区分；波动过大的点不能用于筛选。未通过的类型保留原始预测和测量。发射逐行精度另算。

## 独立验证结果与查询

预登记版本 0ee50e6。每个验证变体另测三个长度，原始计数及 ATT 摘要见 blind_v1.json.xz。60 例中 57 例误差不超过 2%，59 例不超过 5%。GEMM 8/10、LDS 31/32、其他混排 18/18 在 2% 内。旋转后的 prefix1 误差 5.49% 且不稳定，prefix0 误差 3.77%，一例三段 LDS 误差 2.24%。同工作量 GEMM 对比 27 对正确、9 对无法分辨、9 对不稳定；LDS 对比 299 对正确、197 对无法分辨。没有观察到可判别对反转，不能外推成所有组合都能排对。

execution.py 是四 wave 的实验公式。D 的一次连续读组按 24 加读条数，最后一组还考虑剩余 WMMA 未覆盖的等待。W、G、V、A 按不同的组成本计算。GEMM 按两组 12D+9M 加固定流水残余，再按早发布和晚发布分别估算暴露的成本。其常数由切点扫描得出，不代表物理队列容量。该模型包含循环分支、等待、四 wave 同步和跨迭代影响的合计，不能逐条分离贡献。它只验证了同一模板内的迁移。

对外使用 service 查询。kernel 必须匹配固定的四槽循环，拒绝波动过大或超差切点；微循环查询使用 resource_probe.ops 的确切编码和寄存器。校准点标记为实测，留出点返回预测及误差。禁止把窗口值当作单指令延迟。新数据不自动提升为可查询基准。

~~~bash
python3 -B -m peekperf_regression.clock_study.service --kernel ../../../kernel_gen/gemm/peekperf_regression/history/experiments/four_slot/prefix6.s
python3 -B -m peekperf_regression.clock_study.service --window DDDDDDDDDDDDTRRRRRRRRR
python3 -B -m peekperf_regression.clock_study.validate_execution | cmp - ../../../kernel_gen/gemm/peekperf_regression/clock_study/results/blind_v1.json
r=$(mktemp -d)
python3 -B -m peekperf_regression.clock_study.resource_probe "$r/held" --gpu --blind
python3 -B -m peekperf_regression.clock_study.validate_execution --collect "$r/held" --archive "$r/held.xz" >"$r/held.json"
~~~

## 非均匀流水和同步路径预登记

再固定 12 个每四步改变 k 的实际 GEMM 变体，预测使用四个阶段估计周期的均值，检验跨步相互作用是否能忽略。对 12D 与 9M 间插入 T、B、6W、6G+F+6W 的四种路径，写入路径另有末尾 TB，分别使用 1/3/6/9 四个已测位置线性插值，留出 2/4/5/7/8。按相同的 2% 与 5% 标准对照。线性插值是待验证的假设，不预设等待能完全隐藏。

### 复测与修正

12 个非均匀 GEMM 的 9 个误差在 2% 内，全部在 5% 内。插值的 20 个同步窗口只有 14 个在 2% 内、17 个在 5% 内。最大误差出现在 12D 4M 6W 5M TB。插值预测 471.1，实测 404.9 sclk。左右相邻位置 k=3 和 5 都约 469。简单的连续函数会错过这个低点。

对四条路径全部 36 个切点，分别在计时窗口前增加 0、1、2、3 条 s_nop 0，各测 16 和 48 轮，共 288 个无追踪配置。四种布局下 k=4 分别为 404.9、405.0、405.2、405.2 sclk，36 个窗口均满足 2% 复测阈值。改变这 0–12 字节未消除突变，尚未识别内部原因。保留插值失败记录。service 使用经复测的离散窗口，明确标为实测值，不开放未经验证的线性插值。仅放行误差在 2% 内的非均匀 GEMM 预测。

~~~bash
python3 -B -m peekperf_regression.clock_study.cross | cmp - ../../../kernel_gen/gemm/peekperf_regression/clock_study/results/cross_v1.json
python3 -B -m peekperf_regression.clock_study.phase_check | cmp - ../../../kernel_gen/gemm/peekperf_regression/clock_study/results/phase_v1.json
r=$(mktemp -d)
for name in cross phase; do
    python3 -B -m peekperf_regression.clock_study.resource_probe "$r/$name" --gpu "--$name"
done
python3 -B -m peekperf_regression.clock_study.cross --collect "$r/cross" --archive "$r/cross.xz" >"$r/cross.json"
python3 -B -m peekperf_regression.clock_study.phase_check --collect "$r/phase" --archive "$r/phase.xz" >"$r/phase.json"
~~~
