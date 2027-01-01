# 双时钟依赖链工作点探针

本实验观察 gfx1100 上指令依赖链在不同工作点的时间和周期。它只输出测量数据，不根据应用配置选参，不对未测的时钟或缓存状态外推。无需特权，不写频率、功率或风扇控制。

## 采集与复验

在 gfx1100 下，先运行 CPU 检查。独占设备后才能显式采集，两次采集使用全新目录。

```bash
python3 -B -m pytest -q hw_prob/gpu_sim_prob/test_operating_point.py
d=$(mktemp -d)
python3 -B -m hw_prob.gpu_sim_prob operating_point --gpu --out "$d/first"
python3 -B -m hw_prob.gpu_sim_prob operating_point --gpu --out "$d/second"
```

输出的 operating_point.json 包含 40 行，每行 8 个窗口。原始 windows.txt 逐派发保存主观测波的两个时间差。manifest.json 固定代码和 JSON 摘要。CPU 侧调用 `hw_prob.gpu_sim_prob.operating_point.validate(data)` 验证探针源码、时钟尺度、覆盖集合、预热、包络和所有统计量。validate 不证明生成环境可信，独立复验还须核对 manifest 和原始窗口。

## 两种时钟与边界

依据《RDNA3 Instruction Set Architecture》§3.4、§5.3 表 16。先将调度切换到 Mode 2 并读回，再按以下次序测量。每段结束后恢复原调度。

1. 取 REALTIME，使用 `s_sendmsg_rtn_b64` 消息 0x83，等待 LGKMcnt 清零。
2. 取 20 位 SHADER_CYCLES，只在同一波内取差。
3. 执行 32 次展开的依赖链循环，按指令等待对应计数器，最后排空向量目标写入。
4. 先取 SHADER_CYCLES，再取 REALTIME 并等待返回。

每个采集进程用两次独立派发的 REALTIME 差和主机单调时钟的包围区间交叉核验 HIP 报告的 WallClockRate。区间至少 90 ms，边界不确定度低于 0.5%，允许主机校时造成 0.1% 的漂移。拒绝时钟源尺度不一致的结果。每个窗口的 ns = ticks × 10⁶ / ref_khz。假设 GFXCLK 始终低于 4 GHz，要求外层时长小于 250 µs 且内层周期不超过该时长可容纳的周期，防止 20 位周期差混入整圈回绕。

每个窗口以 1000 × cycles / ns 估计有效 MHz。REALTIME 的区间略宽，短窗口对外层读数开销更敏感。结果不能当作瞬时 PLL 读数。每行的 sclk、ns 和 gfx_mhz 分别取中位数。stable 要求频率极差不超过中位数的 5% 且前后半段频率中位数相差不超过整体中位数的 2%。不删慢样本。这里的 stable 仅针对该行八个窗口的有效频率，不证明 MCLK、FCLK、缓存、温度、请求服务或不同负载均稳定。单个样本发生时钟包络错误时整批拒绝。

## 实验矩阵和解释限制

- 每 TG 一波，派发 1 或 64 个 TG。固定记录第 0 个 TG 的第 0 个 lane。所有 TG 和 lane 都检查最终值、模式及时间戳次序。派发数并不证明同时驻留的波数。
- VALU 为链式 v_add_nc_u32，4096 和 8192 次。LDS 以连续 32 个 dword 各自指回自身，每次 ds_load_b32 等到可用，512 和 1024 次。全局链用随机单环，每行 128 字节，每个 lane 读取对应的下一个 4 字节偏移，每次 global_load_b32 后等待 VMcnt 清零，64 和 128 次。
- 全局 working_set_bytes 为环地址空间大小，分别为 8 KiB、1 MiB、256 MiB。每波独立触及 min(环大小, 128 × operations) 字节，各波及后续派发顺序推进起点，小环允许重叠和绕回。另有窗口外的起点索引读取。不同长度可能有不同的二次访问比例，不能无条件作差以求裸延迟。大环没有证明每次请求都进 DRAM。
- 每种组合先让主机等待 200 ms，再测 initial。随后使用同类短链连续提交至少 100 ms，每 32 次派发同步，记录实际派发数和主机用时，再测 loaded。每阶段按 ABBA 顺序交错长短链四轮。两个阶段只能描述不同条件，不假定存在锁频或特定功耗状态。主机用时不参与计分。
- 结果包含依赖、固定展开度的循环控制、显式等待及计时边界。两档长度支持比较，但需要检查命中状态、稳定性和单窗口误差。不能把依赖链均值直接作为端口吞吐、并发排队深度或所有访问的固定时延。

## 2026-12-21 两次独立采集

RX 7900 XTX、ROCm 7.2、设备 0，未申请改频。归档中包含[第一批](baseline/operating_point/first/operating_point.json)和[第二批](baseline/operating_point/second/operating_point.json)的窗口、原始输出与采集清单。两次检测到的 REFCLK 均为 100 MHz，主机包络分别为 100.806～100.876 ms 和 100.423～100.486 ms，对应 REFCLK 时间 100.845 ms 和 100.459 ms。每批 320 个派发窗口完整重放。20 个 initial 组合中仅 5 和 4 个通过有效频率稳定性判断，两批 20 个 loaded 组合则全部通过。

下表列出每波、单 TG、长链的单次操作周期中位数，含等待与循环开销。initial 含不稳定窗口，只用来展示方向。

| 依赖链 | 第一批 initial | 第一批 loaded | 第二批 initial | 第二批 loaded |
|---|---:|---:|---:|---:|
| VALU | 5.00 | 5.00 | 5.00 | 5.00 |
| LDS | 33.17 | 33.17 | 33.17 | 33.17 |
| global 8 KiB | 150.44 | 148.31 | 151.60 | 149.46 |
| global 1 MiB | 403.60 | 796.21 | 404.51 | 794.58 |
| global 256 MiB | 422.45 | 830.79 | 420.87 | 839.79 |

第一批 global 256 MiB 长链约从 782 MHz 变为 3195 MHz，周期数增加接近一倍，物理时间却下降。这不支持所有依赖链都固定周期或都固定纳秒的假设。时钟、工作集、地址顺序和并发均可能参与，实验没有独立控制内存时钟，不能据此认定单一因果关系。此批作为已观察样本，不能用作未来调参的盲验。
