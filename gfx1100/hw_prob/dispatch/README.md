# gfx1100 外部模块派发参考

在 gfx1100、wave32、48 WGP 的设备上执行 `python3 -B probe.py`，输出结构化 JSON。默认使用可见设备 0，沿用 ROCM_PATH 和 HIP_VISIBLE_DEVICES，设置 HSA_USE_SVM=0。编译器和 CO 在临时目录运行。该 ABI 的算子侧历史导入示例见 [hardware.py](../../kernel_gen/gemm/S1_design/hardware.py) 的 dispatch 子命令。

[bench.hip](bench.hip) 用 hipModuleLoadData 加载独立编译的空核，使用三个指针、六个 unsigned 的九参 ABI。每个点在默认流以 HIP event 测量连续发射的平均时间，先预热 16 批再计 96 批。[probe.py](probe.py) 启动 9 个独立进程，保留每次的中位数和代码摘要。记录的是空核批量吞吐折算的 µs/发射，包含运行时和主机供给的影响。它无法测出真实 GEMM 的首填、缓存、写回或单次端到端延迟。

|TG 数|线程/TG|每批发射数|本次 9 个进程的中位数 μs|
|---:|---:|---:|---:|
|1|32|128|2.72645|
|1|32|256|2.60699|
|48|128|256|2.46723|

Design 选单 wave、256 发射作为默认参考，另外两个点用于检查批次与网格敏感性。48 TG 对照并没有表现出更大的派发时间。各进程之间有波动，不能从不同工作点的中位数推断 TG 数目的因果作用。原 [ASM host](../../kernel_gen/gemm/S3_asm/bench.cpp) 的 --dispatch-probe 通过 hipGetFuncBySymbol 获取空核，预热一批，计 9 批，每批 128 次；本次 9 次独立复测的中位数为 4.47913 μs。两种测量的模块加载和预热等条件同时变化，保留旧值仅作历史对照。

原始数据在 [RX 7900 XTX 快照](../gpu_sim_prob/calibration/rx7900xtx.json) 的 captures.dispatch。更换 CPU、驱动、发射方式或批量后需要重新核对。只将参考与设备下界取最大，禁止当成每个整核都要额外相加的固定时间。
