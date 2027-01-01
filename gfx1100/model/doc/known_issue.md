# 模型推理已知问题

## Attention 尚未完成专用融合实现

Qwen2.5-0.5B 和 Llama-3.2-1B 的 GPU 路径已经使用归档 BF16 汇编计算 QKᵀ 和 PV。当前版本是分解式 GQA，具备因果掩码、跨块 Softmax 和 KV 缓存。高性能融合 Prefill Attention 和 Decode Attention 仍待实现。

- 每个 Query Head 的每个 128-token KV 块分别提交 QKᵀ 和 PV。组内共享 KV 地址，但重复读取数据。HIP Graph 仍包含大量独立节点。
- 分数和概率需要在显存中落地。两次 GEMM 使用 BF16 输入、FP32 输出。Softmax 概率在 PV 前舍入至 BF16，PV 分块结果以 FP32 合并，可能改变接近并列的 token 排序。CPU Golden 是 FP32 对照。
- 仅支持 batch 1、Head Dim 64、输入最多 128 tokens（含模板）、输出最多 384 tokens。KV 缓存容量为 512。尾块在 Softmax 时屏蔽无效列，仍执行完整块的矩阵乘法。
- 首次进入新的 KV 块数时捕获对应 Decode Graph。尚未测量实际耗时占比或证明分解式实现带来加速。

相关实现见 [调度](../engine/gpu.py) 和 [HIP 算子](../engine/ops.h)。后续任务见 [todo_list.md](todo_list.md)。

## 生成精度回归记录

Qwen 输入 `The capital of France is` 时，BF16 输出的 LM Head 曾在第 3 个生成位置将 1084 和 576 同时舍入到 16.875，GPU 按较小 ID 选择 576。CPU FP32 分别为 16.9647 和 16.8346。两个模型现使用归档的 BF16 输入、FP32 输出 LM Head，保留 GPU Argmax 和严格逐 token 检查。两个提示词的网页回归均通过，其他输入仍可能因数值精度而分歧。
