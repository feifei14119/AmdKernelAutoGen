# gfx1100 的 ATT 窗口与真机对照

在 gfx1100 下运行。先检查目标卡空闲、时钟策略和设备序号。使用全新目录，保留解码结果与同派发原始时钟。仅用于诊断。

```bash
python3 -B -m hw_prob.gpu_sim_prob.att_windows --gpu --out "$newdir"
python3 -B -m hw_prob.gpu_sim_prob.att_windows --replay --out "$newdir"
```

使用 streams 的 48 TG × 4 wave、64 KiB LDS host。追踪第二次派发，取每组第五次循环。六个 SE 各取一条完整解码，核对模式设置、WMMA 寄存器、等待和 NOP 序列。时钟取 192 波中位数，ATT 取 6 波中位数，两组没有逐波配对。计时范围为两次 SHADER_CYCLES 读取之间，覆盖终止排空。split 组在最后一次排空前额外读钟，用来检查读钟的扰动。

RX 7900 XTX、ROCm 7.2、AUTO。Mode 0 与 2 分开测量，未运行 Expert Mode 1。8、64 条窗口的周期差除以 56，32 条作为线性检查。本次单累加链 35 SCLK/条、四链轮转 34 SCLK/条，每条完整排空 53 SCLK/包，两个模式的中间点残差都为零。每条 ATT 净值均为 1 tick。四链 64 条窗口为 2196 SCLK、1227 tick，插入读钟后两段分别为 2196、8 SCLK。中间读钟改变了等待所在的位置，不能用后段估计原始等待。

独立实验固定每包一条 WMMA 和一次完整 VA 排空。将 0、16、32、48、64 条 s_nop 0 放在排空后或排空前，每组八包。后置减前置除以八得到 0、16、32、48、49 SCLK。此差分仅衡量可隐藏成本。不能据此确定物理执行区间、放宽等待、标定任意寄存器布局，或对原始 ATT 统一缩放。

## GEMM 位置对照

使用 [att_sensitivity.py](../../kernel_gen/gemm/S5_isaOpt/att_sensitivity.py) 生成独立报告。以下示例只适用于交付 1797856904484871114，须核对当前已验证源码、形状、设备、输入轮换和源码行。保留原交付目录。每个位置前后移动相同数量的独立 NOP，原指令相对次序和等待阈值不变。普通和计时二进制均复核，执行 host 数值检查。六组正反次序交替，每块 AUTO + 5 ms，预热完整输入环，连续采七次派发。对每块所有波的 SCLK 取中位数，再对六个配对差取中位数。动态调频会影响结果。

```bash
cd kernel_gen/gemm
python3 -B -m isa_opt.att_sensitivity --gpu --pci 0000:03:00.0 \
  --source result/hardware/recommended.s --delivery result/hardware \
  --out "$new_gemm_dir" --m 384 --n 1536 --k 320 --copies 165 \
  --lines 343 344 345 347 363 --delays 4 8 16 32 48 64
```

生成的 ttrace.html 将原程序的解码事件与变体的主循环差分并列。区间按首次入口 PC 的再次出现切分，尾段不完整时仅在全程显示。差分含所有动态访问、指令地址变化、下游调度及跨波效应。零差值也可能来自两侧均被隐藏。不能把各行的差值相加、计算占空比或当作原程序的单条指令耗时。

## 原始 SQTT 分块时间修正（实验）

