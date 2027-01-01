# gfx1100 整模型速度对照

[实测表](RESULTS.md) 中的引擎名称链接到逐轮 JSON。自研引擎来自相邻的 engine。外部引擎固定为以下两个子模块。

- [ROCm/llama.cpp](https://github.com/ROCm/llama.cpp/tree/08a2e3608f85e1d87bd690ea83f8ead3ae49ac85) 是 AMD ROCm 组织维护的分支。[HIP 构建文档](llama.cpp/docs/build.md) 说明了 gfx1100 目标。用本仓库的 C++ 适配器直接调用 libllama，所有可卸载层均请求 GPU 卸载。模型由同一份权重转换为 BF16 GGUF，保留转换器默认的一维 FP32 参数。KV 类型和 FlashAttention 由 llama.cpp 默认设置决定。ROCm 7.2 编译两个 F16 FlashAttention 模板时报告寄存器类别错误，build-hip.sh 对 ncols1 为 32、64 且 ncols2 为 1 的两个文件使用 -O0，其余为 Release。该兼容处理可能影响性能。
- [Hugging Face Transformers v5.6.2](https://github.com/huggingface/transformers/tree/v5.6.2) 使用官方 [Qwen2](transformers/src/transformers/models/qwen2/modeling_qwen2.py) 和 [Llama](transformers/src/transformers/models/llama/modeling_llama.py) 实现。直接导入子模块源码，使用 [AMD ROCm 7.2 的 PyTorch wheel](https://repo.radeon.com/rocm/manylinux/rocm-rel-7.2/)，BF16 权重、SDPA、动态 KV 缓存和 eager 执行。

## 在本机复现

从此目录运行，确保当前用户有 GPU 访问权限并且没有其他推理任务。prepare.sh 使用 uv、Python 3.12、GNU Make、CMake 和 /opt/rocm，默认使用本机 ff-model-play 的 Python 环境转换权重和启动自研引擎，可用 PYTHON 覆盖。需要 ~/models 下的 Qwen2.5-0.5B 和 Llama-3.2-1B-Instruct。首次准备会下载依赖并生成数 GB 本地文件。

```bash
./prepare.sh
./run.sh
```

## 测量边界

单卡 RX 7900 XTX，AUTO 自动调频，频率波动可能改变接近的排序。每个引擎单独启动进程，先完成两个模型的自研和 llama.cpp，再执行两个模型的 Transformers。准备输入前等待 5 ms，预热 8 个完整请求，每个请求为 1 次预填充和 16 次解码，共 136 次模型派发。随后连续执行 24 次独立请求，不复用前一个请求的有效 KV。记录主机墙钟时间，统计中位数与四分位数。固定顺序，未做显著性检验。

输入是重复的英文句子截取的 128 个 token，三条路径使用同一模型的同一组 ID，不额外添加聊天模板。每次取最大 logits 对应的 token，首 token 由预填充产生，后续 16 步的可见 KV 长度为 129–144。使用短固定负载方便复验，不能外推到长上下文或批量服务。

计时包含输入提交、选词、同步与最终 token 回收，排除加载、编译、分词、文本解码和网络。自研按当前生产路径计算全部 128 行 LM Head，仅回读状态和最终序列，解码使用 HIP Graph。Transformers 只计算最后一行 logits，GPU argmax 后读取 token。llama.cpp 使用最后一行 logits，CPU 取最大值。首 token 指已选出首个 token 的同步点，自研引擎此时 token 仍在显存。比较的是实际执行路径，包括框架开销，不能推断单个 GEMM 的相对速度。
