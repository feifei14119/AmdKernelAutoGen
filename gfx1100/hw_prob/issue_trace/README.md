> **已停用 · 2026-12-17**　保留目录及历史材料。禁止按旧说明运行、导入或维护本项目。新增实测统一使用 [gpu_sim_prob](../gpu_sim_prob/README.md)。

以下为历史记录，原执行指令已失效。

# gfx1100 指令发射探针

在 RX 7900 XTX、ROCm 7.2 上运行。需要 hipcc、rocprofv3 和 ATT 解码库。默认使用 HIP 设备 0。以下命令在本目录执行。

```bash
# 单次诊断，--waves 可选 1、2、4、6、8、12、16，默认 4
work=$(mktemp -d)
python3 -B probe.py --waves 6 --out "$work/single" > "$work/single.json"

# 全量独立采集、补测和过滤，可保留每次的汇编、计数器、ATT 及解码 JSON
python3 -B calibrate.py --out "$work/raw" > "$work/filtered.json"

# 更新 GEMM 快照时直接运行这一条，内部自动执行全量标定
(cd ../../kernel_gen/gemm/S1_design && python3 -B hardware.py issue_trace)

# 离线测试
python3 -B -m unittest test_calibrate
(cd ../../kernel_gen/gemm/S1_design && ./test/run.sh -k IssueTraceTests)
```

`--out` 需要新目录，省略时自动清理原始采集。快照中的 `captures.issue_trace.samples` 保留原 4 wave/TG 的字段。其余档位位于 `samples.other_waves["1"|"2"|"6"|"8"|"12"|"16"]`。每档的 `rows`、`quality` 和 `conflict_ratios` 分别记录选中的实测序列、过滤过程和对照倍率。键名中的宽度按字节计，例如 `read12` 为 `ds_load_b96`。混合序列 `read10_write16` 的 10 是前置读条数，读写均为 b128。

## 采集与校验

- 每次启动 48 个 TG，每 TG 使用 64 KiB LDS 和指定数量的 wave32。第二次 dispatch 开 ATT。每条测试序列独立循环 5 次，跳过首轮以预热指令缓存。连续读使用不同目标 VGPR，写使用固定数据源，写在读之前初始化。b96 按 16 B 对齐，实际搬运 12 B。连续访问在 64 KiB 内轮换完整面板，保证不同 lane 的地址不重叠。
- 1、2、6 wave/TG 选 CU 0、SIMD 1，其余选 CU 1、SIMD 0。每个 SE 检查 `slots = ceil(waves_per_tg / 4)` 条 wave 轨迹。校验 6 个 SE、计时标记、指令类型、顺序、数量和时间戳。每组共 `24 × slots` 条有效轨迹。
- `issue_offsets` 取每条 wave 中 `time + stall` 相对首条的偏移，按位置取中位数。多 wave 共享 SIMD 时，连续 LDS 序列还将同一 SE、同一轮的绝对时间合并排序，得到 `simd_offsets`。`wait_offset` 为末尾 `s_waitcnt lgkmcnt(0)` 的偏移，这条等待不能判断 WMMA 完成。
- `shader_ticks` 为最后一轮 `48 × waves_per_tg` 个 wave 的 20 位 `HW_REG_SHADER_CYCLES` 差值中位数。`tg_max_ticks` 先取各 TG 内最大差值，再取 48 个 TG 的中位数。两者都包含计时和等待开销。用 `(ticks[N] − ticks[16]) / (N − 16)` 求持续周期。WMMA、v_mov、FMA 和连续 b32 取 N=64，其他纯 LDS 取 N=32。
- 每档独立运行至少 3 次，最多 9 次。解码失败、时钟对照异常、WMMA 长短差分不一致或 4 wave 连续 LDS 的 ATT 尾部与计数器差分明显不符时，整次作废。`v_mov_b32` 的 ATT 尾部须为 1 拍，多 slot 时 TG 差分允许调度开销。
- 对同档、同操作的各长度、计数器差分、尾部间隔和相同位置的偏移做跨次比较。偏差超过 `max(绝对容差, 10% × 中位数, 3 × 1.4826 × MAD)` 时剔除该次的整组操作。绝对容差为差分及尾部 0.5 拍，普通标量 4 拍，逐条偏移取 8 拍与两倍尾部间隔的较大值。差分 MAD 超过 0.5 拍且超过中位数的 10% 时继续补测。
- 每种操作至少保留 3 次且须占有效采集的多数。按归一化总偏差最小选择一次完整序列，保留同次的长短差分和背压形状。不同操作可选自不同轮次。`quality.failed` 记录整次失败，`quality.series[op]` 记录选中轮次、有效数与剔除原因。无法复现时采集失败，已有快照保持不变。

