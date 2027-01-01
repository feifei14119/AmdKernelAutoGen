# AmdKernelAutoGen

端到端自动生成并调优 GPU Kernel，覆盖设计搜索、HIP 与汇编生成、正确性验证和性能测试。目前在 AMD Radeon RX 7900 XTX（RDNA 3，gfx1100）上开发和验证，未来将适配更多硬件。

## LLM GEMM 性能对比

从 [134 个 GEMM 问题](gfx1100/mlop/gemm/llm_study/performance.csv) 中按自研 Kernel 的整核 TFLOPS 选取前五。图中为 24 轮整核耗时中位数，越短越好。每组独立缩放，跨组请比较数值。

![RX 7900 XTX 上吞吐量前五的 GEMM 整核耗时对比](docs/gemm-top5.svg)

rocBLAS 通过 hipBLAS 调用（原始记录为 hipblas_us）。llama.cpp 使用 GGML HIP，计入必要的数据转换。[测试说明](gfx1100/mlop/gemm/llm_study/RESULTS.md)
