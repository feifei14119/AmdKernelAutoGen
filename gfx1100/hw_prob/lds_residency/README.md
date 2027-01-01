> **已停用 · 2026-12-17**　保留目录及历史材料。禁止按旧说明运行、导入或维护本项目。新增实测统一使用 [gpu_sim_prob](../gpu_sim_prob/README.md)。

以下为历史记录，原执行指令已失效。

# gfx1100 LDS 驻留探针

在空闲 RX 7900 XTX 上运行 `./run.sh` 查看表格，或运行 `./run.sh --json` 得到结构化样本。指定设备用 `HIP_VISIBLE_DEVICES`。写入 GEMM 快照时从 `gfx1100/kernel_gen/gemm/S1_design` 运行 `python3 -B hardware.py lds_residency`。已有完整快照只更新这一节。独立标定使用 ROCm，Design 离线重放。

## 计数方法

- 编译为 gfx1100、wave32、WGP 模式。读取 HW_ID1 的 SE、SA、WGP 位，排除 CU 位。每个 WGP 有独立的 active、peak、total 原子计数器。每个 TG 的线程 0 在组内屏障后登记，有限等待后退出，最后再次组内同步。不同 TG 之间没有等待依赖。
- 每次发射 1536 TG，重复五次。每轮全部计数归零后重新测量，退出时检查 active 已清空且 total 合计等于 grid。每轮记录 `peak_histograms`，键为各 WGP 观测到的并发 TG 峰值，值为达到该峰值的 WGP 数。这些局部峰值无需同时出现。峰值给出可达到的并发下界，单次低值无法确定容量上限。
- 对 1、4、8、12 wave/TG 扫描动态 LDS。4 wave 再扫分配边界及静态 LDS 对照。用汇编 clobber 提高 VGPR 分配，通过 `hipFuncGetAttributes` 核对资源。记录同核 `hipOccupancyMaxActiveBlocksPerMultiprocessor` 供对照。HIP 设备属性、API 估算和实测计数分别保存。
- 采集端要求每轮覆盖 48 WGP，至少三轮各有 90% 以上 WGP 复现该工作点的最高值。检查工作点、粒度拟合和 VGPR/wave 资源约束。失败时检查设备、干扰负载、编译器寄存器分配与工作点，再单独重测。

## 本次标定

每 WGP 观察到 2 个占 64 KiB 的 TG，或 5 个占 24 KiB 的 TG。后者可区分共享 128 KiB 与两个各自只能装 2 个的 64 KiB 分区。4 wave 的动态 LDS 从 25,600 B 提到 25,604 B 时，峰值从 5 降至 4。21,504 B 与 21,508 B 为 6 与 5，43,008 B 与 43,012 B 为 3 与 2。与全体样本一致的模型为 128 KiB/WGP、1 KiB 向上取整、64 KiB/TG。

|wave/TG|静态 LDS/TG|VGPR|HIP 估计 TG/MP|观测 TG/WGP|
|---:|---:|---:|---:|---:|
|4|12 KiB|248|5|5|
|4|24 KiB|248|2|5|
|4|18 KiB|240|3|6|
|4|48 KiB|248|1|2|

高 VGPR 对照只复现资源占用，不测 GEMM 性能。小 grid 或其他资源限制仍会降低实际并发。
