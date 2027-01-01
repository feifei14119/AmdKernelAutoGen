# gfx1100 WMMA 与 LDS 读取混排的发射和等待

GEMM optL2 在 4-buffer kernel 中遇到一段可独立排程的 12 条 LDS 读和 9 条 FP16 WMMA。旧版队列实验主要标定 WMMA 与 `v_add_f32`。这次固定寄存器、地址、入口对齐和线程数，只改变 D 与 M 的相对位置，观察前端发射和等待后的可见时间。

- [探针与离线查询](../selfstudy/wmma_lds.py)
- [实测汇总](../selfstudy/results/wmma_lds.json)，格式 `wmma-lds/1`
- [原始发射记录](../selfstudy/results/wmma_lds.raw.json.gz)，含每次采集的 manifest、代码对象与汇编哈希、指令、地址、波形文件名和逐迭代时间戳。原始 rocprof 目录在临时工作区，离线复算只依赖压缩记录。

## 控制条件

D 为 `ds_load_b128`（汇编器别名 `ds_read_b128`），顺序写 v80 到 v127。M 为 `v_wmma_f32_16x16x16_f16`，依次读取 v128 到 v151 的三个 A 块和 v152 到 v175 的三个 B 块，按 A 外层、B 内层累加到 v176 到 v247 的九个独立块。本轮 D 与 M 无寄存器依赖，下一轮复用九个累加器。循环外初始化 LDS、源操作数和累加器。D 的结果无需消费，显式全排空用于观察等待。

地址复现 4-buffer 的下一个 TileK 槽位。两个半 wave 重复访问相同的 16 个 lane 地址。wave 是工作组内编号，A 取 `w = wave >> 1`，B 取 `w = wave & 1`。对每个操作数，片号 h 依次为 0、1，片对编号 p 从 0 到 2，地址以字节计。

```text
12288 + (B ? 6144 : 0) + 1536*h + 256*p
      + 16 * (((lane & 15) + 48*w) ^ (2*h))
```

每个工作组使用 64 KiB LDS，wave32，32 或 128 个线程。每个用例循环前有 `s_barrier`，循环内没有工作组同步。入口对齐 64 字节。工作组线程数不能代表同时活跃的 wave 数。本次 RX 7900 XTX、ROCm 7.2.0、每批 1024 个工作组，取第 4 次 launch，CU 1、SIMD 0，使用现有 `capture.run` 选择一条解码最完整的 wave。

每个线程数采集四次，按正、反、正、反次序排列用例。每次 19 个窗口。每个窗口循环 16 轮，去掉头 2 轮和尾 1 轮，剩余 13 轮必须全部匹配指令序列。总计 8 次采集、38 组实测、1976 个迭代窗口。每组 52 个窗口、48 个相邻轮间隔，同一 launch 内的迭代有相关性。

| 名称 | 排列 |
|---|---|
| empty、matrix、reads | 空等前一条 SALU、仅 9M、仅 12D，用作对照 |
| cluster | 12D 9M |
| split6_k | 6D kM 6D (9-k)M，k 为 1 到 9 |
| split4_k | 4D kM 4D kM 4D (9-2k)M，k 为 1 到 4 |
| split2 | (2D 1M) 重复 6 次，再接 3M |
| alternate | (1D 1M) 重复 9 次，再接 3D |

## 时间定义和实测

时间均为 **ATT ticks**。循环体依次为上述窗口、`s_waitcnt lgkmcnt(0)`、`s_mov_b32 s33, 1` 后继标记、计数和分支。ATT 发射位置采用解码后的 time + stall，等待可能体现在 wait 本身或后继上。每个差值先在同一迭代内相减，再对该次采集取中位数，最后对四次采集的中位数取中位数。报告中 captures 按采集顺序给出四个中位数，min/max 给出全部样本极值。

