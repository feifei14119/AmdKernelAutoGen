# RX 7900 XTX 整核对比

从仓库根目录运行 `bash gfx1100/kernel_gen/gemm/S6_bench/external/run.sh`。需要 ROCm 7.2、gfx1100 为默认设备、AUTO 电源模式、已初始化子模块和本机 S5 交付目录。重跑更新本批次的 external.csv 和供 S7 核验的 external.json。仅支持未预排布、48 TG、128 线程、M/N 为 32 倍数且 K 为 16 倍数的最终 ASM。MNK 与轮换、预热次数取自当前交付及 S6 计时协议。下表是初次实验存档，最新结果见 S7 的 03 bench。

批次 1798623909539783474，M/N/K = 1152/512/320，RCR，FP16 输入和 FP32 累加、输出。每组轮换 191 套地址，输入值相同。每轮休眠 5 ms，设备内复制刷新输入，预热一张图，HIP Event 测下一张图并除以 191。12 轮循环改变顺序。计时排除复制、建图及校验。首尾槽全矩阵对照 CPU 结果，最大绝对误差 1.91e-6，阈值 0.001。

| CSV arm | 实现 | 中位数 μs | TFLOP/s |
|---|---|---:|---:|
|0|S5 recommended.s|8.641|43.68|
|1|hipBLAS GemmEx|31.414|12.02|
|2|rocWMMA 16×16×16，每 block 4 wave|7.158|52.73|

arm 1 复现 llama.cpp b13844 和 Ollama 21bd9615 固定的 llama.cpp b13665 的 ggml/src/ggml-cuda/mm.cu 单批次 T/N GemmEx 调用。用行主序转置等价式，库参数 N,M,K。精度按本实验指定，未执行框架调度、类型转换或模型。arm 2 使用独立 rocWMMA 97562d33 头文件编写，非官方调优结果。以上结果只适用于此形状和计时环境。

## 指定形状的独立整核计时

`fixed.py` 与上面的 S7 归档入口独立。以下命令在 GEMM 根目录运行。先从已验证的 HIP 或 ASM 取得无插桩代码对象、符号和正确的启动参数。普通候选遵守 S3 的九参数 ABI，按顺序传入 A、B、C 指针和 32 位整数 M、N、K、lda、ldb、ldc。网格与工作组都是一维，动态 LDS 为零。预排布输入、额外工作区和分批接口尚不支持。

```bash
python3 -B -m S6_bench.external.fixed --build-only
python3 -B -m S6_bench.external.fixed \
    --mnk "$M" "$N" "$K" --layout rcr --dtype fp16 --output fp32 \
    --ld "$K" "$K" "$N" --rounds 12 --out "$NEW_DIR" \
    --candidate baseline "$BASE_CO" "$BASE_SYMBOL" "$BASE_GRID" "$BASE_THREADS" \
    --candidate optimized "$CO" "$SYMBOL" "$GRID" "$THREADS"
```

- 支持 RCR、RRR，ld 以元素计。省略 `--ld` 时使用紧凑布局。支持同类型 FP16、BF16 或 FP32 输入，FP32 累加，输出为 FP32 或输入精度。M=1 可测。数据不包括偏置、softmax、其他模型计算和调用框架的主机时间。
- `--candidate` 可重复。独立复测须将所有待比较实现放入同一次调用。用 `--ours-only` 仅跑候选以缩短搜索时间。只测外部库时省略所有候选。搜索阶段记录应与最终独立确认分开保存。不要使用旧输出目录判断一次失败调用是否成功。
- 默认 `hipblas` 臂使用 GemmEx，按行列布局设置 T/N 或 N/N。该项只测库调用。默认 `rocwmma` 臂使用独立的四 wave 示例核，每 wave 计算一个 16×16 输出块，边缘以共享内存补零并屏蔽越界写。gfx1100 没有 FP32 输入的 WMMA，故 FP32 输入时不计此臂。
- 可执行文件以编译选项、源代码摘要、依赖版本等为键缓存在 `S6_bench/out/fixed-build`。使用 `--build-dir` 可切换缓存。所有尺寸都用同一二进制文件。升级 ROCm 或修改子模块工作区后使用新缓存目录。

### 实际 llama.cpp GGML HIP 算子

```bash
bash S6_bench/external/build_ggml.sh
python3 -B -m S6_bench.external.fixed --build-only --llama
python3 -B -m S6_bench.external.fixed \
    --mnk "$M" "$N" "$K" --layout rcr --dtype bf16 --output bf16 \
    --candidate asm "$CO" "$SYMBOL" "$GRID" "$THREADS" \
    --llama --rounds 12 --out "$NEW_DIR"
```

`--llama` 另加一个独立的 `llama.cpp` 臂。它链接子模块构建的 `libggml-hip` 与 `libggml-base`，调用 `ggml_mul_mat` 和 `ggml_backend_graph_compute_async`，通过后端实际使用的 HIP 流捕获与其他臂相同的轮换图。为避免重复捕获，构建时关闭 GGML 内部 HIP Graph。要求 RCR、16 位输入和紧凑 C。显式请求 `GGML_PREC_F32`，框架自行选择路径并可能把输入提升到 FP32，低精度输出额外调用 `ggml_cast`。所有转换的设备时间计入本臂。该项代表一次指定精度的 GGML 算子图，不代表默认模型精度策略、端到端推理或量化 GGUF。复测时保持子模块与库来自同一提交，清除 GGML 后端的强制类型环境变量。