[att_raw.py](att_raw.py) 按 AMD 开源 [gfx10 基础格式](https://github.com/ROCm/rocm-systems/blob/2a2c557f7bbce28e0430add6a742c05a2129bdc0/projects/rocprof-trace-decoder/source/gfx10/gfx10token.cpp) 与 [gfx11 覆盖项](https://github.com/ROCm/rocm-systems/blob/2a2c557f7bbce28e0430add6a742c05a2129bdc0/projects/rocprof-trace-decoder/source/gfx11/gfx11token.cpp) 读取版本 3 的字节流。开源实现仅作格式参考，和本机 ROCm 7.2 动态库不保证同版。VALU_INST 短记录包含时间增量和波槽等字段，不含指令执行长度。用同一派发、SE、槽和原始发射 tick 核对每个 WMMA 和 s_waitcnt 的记录类型。命中通用短记录的 WMMA 净值固定为 1，不能解释为只执行一拍。

实测假设为每个 32 字节块开头，若上一个有效记录后有超过 4 bit 的 NOP 填充，则从该边界补 17 拍。首条为不推进本地时间的实时戳时，从下一个 tick 起补。规则来自本机探针数据，未证实内部原因。上下界各自映射后相减，禁止将总差按比例均摊。若同一 tick 上存在顺序歧义，原始 tick 无法唯一定位块内次序。新报告保留原始 ATT 与可切换的估计轴。每行坐标为估计尝试、估计发射，单位为估计 SCLK。停顿取两者之差，前端何时开始等待仍依赖解码器归因。

在 gfx1100 下按以下方式复测。holdout 组每条 WMMA 后插入 17 种间隔之一，共 11 条 WMMA，单链与四链、Mode 0 和 Mode 2 分开。每次真机采集都要用新目录。末尾复用的等待位置对照不计入 68 项。
```bash
python3 -B -m hw_prob.gpu_sim_prob.att_windows --gpu --holdout --out "$otherdir"
python3 -B -m hw_prob.gpu_sim_prob.att_windows --replay --holdout --out "$otherdir"
cd kernel_gen/gemm
PYTHONPATH=../.. python3 -B -m isa_opt.att_clock_audit result/isa_opt/att-clock/raw/{A2,auto0,auto1,auto2,B1,C2,longB2,longC2}
```

2026-12-24 AUTO。常规 24×6 个完整窗口、间隔组 68×6 和同配置复采 68×6 均匹配各自 192 波时钟中位数。第一次间隔组用于发现实时戳边界漏补，复采检验重复性。原始等待对照 0、16、32、48、64 个 NOP 时，净停顿从 34、16、17、1、0 tick 恢复到估计 51、33、17、1、0 拍。它与差分测出的可隐藏成本使用不同边界，不能互换。历史 8 次 GEMM 派发中 48 条轨迹从全部越界到全部位于同次派发最小和最大 SCLK 之间。范围检查不保证逐波精确，更不能确定矩阵管线何时开始和结束执行。

使用位置对照生成带估计轴的新页面时，在 --delivery 之外传入同一批次的 --trace result/online/1797856904484871114/audit/evidence/winner-att-887591。原始文件缺失时可只查看原始轴。正式报告生成会自动查找原始 ATT，校验失败时提示并保留解码结果。此诊断不影响排名。

## WMMA 排队与 VA 放行点

[att_queue.py](att_queue.py) 在 RX 7900 XTX 上依次发射八条 FP16 到 FP32 的 WMMA。对照组末尾一次 D0，观测组依次 D7 到 D0，D 表示 depctr_va_vdst。所有寄存器先初始化并排空，最后完整排空后读钟。用同一组的第 5 次执行比较 6 个 SE 轨迹和 192 波周期中位数。阈值指令的放行时刻约束已完成的数量，只有同型 FIFO 假设下才关联到具体一条指令。等待到达过晚时只能观察到上界。

在 gfx1100 下，grid 和 check 指向各自全新目录。先确认目标卡 AUTO 且空闲。复核已有数据用 --replay 代替 --gpu。
```bash
python3 -B -m hw_prob.gpu_sim_prob.att_queue --gpu --out "$grid"
python3 -B -m hw_prob.gpu_sim_prob.att_queue --gpu --grid "$grid" --out "$check"
python3 -B -m hw_prob.gpu_sim_prob.att_queue --replay --grid "$grid" --out "$check" --profile
```

标定的 48 TG 各有四个 wave。Mode 0 和 2、1 和 4 条累加链、B 与 C 相对 A 的 16 种模 4 寄存器布局分别取连续发射组的首个阈值放行延迟 L 和后续放行间隔 S。另用均匀长间隔、89 条 NOP 的低占用组和两组不均匀间隔验证。检查组只覆盖 C 相对 A 为 2 的布局。常规 768 个观测窗口和额外 288 个窗口末次排空均符合预测，逐级等待与仅 D0 对照的硬件周期中位数一致。该探针使用零操作数，只检查时序，不能用于证明数值正确性或等待安全。

[att_service.py](../../kernel_gen/gemm/S5_isaOpt/att_service.py) 对单波定义预计服务起点 Bᵢ = max(发射ᵢ, Bᵢ₋₁ + S)，服务区间 [Bᵢ, Bᵢ + S)，预计退休点 Bᵢ + L。队列从主循环入口连续传播，区间统计截取相交部分，包含上一轮留下的服务。假设本机单 WGP 一组、每 SIMD 一波，无其他矩阵争用。显示只适用于原始 ATT 已校验、工作组 128 线程、wave32、Mode 2、统一布局且单链与四链测值相同的原地累加场景。混入其他向量运算、缺少校验或 VA 等待点偏差超过两拍时隐藏服务条。两拍是诊断显示条件，不能视为执行边界误差保证。全程视图截断于最后一次 WMMA 事件，只在相邻入口组成的区间报告模型覆盖率。

VA 检查在等待到达时按已发射总数减去允许在途数取预计退休点，与到达时间取较晚者。预测复用了修正 ATT 的发射和尝试时间，适合检查轨迹相容性，不能代替独立硬件验证。服务覆盖率不参与排名，per_cycle_busy 保留 null。模型假设首条发射即可进入服务，即使放行预测完全相符，真实内部级间延迟也未唯一确定。
