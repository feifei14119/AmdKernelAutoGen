# 测量口径与可信度

依据：ROCm ATT `trace_decoder_types.h` 的 successful issue 定义；§1.4.1 的发射/执行分离，PDF pp.31–32；§5.1/§5.4 的资源与互锁说明，PDF pp.206–218。

ATT 使用 `time + stall` 作为 successful issue。`duration`、发射后到执行的排队时间、数学管线占用和程序端时钟不是同一指标。图中很早发射的指令仍可能在执行端等待。

分别报告以下数量：

1. 采集有效率：是否有完整 trace、足够相邻迭代、是否丢行。
2. 重复性：同一行在各迭代的 min/max、jitter，以及跨运行重复。
3. 稳态：尾部间隔及每个 item 的相对位置分别是否稳定。
4. 模型精度：全部有效用例的 exact rows / measured rows；不能只取模型能解释的子集。
5. 理论状态：derived / assembler-confirmed / hw-confirmed / contradicted / unverified。

这些比率均不是统计置信区间。同一 wave 的多个循环不是独立硬件抽样；跨长度和两次运行的一致性也不等于 95% 置信度。

两条 warmup WMMA 不能保证后续混合流已收敛。固定 group 1、group 12 或只扔掉循环前两次均不能替代窗口内的稳态检查。即使间隔已固定，第一次进入混合流的整体相位也可能不同；exact row 会累计这种偏差。

单 workgroup 为 wave32、64 KiB LDS 不证明被测 wave 独占 SIMD/WGP。当前 ATT 默认批量发射 1024 个工作组，必要时更多。此前单工作组隔离未捕获到 wave，保留 `results/isolation_status_v2.json` 的限制。一次仅运行一个 GPU 测量任务。

正确性结果必须有不同的 ref/stale；不能用 timing token 证明数据安全。具体方法及当前 D→A 反例见 [wmma-hazards.md](wmma-hazards.md)。