### 校验与轮换

每次运行检查 gfx1100 和开始、结束时的 AUTO 策略。所有臂使用同一套输入和输出物理地址。输入是固定种子的 1/8 倍数，绝对值不超过 1。单独的 GPU 标量参考在计时前按 S0 的 K 归约顺序求值，K 不超过 262144 时每次部分和均可用 FP32 精确表示。每臂先用 NaN 毒化输出，执行整张图，对首尾槽逐元素检查，要求 C 的行尾填充仍为 NaN。与 S3 一致，按参考值 x 计算 `tol = 2e-5 * max(1, abs(x))`。FP32 结果同时要求误差不超过 tol 且舍入到最近 1/64 后等于 x。低精度结果须落在把 x±tol 的端点各自舍入至目标精度后得到的闭区间。全部结果必须有限。

默认目标是两次读取同一地址间，经过的逻辑 A/B 有效字节超过 192 MiB，即本卡两倍 MALL。填充和 C 不计入。为控制小矩阵的图节点数，`--ring-cap` 默认 1024。当 `exceeds_twice_mall=false` 时，`reuse` 标为可能有缓存复用，不应声称冷缓存。即使达到目标也不保证排除所有缓存命中。各臂每次休眠 5 ms 后刷新输入，预热整图累计至少 128 次乘法，HIP Event 只测随后的一张图，除以槽数得到一次整核耗时。每轮将臂的顺序循环移动一位。

`samples.csv` 保留 round、arm、us。用 `summary.json` 的 index 将数值 arm 映射为名称。`arms[name]` 含每轮 samples_us、中位数 median_us、tflops、检查元素数 checked、最大绝对误差 max_abs 和按 max(1,abs(x)) 缩放的 max_scaled。报告同时保留矩阵元数据、二进制摘要和地址轮换量。可用 `python3 -B -m pytest -q S6_bench/external/test_fixed.py` 运行 CPU 参数与记录测试。

每个轮换槽独立保留九参数及参数指针数组，原始图和可执行图都保留到测量结束。刷新输入后同步，每次预热整图后同步，保证同一时间最多有一张图在执行。所有这些同步均在起始计时事件之前。新报告的 `graph_execution` 字段标记该口径，旧报告未采用逐图同步，复测时应将候选放入同一新面板。

若计时子进程失败，`failure.json` 保存臂顺序、候选摘要及标准错误，未通过的计时不会发布。HIP 检查失败时，诊断包含阶段、臂、轮次、预热图序号以及已分配的 A/B/C 地址与槽跨度。槽号为 -1 表示操作覆盖整张图或无法定位具体槽。使用新目录重测，保留失败证据。


### 固定问题的地址检查

新生成的 dense 和 decode 汇编采用 `__b128_guard_v1` 符号后缀。前九个参数不变，第十个参数是独立的 16 字节设备错误槽指针，偏移 48 字节。计时器核对显式符号、参数名、类型、偏移、实际描述符与元数据中的参数大小、Wave32 和 VGPR 分配。独立 HIP 参考、旧 CO 和 Peek Perf 保持九参数。使用清单里每个候选的 `candidate` 数组，不能将新版汇编直接交给只传九个参数的旧计时器。

固定问题的汇编将 A、B、C 和错误槽分别绑定到四个独立的原始缓冲区资源。资源基址始终指向当前轮换槽的起点，NUM_RECORDS 采用该槽的物理字节数，包含真实 LD，单槽须小于 4 GiB。对照 RDNA3 ISA §9.4.1 表 46、§9.6 表 47 和 ROCm Composable Kernel 的 gfx11 定义，采用零 stride、禁用 swizzle、控制字 `0x31004000`。OOB_SELECT=3 会从字节上限扣除标量偏移，再检查向量偏移与指令立即数。所有向量数据读取和写回用 `buffer_load_b128`、`buffer_store_b128`，只有 FP32 外积中物理上仅 4 字节的单元素输入使用 `s_buffer_load_b32`。

软件检查循环不变的输入 VGPR 偏移及动态生成的地址是否在范围内并满足 16 字节对齐。硬件在每条向量访存上按 DWORD 检查，越界分量读零或丢弃写入。写回排空后读取 `TRAPSTS.BUFFER_OOB` 粘滞位。硬件或软件检测到异常时，整个 wave 排空访存并向错误槽写入非零 B128。该路径只用于没有工作组屏障的汇编。每个轮换槽单独保存标志，启动后不再清零。含受保护候选的面板在所有臂的首次直发、校验图、每张预热图及每张计时图完成后统一检查标志，检查在计时事件之外。非零标志会终止面板并写出失败记录。独立 HIP 参考仍采用编译器生成的全宽全局访存。旧版软件检查与新版硬件限界使用相同的标志 ABI，归档中可通过 ISA 的 `buffer_load_b128` 与 `buffer_store_b128` 区分。
