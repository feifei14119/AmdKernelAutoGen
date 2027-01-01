# 固定 MNK 的整核搜索

在 `gfx1100/kernel_gen/gemm` 目录执行。输入为 Online 生成并通过 HIP、结构化 ASM 和 Flat ASM 验证的 baseline。要求固定问题、`--objective kernel`、原生整 tile、FP16/BF16 输入、FP32 输出、紧凑 RCR/RRR 和冻结的 N16 全宽写回。基线仍用原有 workflow 生成，稳态 Peek Perf 继续使用原入口。

```bash
python3 -B -m S5_isaOpt.fixed --gpu --baseline "$baseline" --out "$run"
python3 -B ../../mlop/gemm/llm_study/rematch.py "$run" --llama --out "$panel"
```

默认先取 6 个周期排程种子，再用一代 8 个 ISA 提案、256 次快速筛选探索。等价二进制去重。用 `--generations`、`--variants`、`--fast` 改预算。周期引擎的 cycles 字段在此为整核图周期微秒乘标称 MHz，只用于同形状排序，不能用来计算 WMMA 利用率。搜索确认面板默认 12 轮，可用 `--confirm` 修改。每个设计用独立确认面板复测原版与入围者。跨设计重新同场测量，再搜索写回调度并核对主循环机器码前缀。写回替代版需在两次交换顺序的配对复测中都领先。所有比较以未插桩整核图周期的中位数为准，外部库只在选出最终版本后参测。

`rematch.py` 单独复测默认 24 轮。可用 `--previous "$previous_run"` 同场加入旧版本。仅在兼容 GGML 的 RCR 问题上加 `--llama`。每个计时面板保存 samples.csv 和 summary.json，核对实际 ring、预热次数、程序哈希和 GPU 型号。AUTO 调频存在漂移，跨面板时间不能直接归因于某项优化。计时器的轮转、验证规则及 GGML 口径见各面板元数据。报告核心利用率时另用独立的 core_check.py 测量。
