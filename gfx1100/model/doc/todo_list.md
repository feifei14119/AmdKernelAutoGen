# 模型推理待办

## Attention

- [x] 接入两个模型的 BF16 自研 QKᵀ 和 PV GEMM，按 GQA 分组索引 KV，跨全部有效 KV 列执行一次稳定 Softmax。
- [ ] 实现融合 Prefill Attention。研究因果分块、Online Softmax、WMMA 片段衔接及 KV 复用，避免将完整分数矩阵写回显存。
- [ ] 实现专用 Decode Attention。验证 GQA 组内共享读取、并行归约、Split-KV 以及基于局部最大值和指数和的正确合并。
- [ ] 扩展多块 Prefill 和动态上下文。验证非整块尾部、缓存容量边界和连续请求隔离。
- [ ] 保留当前 GEMM 分解实现作为对照。使用 CPU Golden 检查逐层误差和多步生成，记录首次发生 token 分歧的位置及候选分差。
- [ ] 按 gfx1100 测量协议分别比较 Prefill 和 Decode，区分首次捕获、稳态执行和整模型耗时。

在 engine 目录执行 `./run.sh verify_attention.py` 检查单层 GQA，执行 `./run.sh verify.py` 检查模型 logits。启动网页后执行 `./run.sh compare.py` 对比完整样例序列，该脚本会切换服务当前加载的模型。
