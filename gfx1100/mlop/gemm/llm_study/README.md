# 小模型单卡推理的 GEMM 清单

[去重问题表](problems.csv) 可供逐题搜索， [逐算子表](inventory.csv) 可反查每种形状在哪个模型、阶段和层中使用。目标为一张 RX 7900 XTX，单个请求，不做张量并行。清单按模型配置和开源实现推导，未下载模型权重，也未声称已跑完整模型。这里覆盖两个基础模型的稠密、非量化前向，不含训练、LoRA、MoE、量化分块或任意 GGUF 组合。Meta Llama 3.2 属于受许可条款限制的开放权重模型。

## 来源和边界

| 模型 | H 隐藏宽 | F 中间宽 | Q 头 | KV 头 | D 头宽 | 层数 | V 词表 | 上下文上限 | BF16 参数个数 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen2.5-0.5B | 896 | 4864 | 14 | 2 | 64 | 24 | 151936 | 32768 | 494032768 |
| Llama-3.2-1B | 2048 | 8192 | 32 | 8 | 64 | 16 | 128256 | 131072 | 1235814400 |

- Qwen 使用[官方配置](https://huggingface.co/Qwen/Qwen2.5-0.5B/blob/060db6499f32faf8b98477b0a26969ef7d8b9987/config.json)与[同版本权重元数据](https://huggingface.co/api/models/Qwen/Qwen2.5-0.5B/revision/060db6499f32faf8b98477b0a26969ef7d8b9987)。
- Llama 的官方原始配置需要授权。形状采用 Meta 维护的 [torchtune v0.6.1 构建器](https://github.com/pytorch/torchtune/blob/v0.6.1/torchtune/models/llama3_2/_model_builders.py#L19-L44)，上下文与 GQA 核对 [Meta 模型卡](https://github.com/meta-llama/llama-models/blob/main/models/llama3_2/MODEL_CARD.md)，精度与参数个数来自[官方权重元数据](https://huggingface.co/api/models/meta-llama/Llama-3.2-1B/revision/4e20de362430cd3b72f300e6b0f18e50e7166e08)。
- 两者均共享词嵌入和输出头权重。脚本按全部投影、偏置、RMSNorm 和共享词表重算参数量，与权重元数据逐一核对。仅 BF16 权重约占 0.92 和 2.30 GiB。运行时还需要 KV cache、激活、工作区和框架开销。
- 默认算子图取自 Transformers v4.49.0 的 [Qwen2](https://github.com/huggingface/transformers/blob/v4.49.0/src/transformers/models/qwen2/modeling_qwen2.py) 与 [Llama](https://github.com/huggingface/transformers/blob/v4.49.0/src/transformers/models/llama/modeling_llama.py)，选择 eager attention、动态 KV、无 dropout、默认全量 logits。原生使用 BF16 权重及激活。另列全模型转换至 FP16 的前向情形。
- 合并投影参考 vLLM v0.8.5 的 [Qwen2](https://github.com/vllm-project/vllm/blob/v0.8.5/vllm/model_executor/models/qwen2.py#L74-L149) 与 [Llama](https://github.com/vllm-project/vllm/blob/v0.8.5/vllm/model_executor/models/llama.py#L70-L155)。只描述合并后的逻辑尺寸。实际算子可被专用 kernel 吸收。

## 如何读表

固定两种独立请求。预填充 `prefill` 从空 cache 输入 128 个 token。单步解码 `decode` 输入 1 个 token，已有 127 个 token，加上当前 token 后可见 KV 长度为 128。因此 decode 并非顺接这个 prefill 的下一步。若需要顺接，请设 `--decode-kv 129`。M=1 的线性层通常会分派为 GEMV，仍记录其精确形状。

下表令 B 为 batch，T 为本次每条请求的 token 数，S 为包含本轮输入的可见 KV 长度，U = KV 头数 × D。线性层按 B×T 展平，注意力按单个 query 头列出。公式适用于未分片且各序列等长的逻辑矩阵。默认 CSV 只实例化 B=1。

| 算子 | M | N | K | 布局 | 图中次数 |
|---|---:|---:|---:|---|---|
| q_proj、o_proj | B×T | H | H | RCR | 每层各 1 次 |
| k_proj、v_proj | B×T | U | H | RCR | 每层各 1 次 |
| qk，Q 乘 K 的转置 | T | S | D | RCR | 每层 1 次，每次 B×Q 头数个矩阵 |
| pv，softmax 后的权重乘 V | T | D | S | RRR | 每层 1 次，每次 B×Q 头数个矩阵 |
| gate_proj、up_proj | B×T | F | H | RCR | 每层各 1 次 |
| down_proj | B×T | H | F | RCR | 每层 1 次 |
| lm_head | B×T | V | H | RCR | 模型末尾 1 次 |
| rope_freq | D/2 | T | 1 | RRR | 每组 position IDs 1 次，所有层共享 |
| qkv_proj | B×T | H+2U | H | RCR | 可替代三个独立投影 |
| gate_up_proj | B×T | 2F | H | RCR | 可替代 gate 与 up |
| lm_head_last | B | V | H | RCR | 可替代全量 logits，T=1 时已包含 |

- 布局按仓库 `A[M,K] × B[K,N] → C[M,N]` 顺序标记，R 行主、C 列主。线性层按行主存储权重 W[N,K]，逻辑 B 为其转置，故为 RCR。ld 都按元素计，包括实际行距。偏置由 `bias` 标出，Qwen 的 Q/K/V 使用偏置。单独计时普通 GEMM 时须说明是否含偏置。
- eager 中 Q 先从 [B,T,Q头,D] 转为 [B,Q头,T,D] 视图。预填充的单头 Q 行距为 H，两头起点间隔 D。T=1 时行距不参与寻址，取 D。K、V 经 `repeat_kv` 展开，单头紧凑，头间隔为 S×D；QK 的 B 取 K 转置。QK 输出及 PV 左操作数的头间隔为 T×S，PV 输出在后续转置前的头间隔为 T×D。对 T=128 与 T=1 均用 PyTorch 2.5.1 CPU 版的 meta 张量核对 stride。其他实现的 cache 可能分页、转置或有 padding。将 strided Q 复制成紧凑 Q 时，需另列打包时间和变更后的 lda。
- `calls` 表示该逻辑节点在一次前向的层调用数，`batch_count` 表示每次的矩阵个数。GQA 的 K/V 按组共享，Qwen 每组 7 个 Q 头，Llama 每组 4 个。测单矩阵耗时不能直接充当 batched GEMM 或 FlashAttention 的整核耗时。softmax 在 FP32 计算后转回 query 精度。RoPE 的 FP32 外积对应 eager 的 `inv_freq @ position_ids`，列出转置前形状。嵌入查表、RMSNorm、旋转和逐元素激活均无额外稠密 GEMM。
- [llama.cpp 的图实现](https://github.com/ggml-org/llama.cpp/blob/4a1463166047b40dcb533ef91d66d15a485e9f75/src/llama-graph.cpp#L2171-L2217) 可根据权重采用合并 QKV。该版本的 [Qwen2](https://github.com/ggml-org/llama.cpp/blob/4a1463166047b40dcb533ef91d66d15a485e9f75/src/models/qwen2.cpp#L83-L136) 和 [Llama](https://github.com/ggml-org/llama.cpp/blob/4a1463166047b40dcb533ef91d66d15a485e9f75/src/models/llama.cpp#L140-L184) 可在最后一层注意力后抽取输出行。若只保留最后一个 token，最后一层 MLP 也变为 M=1，形状已在 decode 中。实际 kernel 路径、C 类型和计时请按运行时核实，不能将 hipBLAS 等价调用、eager 或真实 GGUF 推理混为一谈。

## 数据类型和去重

`mode` 区分四种 16 位输入实验和共享的 FP32 外积。表中 `accumulator` 为统一比较要求。原生框架的内部分段归约精度需由其后端验证，不能仅从权重类型推断。

| mode | A/B | 累加要求 | C | purpose |
|---|---|---|---|---|
| native_bf16 | BF16 | FP32 | BF16 | forward |
| cast_fp16 | FP16 | FP32 | FP16 | forward |
| bf16_fp32 | BF16 | FP32 | FP32 | comparison |
| fp16_fp32 | FP16 | FP32 | FP32 | comparison |
| eager_rope | FP32 | FP32 | FP32 | forward |

[仓库 S0 语义](../../../kernel_gen/gemm/S0_algorithm/gemm.py) 规定 C 与累加器同类型。FP32 C 的单矩阵对照要单列，不可冒充 BF16 或 FP16 输出的模型前向。若增加回转或打包，需另报其耗时。模型参数、场景、调用次数和 bias 用于追踪出处，单矩阵对照键为 M、N、K、输入类型、布局、三个 ld、累加和输出类型。按此键合并后 `origins` 以竖线隔开各 `模型@阶段@算子@需求`。一个键只要有必需来源即记为 required。optional 为可替代方案，不能与被替代项重复计算。required 指形状在相应模式的基准图内出现，不表示所有模式共同执行。

默认表含 204 行映射，合并后 134 个单矩阵规格。每个 16 位输入模式各 25 个必需和 8 个可选规格，另有 2 个 FP32 外积。这是静态清单，不代表已经计时或后端已经支持。

## 复现

在本目录使用 Python 3，无需下载权重或使用 GPU。默认从快照常数离线生成。第二条命令把另一组上下文写到独立目录。

```bash
python3 -B inventory.py
python3 -B inventory.py --prefill 512 --decode-kv 513 --out /tmp/llm-512
```

## 固定尺寸调度安全性

本研究的 [dense](../../../kernel_gen/gemm/S3_asm/dense.py) 和 [decode](../../../kernel_gen/gemm/S3_asm/decode.py) 对全部形状使用显式 `s_setreg_imm32_b32 hwreg(26, 0, 2), 0`，启用完整硬件依赖检查。HIP 仍由编译器调度。Peek 保持 Mode 2。旧 Mode 2 数据只作历史记录，不把旧 CO 带入新对照。复测时重新生成同一工作负载的全部候选。

在 BF16 RCR 128×128256×2048 上，四组原始候选均在预热中被地址保护拦截。诊断版使用独立 B128 失败标记，在 C 写入前捕获 lane 1 的地址基址为 1，异常 lane 掩码为 `0xfffefffe`，失败路径读取 `hwreg(26, 0, 2)` 得到 0。入口明确写入 2，内核无其他模式写入。另一次捕获记录到入口 TRAPSTS 低 16 位为 0，失败时为 `0x8000`。这与上下文切换时寄存器保存或恢复异常相符，尚无驱动跟踪证明具体故障指令。参见 [GFX11 编程指南](../../../manual/GFX11_Shader_Programming.pdf) §3.4.8、§6.9 和 [Linux KFD 保存路径](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/amd/amdkfd/cwsr_trap_handler_gfx10.asm) 的 `L_SAVE_VGPR_W32_LOOP`。[两组诊断对照](fixed_mode_diagnostic.json)均逐字节检查 .text 仅入口模式位不同，Mode 0 各通过 8 个候选 × 8 轮。测试未改系统设置，有限轮次无法保证永不再现。

[固定调度审计](../../../kernel_gen/gemm/S3_asm/fixed_mode.py) 保留软件 DEPCTR 排空和覆盖循环回边的冲突检查，核验实际链接入口编码 `B980081A 00000000` 和唯一模式设置。结构化与 Flat 的 CO 摘要必须相同，设计回执记录 `sched_mode`，S6 在加载前再次核对入口、描述符与保护参数。保留 B128 矩阵传输、独立 SRD 范围和 TRAPSTS 检查。任何新的保护失败仍按原隔离流程处理，不允许清除标记后继续计时。

## 复现固定问题扩展路径

在 `gfx1100/kernel_gen/gemm` 目录执行 `python3 -B ../../mlop/gemm/llm_study/serial.py --help` 查看选项。默认仅列队列，`--cpu-only --problem ID` 生成并审计 HIP、结构化及展开汇编。运行前设置 `PYTHONPATH=.:S1_design:../..`，并按 S6 说明构建外部库。显式 `--run` 会占用 GPU，并按阶段提交和推送到本研究分支。每个问题默认 4 个设计，可用 `--count` 扩展。常规固定路径和此前不同版本的结果按对应阶段提交保留，当前扩展路径不会复现历史二进制。

筛选阶段对全部候选做独立数值验证和 8 轮实测，排除 HIP 参考后对汇编前四名重新测 24 轮，再将赢家与可用外部实现同场测 24 轮。采用各自整核中位时间。耗时超过最快可用外部实现的 1.10 倍就停止自动队列，进入分析。10% 是本研究对“逼近”的操作定义。每个问题保留历史面板，表格取最新完整面板，不跨轮挑最快值。诊断性静态指令计数和独立 Coreloop 测试均不计入整核排名。

### Mode 2 故障的离线复核

[故障索引](fixed_mode_diagnostic.json)包含两组各八个候选的 Mode 0 和 Mode 2 摘要。故障二进制不随仓库分发，禁止重新派发。以下结论来自对原始 32 个 CO 的离线审计。没有原件时只能核对记录，重新生成的代码不能冒充现场。

1. 按 `pairs[].arms` 的 SHA-256 匹配原件。对每个 CO 用 `llvm-objdump -d` 解码，从实际符号入口到 s_endpgm，用 `asm_opt.depctr.linked_source` 核对入口模式和机器码分支目标，按对比较指令。每对只有入口模式不同。用 `S3_asm.address_guard.audit_raw` 检查 B128 操作码、SRD 绑定、字节数与越界状态读取。
2. 以 `asm_opt.frontend._expand_program` 解析链接后指令，按 `asm_opt.analysis.cfg` 构图。两个模式都运行 `asm_opt.depctr._analyse(program, None)`。按实际物理 VGPR 范围，复查 VALU 结果给访存的 RAW、同目标 WAW 及访存覆盖尚未退役的 VALU 输入 WAR。保留循环回边与所有错误分支。VM、LGKM 等待不清除 VA 义务。
3. 独立枚举状态 `(PC, VM返回队列, SMEM未完成目标集合, VS源集合)`，初始均空。逐后继传播，重复状态停止扩展。这批代码只有同类 B128 缓冲区读返回，按发射顺序入队，vmcnt(n) 只保留末 n 项，lgkmcnt(0) 清空标量加载目标。任何指令读写仍在队列中的返回寄存器都报告冲突。登记写请求读取的 VGPR，vscnt(0) 清空集合。登记 VS 排空前的源寄存器改写，退出时三类集合都应为空。该顺序假设不适用于混合返回域。
4. 取两次实际报错的 arm 4 和 arm 1。从反汇编中的工作组坐标除法到 v9 最终左移，逐条按无符号 32 位算术解释，高位乘用 64 位中间值。遍历第一组 8016 个工作组各 32 线程、第二组 2004 个工作组各 64 线程。用每个写回分量的立即数重建 v13。分别核对 v7 为行号、v16 为行号乘 4096、v9 为两倍的行主序元素偏移。两组各 2,052,096 个 B128 写地址都满足对齐和槽内范围。

原件未发现漏等的 VA、VM 或标量载入依赖。每核有 7 或 15 次写出后在 VS 排空前复用 v13。GFX11 Shader Programming Guide §3.4.8 和 §4.3.6 说明 Mode 2 只关闭 VA_VDST 自动检查，VM_VSRC 仍由硬件保护。v9 从地址初始化到故障记录之间没有再次定义。现场的 lane 1 读回 v9 为 1，与应满足的 16 字节对齐矛盾，第二组还读回 SCHED_MODE 为 0。单凭 v13 的复用不能解释这些现象。

[独立硬件限界探针](../../../hw_prob/gpu_sim_prob/README.md#mode-2-地址与-wave-状态诊断)在 RX 7900 XTX 上对比立即改写地址和显式等待 VM_VSRC(0)，各 8192 次派发，两个模式各占一半，未发现写出错位。另做返回寄存器重用与完整 VA 排空对照也未复现故障。采样期间未取得能关联到 wave 的抢占或上下文恢复事件，驱动原因仍未确诊。保留固定问题的 Mode 0 和原有错误处理。
