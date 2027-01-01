# gfx1100 Mode 2 的 VA_VDST 等待代价

这个独立探针回答在寄存器完全独立时，减少内部排空能节省多少 shader cycles。所有组都允许合法省去内部等待。结果不能证明带有寄存器依赖的代码可以使用 D1，不能推断退休顺序，也不直接进入调度器或模拟器的成本表。

## 复现

在 gfx1100 目录运行。每次使用新目录，需安装 ROCm LLVM 和 hipcc。前两条命令只用 CPU。最后两条仅在独占 gfx1100 设备时执行，先检查小规模正确性，再测完整面板。

```sh
python3 -B -m pytest -q hw_prob/gpu_sim_prob/test_va_cost.py
python3 -B -m hw_prob.gpu_sim_prob.va_cost --full --out /tmp/va-build
python3 -B -m hw_prob.gpu_sim_prob.va_cost --gpu --out /tmp/va-smoke
python3 -B -m hw_prob.gpu_sim_prob.va_cost --gpu --full --out /tmp/va-full
```

| 规模 | 循环指令序列 | 内部等待间隔 | 每 TG 的 wave 数 | 预热 + 采样 | 程序数 | 单 TG 启动次数 |
|---|---|---|---|---|---|---|
| 快速 | 3 种同型和 1 种三路混合 | 1、3 | 1、4 | 4 + 8 | 128 | 1,536 |
| 完整 | 3 种同型、6 种有序双路和 6 种有序三路 | 1、2、3、6 | 1、2、4、8 | 4 + 24 | 1,920 | 53,760 |

## 实验与安全边界

每次发射一个 TG，wave32，固定分配 160 VGPR 和 8 KiB LDS。每个时窗循环使用选定的算术序列，共 12 条算术指令。普通 VALU、TRANS、矩阵分别用 v_add_f32、v_exp_f32、v_wmma_f32_16x16x16_f16。全部使用不变的输入，矩阵的 C 固定为零。每条指令写独立结果。每种序列再分无 DS 和每条算术后跟一条 ds_load_b32 两组。DS 读取当前线程已初始化的私有 LDS 字，地址固定，每次写入各自的 VGPR。两组都在计时前完成 LDS 初始化。

每隔 g 条算术指令在该条算术后、可选 DS 前插入一个对照点，最后一条算术后不插，共 12/g − 1 个点。D0 与 D1 分别执行 depctr_va_vdst(0) 与 depctr_va_vdst(1)，none 直接省略，nop 保持等宽并执行 s_nop 0。所有组都在末尾执行 s_waitcnt 0 和 D0，尾部开销计入时窗。nop 本身也需要发射，none 改变代码长度，两者合看有助于区分等待效果与指令开销。

程序在 Mode 2 下重复访问同一段代码三次，每次先污染结果寄存器、排空 VA 并同步 TG，仅保留第三次的两次 HW_REG_SHADER_CYCLES 读数。CPU 复核链接后的指令、描述符、回跳目标、起点对齐和时钟字段，验证所有目的互斥且不覆盖输入。D0、D1、nop 只有对照点的编码不同。相同序列与 DS 设置的不同间隔下，none 机器码完全相同，用作 A/A 对照。

主机逐 lane 检查输入、调用标识、线程号、结果、前后 Mode 和同 wave 时钟一致性。Python 复查每个 wave 首 lane 和样本顺序。HIP 事件只用于约束计时范围，要求正值且向上取整后小于 250 µs。20 位时钟按模相减，需为正且小于半周期，并在 4 GHz 保守上界内。任何异常导致整次失败，不剔除慢样本。发生外部干扰时保留失败目录并在新目录独立重测。

## 读数

manifest.json 记录编译状态、源码与产物哈希及分组。各 wave 数目录保存 probe.s、probe.co、反汇编、元数据、order 和真机原始 ticks。仅完成全部真机校验后才写出 report.json 和 contrasts.tsv。确认 report.json 的 status 为 measured。

四个对照相邻启动，每四轮平衡位置和组内有序前驱。每次取各 wave 自身时长的最大值，不用跨 wave 的起止时钟相减。TSV 的 D0、D1、none、nop 是整个时窗的中位周期。D0-D1/cut 是同轮差值除以内部对照点数后再取中位数，正值表示 D1 节省周期。D1-none/cut 表示保留 D1 相对完全省略的代价。另有 D1-nop/cut、nop-none/cut。每点均值只描述这段序列，不能外推为常量。

abs_AA_p90 是同轮两份 none 的绝对差值第 90 百分位，单位为整个时窗的周期。用它作为噪声带半宽。若整窗 D0 减 D1 的第 10 百分位超过正边界，且两种先后顺序的中位数都为正，标记 d1_faster。反向同理为 d1_slower。第 10 至 90 百分位全部落入噪声带为 inside_aa，其他情况为 unresolved。后两类都不足以证明等价。report.json 另含每四轮块均值分布、正负次数、按顺序拆分的中位数和各对照点前的指令类别。建议独立复测后再判断方向，不能将一次分组结果当作显著性检验。
