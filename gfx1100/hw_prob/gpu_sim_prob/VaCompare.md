# Mode 2 显式 VA_VDST 阈值边界

这个可选探针用私有 LDS 数据采样，寻找 VA_VDST ≤ d 在 gfx1100 wave32 上的反例。沿用 retirement.hip 的数据可见性观察方法、witness.hip 的主机执行框架、witness.py 的链接审计和 drain.py 的三个普通算术代表。没有读取算子或历史样本，不参与排程、等待合法性认证或性能打分。

## 运行

在 gfx1100 目录执行。需要 Python 3.11 及以上、PyYAML、ROCm LLVM、hipcc。默认只在 CPU 上构建，生成的主机程序也禁用设备执行。带 --gpu 的命令须独占 gfx1100 并逐条执行，自动申请同用户探针锁。每次运行都用新目录。

```sh
d=$(mktemp -d)
python3 -B -m pytest -q hw_prob/gpu_sim_prob/test_{va_compare,va_cost,witness,war_order}.py
python3 -B -m hw_prob.gpu_sim_prob.va_compare --full --out "$d/cpu"
python3 -B -m hw_prob.gpu_sim_prob.va_compare --gpu --samples 2 --out "$d/smoke"
python3 -B -m hw_prob.gpu_sim_prob.va_compare --gpu --full --out "$d/full"
python3 -B -m hw_prob.gpu_sim_prob.va_compare --gpu --full --waves 4 --out "$d/four"
```

快速组 n 取 1、2、3、14、15。完整组 n 遍历 1～15。每组都测 D0～D14、真正省略、等宽 s_nop 0、提前采旧值，共 18 个程序。默认单 TG 单 wave，可选 4 wave。每组相邻发射，每两轮使用洗牌与镜像逆序。--samples 为 2 到 18 的偶数，缺省 6。快速组 2 轮共 540 次启动，1 wave 原始数据约 17 MiB。完整组 6 轮共 4,860 次启动，1 wave 约 152 MiB，4 wave 约 608 MiB。总量受控，实际耗时受设备和存储影响。

## 如何观察

1. 每个入口首条设置 Mode 2。VGPR 目的先写入 0xffffffff。每 lane 固定占用 64 字节 LDS，地址由已排空的线程号计算，初始化为独立的轮次和线程标签。最多 128 个 lane，固定 8 KiB，不越界。屏障前完成全部初始化。只有私有 LDS 的写入载荷可能故意读取未完成的结果，没有任何地址、索引或控制流依赖这种数据。
2. 从确认排空的状态发射 n 条彼此独立且同型的 VALU。三种代表依次使用 v_add_f32 算 1+1、v_exp_f32 算 2 的零次幂、v_wmma_f32_16x16x16_f16 算全 1 输入加独立零矩阵。每条结果占有独立的 1 或 8 个 VGPR，不读取之前的结果。每条按一条 VALU 计数，WMMA 的八个目的字只取首字做早期采样，最终核验全部八个字。
3. Dd 紧跟这段算术，随后从最新结果开始采样。普通和 TRANS 每次用 DS 捕获至多 4 个相邻结果，矩阵每次用 ds_store_2addr_b32 捕获两个独立结果，末尾按需采单字。采样后才执行共同的 D0 和 LGKM 清空，再回读 LDS。未插入计时指令，避免干扰临界观察位置。old 组在算术前采样并完整等待，要求全部旧值。D0 组要求全部新值。none 与 nop 分开反映省略和保持指令长度的情况。D15 对 VA 不等待，不能用作 ≤15 的对照。
4. 每次核验每个 lane 的所有最终结果、输入、线程号、前后完整 EXEC 与 Mode 2、未写区域和实际程序身份。S_GETPC_B64 位于采样排空之后，记录下一 PC 的低 32 位，要求相对链接时 PC 的重定位差值在整次运行中一致。预先检查链接后的元数据、描述符、逐指令反汇编和每个模式入口。D0 与 D1～D14、nop 或省略逐机器字对照，仅允许指定位置替换或删去一条。old 单独检查顺序。每个程序启动前主机重置输出。
5. 同一 wave 内，任一 lane 采到某条指令的旧字即按该动态指令计一次。只对这一 wave 的不同指令计数，记为 m。该 wave 内每条指令写唯一目的，之后再无其他写者。在 VA 报告写回后结果可被 LDS 使用这一手册前提下，晚于显式等待仍看到旧值的指令，在放行时不可能已完成。因此 m 是放行时在途数量的下界。它不依赖同型 FIFO，不合并不同 wave、不同轮次或不同入口的旧值。DS 能在读取载荷时看到后来才完成的写入，所以 m 可明显小于真实在途数量。n 只是自排空以来的发射数，是在途数上界。

## 判读与限制

- manifest.json 的 prepared 只说明构建完成。code/ 下包含 probe.s、probe.co、isa、notes、symbols、rodata、witness.inc、输入、主机及真机原始 output.bin。raw 按 orders 中的轮次、符号编号、线程顺序排列。每 lane 256 个小端 DWORD，0 起为 n 个采样，16 起为全部最终值，136～145 为输入四字、两次 EXEC、两次 Mode、线程号、下一 PC 低字，空余均为 0xa5a5a5a5。readbacks.json 保存每次发射每个 wave 的旧值位图，最低位为最新一条指令。
- 真机结束后读 report.json。invalid 或缺失报告时不能下结论。包括 D0 出现旧值、old 未全部读旧、出现第三种值或最终状态错误，都须先查原始读回与审计。D1～D14 下任一 wave 的 m > d 会标为 counterexample 并非零退出。优先独立复测，排查出错原因，不能直接定位为比较器电路故障。no_counterexample_observed 仅表示所测条件未发现矛盾。
- results 按类型、n、阈值分组。relation 比较 d 和 n。d<n 时可能有等待，d=n 应允许刚好 n 个未完成，d>n 时上界本就满足。by_rep 是每轮 wave 内计数的最大值。peak 为这些值的最大值。at_limit 列出达到 m=d 的轮次，exceeds 列出 m>d 的轮次。d>n 时不可能达到 m=d，不能拿它确认比较器精度。
- adjacent_observed 汇总在至少一组看到 Dd 达到 m=d、同组 D(d−1) 始终小于 d 且 Dd 无越界的正阈值。这是能区分相邻阈值的观察，不能证明每个组都能区分。omission_sensitive 汇总至少一组真省略出现 m>d 而 Dd 未越界的阈值。对照同组 omitted_over、nop_over、next_over，分别看真省略、等宽 NOP、下一阈值的越界轮次。D14 无下一有效阈值。单次出现需在独立新目录复现，不能把 lane 当作独立试验。
- adjacent_unresolved 和 omission_unresolved 是没有获得对应区分能力的阈值。尤其高阈值可能受内部 FIFO、发射背压、自然写回和 DS 取数延迟限制。即便 n=15，无法凭发射量证明有 15 条同时未完成。主动 old 控制只证明读出旧载荷的通道有效。若省略等待也观察不到旧值，不能将其解释为等待可删。此面板不检验源何时收集，不提供 WAR 放宽、读写顺序、混合管线或真实代码上的正确性许可。