## 冲突对照

每档都对 b32、b64、b96、b128 的读、写进行固定面板对照。每 wave 独占 4096 B。下表中 `l` 为 lane，`s` 为步长 4、8、16、16 B，地址相对 wave 私有区起点。倍率为实验组与 control 组的 `tg_max_ticks` 差分之比。

| 后缀 | lane 地址 | 变化 |
| --- | --- | --- |
| control | `l × s` | 连续对照，地址寄存器 v7 |
| bank | `l × 128` | 不同地址映射到相同起始 bank，避免同址广播 |
| segment | `l × 128 + (l × s) % 128` | 保持每个 lane 的 bank 索引，将地址分散到 32 个不同的 128 B 段 |
| vgpr | `l × s` | 地址寄存器由 v7 改为 v4，数据寄存器序列保持不变 |

segment 在这里按 32 个 DWORD bank 的 128 B 周期定义。只凭时间差无法确认芯片内部是否有独立的 segment 冲突机制。LDS 的 VGPR 试验只改变相对寄存器位置，尤其 b128 数据覆盖全部四个 bank。另用三源 `v_fma_f32` 直接测试 VGPR 读端口，轮换八组三源，`fma_spread` 取寄存器 `a,a+1,a+2`，`fma_same_bank` 取 `a,a+4,a+8`。VGPR bank 按编号模 4 计算，见 [GFX11 手册](../../manual/GFX11_Shader_Programming.pdf) §4.7、§5.4.2。对照结果供诊断，不能直接作为通用 GEMM 冲突倍数。

## 2026-12-14 RX 7900 XTX 实测

下表为每个 wave 各增加一条指令的摊销周期（sclk），每格按读 / 写排列。最多 4 wave 时沿用 `shader_ticks`，多 slot 时使用 `tg_max_ticks` 估计整组耗时。数据来自[硬件快照](../../kernel_gen/gemm/S1_design/hw_profile/rx7900xtx.json)。

| wave/TG | b32 | b64 | b96 | b128 | FP16 WMMA |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1.25 / 2 | 2 / 3 | 4 / 5 | 6 / 5 | 34 |
| 2 | 2 / 4 | 4.03 / 6 | 8 / 10 | 12 / 10 | 34 |
| 4 | 4 / 4 | 8 / 8 | 16.03 / 16 | 16.03 / 16 | 34 |
| 6 | 6.04 / 8.13 | 12.06 / 14 | 24 / 26 | 28 / 26 | 69.21 |
| 8 | 8 / 8.10 | 15.94 / 16 | 32 / 32 | 32 / 32 | 69.23 |
| 12 | 12 / 12.04 | 24 / 24 | 48 / 48 | 48 / 48 | 104.21 |
| 16 | 16 / 16.08 | 32 / 32 | 64 / 64 | 64 / 64 | 137.15 |

4 wave 下，bank 组的 b32、b64、b96 和 b128 读写约为对照的 32、16、8 和 8 倍。segment 和 LDS 地址 VGPR 变化都在约 3.2% 以内。三源 FMA 同 bank 约为分散组的 3.48 倍。

## GEMM 如何使用

- WMMA 使用四套轮换的累加器。4 wave 下三种 WMMA 的 ATT 尾部均为 17 拍，shader 长短序列差分均为 34 拍。将前者保留为疑似系统误差的观测，持续成本采用 shader 差分。多 slot 下直接使用整组差分，避免重复乘以 slots。
- LDS 单条服务期使用 TG 差分除以 slots。对第 i 条请求，允许提前量为 `max(0, i × 单条服务期 − 相对发射偏移[i])`。已有独立流带宽的 b32 和 b128 还受带宽上限约束。b64 和 b96 用此次实测持续周期，完成延迟另取单 wave 每条后立即等待的 `*_wait` 差分，读写分别为 34 / 36 和 37 / 39 拍。
- b128 先读后写在单 slot 时使用 0、4、8、12、16 条前置读的曲线，按写指令序号插值。4 wave 留出验证中，10 读 + 2 写的末条偏移实测和预测均为 11 拍，10 读 + 10 写实测 51 拍、预测 58 拍。多 slot 可以交错读写，目前只使用纯读和纯写曲线。
