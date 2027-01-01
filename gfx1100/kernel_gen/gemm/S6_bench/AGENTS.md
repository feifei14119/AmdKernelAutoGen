# S6 整核对比

每个对比对象使用独立目录。PyTorch 计时、结果校验及单元测试直接放在 `pytorch/` 下，不另建 test 子目录。数学参考实现沿用 S0，原始数据统一保存在阶段 out 中。

S5 交付核验后按[配对命令](../S7_report/README.md#pytorch-整核对照)调用 `python3 -B -m S6_bench.pytorch.measure_pair`。使用 S0 原生 PyTorch 与同批无插桩最终 ASM，保持 MNK、逻辑布局、精度、轮换、AUTO 短预热和 HIP Graph 计时口径一致。先核验数值，保留全部交错样本，禁止参与搜索或改写冻结证据。

记录位于 `S6_bench/out/<batch>/pytorch-pair.json`，不入库。已有同批有效记录时直接运行 `python3 -B workflow.py online report`，不要重复测量。缺测或不匹配时 S7 的 bench 页注明原因。只比较整核时间和有效带宽。

## 外部 GEMM 对照

S5 交付核验后，除 PyTorch 配对外，检查同批 `external.json`。缺测且满足 [外部 benchmark](external/README.md) 的固定形状、布局、精度、启动和轮换约束时，在 GEMM 根目录运行 `bash S6_bench/external/run.sh`，确认三方数值校验和 36 条样本，再运行 `python3 -B workflow.py online report`。保留原始 CSV。有效记录可复用。缺测或不兼容时单列原因，不影响 PyTorch。llama.cpp 和 Ollama 共用的 hipBLAS 调用只计一项，rocWMMA 是自编示例核，不能宣传为模型或框架实测。

固定模型问题按 [LLM 流程](../../../mlop/gemm/AGENTS.md)执行，外部基线见 [external](external/README.md)。
