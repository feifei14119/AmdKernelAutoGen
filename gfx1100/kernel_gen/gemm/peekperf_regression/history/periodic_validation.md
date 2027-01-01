# gfx1100 周期调度重构验收

正式流程使用独立冷启动、默认 AUTO 工作点和固定的 4 wave 实验条件。该条件仅用于纵向对照。调度器不得读取此表、旧计划、历史排布或测量结果。只在新批次冻结后对照历史结果。

每个阶段先审查改动，再交给新的执行者运行。公共模块在移除 op 的归档中验证。算子插件只传递语义、资源和时序约束。检查指令身份、单位、证据缺项、未知硬件行为、硬编码的几何和固定指令组合。分开记录硬件模型的未满足项与软件测试的通过数。

```bash
cd gfx1100/kernel_gen/gemm
python3 -B workflow.py algorithm
../../clock_control/clock.sh status
python3 -B workflow.py online fresh --gpu -- --mode peek-perf --waves-per-tg 4
python3 -B workflow.py online verify
```

正式吞吐按配置时钟折算，外窗为实际设备时间。搜索耗时采用 Online summary 的 elapsed，不含前置 Design 和正确性验证。初始搜索轮最佳值仅作诊断，与独立确认结果分列。A/A 不可比时，记录失败并保留上一份有效交付。比较首轮时核对相同机器码和相同工作量。

| 阶段 | 批次 | 首轮 TFLOPS | 确认 TFLOPS | 周期 | 外窗 ns | 真机次数 | 搜索秒 |
|---|---|---:|---:|---:|---:|---:|---:|
| 重构前最后有效交付 | 1798446493744486926 | 95.71 | 116.475 | 8044 | 7240 | 1598 | 2654 |

重构前有效交付使用三块搜索复测，分支起点已切换六块正反配对。批次 1798453297595994901 的最终 A/A 频率离散，八个设计均未满足双时钟可比性，不能视为有效性能基线。

## 1–2
Stage 1 AUTO v3: 1598 trials, 2619 s, 2/16 comparable panels, no valid winner. Stage 2 AUTO v4 full-ring settling: 1798461376739833345, 48 periodic, 87552 fast, 1587 GPU, 2628 s search, 103.046 TFLOPS confirmed, 3360 ns outer. Protocol changed, do not rank against v3. Scheduling uses ports, dependency windows and proof domains without geometry keys.
1798467696302162645 Stage 3 generic queue pressure and exact duplicate filtering. 102.379 TFLOPS 3400ns 2438s search 1650 trials. Stage 1 v4 control 1798464594964849284 102.888 3400ns 2574s 1605 trials. Search plateau under review.
1798470784070162309 Stage 4 RAW neighborhood, 21 ATT captures 58 measured zero promoted, 101.793 TFLOPS 3400ns 2569s search 1634 trials.
1798473983028367167 Stage 5 feedback-aware prefetch 102.817 TFLOPS 3360ns same CO as stage 2. 1668 trials 2383s including confirmation. 52 ATT measured zero promoted.
1798476723823580106 Multi-hotspot trial 101.995 TFLOPS 3400ns 2299s. No promotion in 12 combined schedules. Remove forced admission.
1798479454494953711 Stage 6 same CO as stages 2 and 5. 102.589 TFLOPS 3400ns 2549s 1704 trials. No structural replan triggered. 40 ATT measured zero promotions.
1798482575197211743 Parent-bound feedback and proof reuse. 101.746 TFLOPS 3360ns 1837s 1629 trials 23 trace_move measured 0 promoted. Correction for stage 6: action.mechanism includes controls, 51 measured 10 retested 0 promoted.

## 同输入消融

[三组原始结果](periodic_ablation.json)对应 e423812。静态组 96.391、模拟组 102.528、反馈组 101.746 TFLOPS。后两组外窗均为 3360 ns。反馈组减少 90 次测量，耗时减少 2.9%，没有证明峰值改善。公共准确性检查仅 6/56 通过，模型用于排序，不能单独证明优劣。
1798487963880767098 Adaptive trace quota 101.429 TFLOPS 3400ns 1802s 1622 trials 8 ATT direct 0 promoted. 6 periodic promotions.

## 反馈预算调整后

[最终同输入消融](periodic_guard.json)对应 358505f。反馈 101.429、模拟 101.404、静态 96.777 TFLOPS，耗时分别 1802.5、1750.5、1043.3 秒。反馈少做 50 次真机测量，多用 52 秒，未证明反馈提升峰值。相对阶段一同协议对照耗时降低 36.9%，外窗同为 3400 ns，标称吞吐低 1.42%。保留该差异为未解决项。没有用历史优胜方案替换本次结果。