| 字段 | 含义 |
|---|---|
| issue | 以窗口第一条为零的发射序列，末尾两项为 wait 和标记 |
| ds_gaps、wmma_gaps | 相邻同类指令的发射间隔，含中间其他指令 |
| last_op_to_wait、wait_to_marker | 末条 D/M 到 wait 及 wait 到标记，空等对照以 SALU 作前驱 |
| last_op_to_marker | 跨整个 wait 的发射间隔。两段分别求得的中位数相加不保证等于这项 |
| last_ds_to_marker | 最后一次 DS 发射到标记，包含途中剩余 WMMA 等工作。无 D 时为空 |
| first_to_marker | 窗口首条到标记的间隔 |
| iteration_interval | 连续两轮首条发射间隔，包含循环控制、分支、队列和跨迭代依赖 |

实测轮间隔选摘如下，方括号为 128 线程四次采集的中位数。

| 排列 | 32 线程 | 128 线程 | 128 线程分次结果 |
|---|---:|---:|---|
| 12D 9M | 291 | 350 | [298, 392, 333, 367] |
| 6D 1M 6D 8M | 316 | 445.5 | [445, 446, 411, 462.5] |
| 6D 3M 6D 6M | 315 | 446 | [445, 446, 446, 471] |
| 6D 9M 6D | 372 | 407.25 | [490.5, 402.5, 406, 408.5] |
| (4D 3M) × 3 | 322 | 501.5 | [493, 510, 465, 510] |
| (1D 1M) × 9 后接 3D | 432 | 474.5 | [509.5, 460, 489, 443.5] |

32 线程下空等对照、纯矩阵和纯读对照的末条到标记分别为 4、17、74 ticks。纯读对照中 wait 到标记仅 1 tick，单看这一段会遗漏前面的等待。32 线程的 12D 9M 最后读到标记为 57 ticks，(4D 3M) × 3 只有 34 ticks，后者却有更长的轮间隔。单独缩短 LDS 尾部不足以判断性能。

128 线程下部分用例对排列顺序和批次敏感。各 wave 在循环内可能错相，且每批仅采集选中 wave。保留四次结果供交叉检查。不能从这些间隔直接提取独立 LDS 延迟、WMMA 完成时刻或物理队列容量。该微循环未复现 GEMM 中的 VMEM、LDS 写、控制流、同步、下一轮对 LDS 的消费或整个 kernel 的资源占用。没有修改 queue v3，也没有将局部排序外推为整核性能。

## 查询和复现

在本项目根目录运行。离线操作只需要 Python 标准库。

```bash
python3 -B -m selfstudy.wmma_lds verify
python3 -B -m selfstudy.wmma_lds lookup --threads 128 --order DDDDDDDDDDDDMMMMMMMMM
python3 -B -m pytest -q -p no:cacheprovider tests/test_wmma_lds.py
```

`selfstudy.wmma_lds.lookup(report, order, threads)` 用完整 D/M 字符串和工作组线程数精确查找。调用者还需核对地址、寄存器、同类指令内部顺序和循环环境。比如交换末两条 WMMA 的逐条交替版和本探针只有 D/M 模式相同。未测返回 `None`，CLI 输出 `unmeasured` 且退出码为 1。缺失项不能按零代价处理。

真机复测要使用新的隔离目录。遵循 [AGENTS.md](../AGENTS.md) 的串行 GPU 任务约束。

```bash
(
    tmp=$(mktemp -d) || exit 1
    export SELFSTUDY_RESULTS="$tmp/results" SELFSTUDY_WORK="$tmp/work"
    python3 -B -m selfstudy.wmma_lds dry &&
    python3 -B -m selfstudy.wmma_lds collect &&
    python3 -B -m selfstudy.wmma_lds verify
)
```

`dry` 对两种工作组大小和两种用例次序分别汇编。采集会再次根据反汇编对齐入口，校验 ATT 指令完整性，并在隔离目录中保留各次采集及汇总。已有同名输出时拒绝重测。本探针独立于历史拟合与整套发布流程。
