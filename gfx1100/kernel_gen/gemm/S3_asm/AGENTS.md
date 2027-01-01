# gfx1100 ASM 单基准生成与正确性验证

**Peek Perf 全宽路径**　先读 [转置 WMMA 与交替 TileN](../knowledge/epilogue.md#转置-wmma-与交替-tilen-的-b128-写回) 和 [预取期间清零](../knowledge/prefetch.md#用结果清零覆盖首轮预取)。所有 global_load/store 和 ds_read/write（含 ds_load/store）必须为 B128。优先零交换，确无可行映射才允许有说明的极少量 v_permlane 系列 swap，禁止 ds_permute 和 ds_bpermute。按冻结映射检查结构化源码、展开和反汇编。先发有效预取，再用独立结果清零覆盖等待。检查首次 WMMA、尾部、写回及所有复用点的等待。记录各宽度与交换指令计数。

冻结 `writeback.n_permutation=16` 时，按 b_permute_at 只置换一次。global_copy 在 B 全局搬入时置换，保留原 LDS 写读地址。fragment 和旧版在 B 消费端置换，WMMA 交换输入。compact 输出片段内每 lane 用两次 B128 发布，FP32 起点为 `16*(lane%16)+8*(lane//16)+4*e`，e 取 0、1，回读起点为 `4*(lane+32*band)`。

**第一准则**　按每项设计 DAG 生成一个可验证的功能基准。结构化和 Flat 共享语义与稳定身份，操作组不要求在后续调度时物理连续。插件提供附加证明，asm_opt 负责已有基准上的通用指令搜索。

先读 [gfx1100 GEMM 优化指南](../knowledge/README.md)。核对 lane 映射、地址平移、寄存器生命周期、槽覆盖、计数器与屏障，复查目标 ISA 能力及热段长度。各项策略的启用和证据要求见[根入口](../AGENTS.md#使用知识库重新实现-peek-perf)。

**知识应用检查**　从冻结策略生成实际指令，对照默认路径检查最终 CO 的地址、控制流、取指距离和代码填充，确认启用项未被静默忽略。

**诊断顺序**　优先复用已验证 CO 的 ttrace。区分原始 tick、核验后发射与等待、模型预计服务。未核验的 summary 停顿只作线索。常规定位不插入时钟读取。整核性能结论使用同一未插桩 CO 的独立 bench 与同条件基线。

**[真机时钟策略](../../../AGENTS.md)**　真机性能及模型差异报告记录与 HIP 对照相同的时钟工作点。正确性验证单独判定。

**[gfx1100 调度模式](../../../doc/architecture.md#汇编调度模式与数据依赖)**　除 [LLM 固定尺寸研究](../../../mlop/gemm/llm_study/README.md#固定尺寸调度安全性) 的 dense.py、decode.py 使用 fixed_mode.py 校验的显式 Mode 0 外，生产入口第一条必须是 `s_setreg_imm32_b32 hwreg(26, 0, 2), 2`。完成操作组调度后调用 asm_opt.depctr.protect。按 CFG 固定点核对 VALU 读写与访存之间的 RAW、WAW 和 WAR，特别检查下一轮覆盖 WMMA 源 VGPR。保留普通计数器等待与屏障。结构化、flat、外部 CO 都要核验，HIP 保持默认。

**输出**　正式 Online 的 ASM 工作区位于 `S3_asm/out/<batch>/<symbol>/`，含 `kernels/` 和 `verification/`。每个入队 ID 对应结构化与 Flat 两份已验证源码。按[报告与中间产物](../AGENTS.md#报告与中间产物)检查 `S7_report/out/index.html` 的 result 页，两个链接和完整路径必须指向同一候选的不同表示。Online 基线包根为 `S5_isaOpt/out/online/<batch>/baseline/`，Offline 从独立包根开始。包内计划为 `design/plan.json`。以下约定适用于标准流程，[LLM 固定问题](../../../mlop/gemm/AGENTS.md)另有专用入口。

每个入队设计只生成一个可读的 ASM 基准。结构化源码与 Flat ISA 是同一指令序列的两种表示。S3 不枚举地址排布，不计时选写回方案，不根据真机成绩或历史排布改变生成结果。需要优化写回时，由 S5 在已验证的 Flat 上独立生成、证明和比较。

## C 写回

直接写按每个 lane 的 FP32 输出坐标串行写回，保持半 wave 连续访问。写前核对 Mode 2 的 VALU 地址与累加器就绪。复用行地址寄存器前执行 `s_waitcnt_vscnt null, 0`，最后一行也须在结束前排空写请求。DEPCTR 保护 VALU 依赖，普通 VMcnt 跟踪读取，均不能当作 VS 排空。保存计时器所需的线程 ID。

Product 的[写回生成器](writeback.py)按每个输出行片段的八个 lane 内分量顺序访问。A 或 B 的 wave 配对需要在地址计算中还原原始行或列，检查非零 TG 原点和 LD padding。旧冻结回执中的独立行地址实现仅由[历史兼容模块](legacy_writeback.py)重建，必须有原始策略和准入证据。新计划禁止以旧字段切换基准。

当 Design 冻结 LDS 输出重排时，Product 使用[重排写回生成器](wide_writeback.py)。仅接受完整 FP16 RCR 分块。令 W 为冻结的 `writeback.width_B`（4、8 或 16 字节），J = W/4。C 基址须按 W 字节对齐，ldc 为 J 的倍数。禁止 S3 改写冻结宽度、布局、分组或静默退回直接写。

C 转存的 LDS 容量独立搜索。按每 TG 和每 WGP 的硬件上限及分配粒度枚举到整个 wave 的结果都能容纳。禁止以 A/B 用量、剩余空间、固定 KiB 或保留原驻留数截断。输入释放后复用同一地址区，最终分配按 max(A/B 同时用量, C 暂存用量) 向上对齐。驻留变化只参与资源核算和性能评估。

新计划冻结 B 的 N16 置换位置。经过 LDS 的 B 在 global_copy 置换全局源行，保留高位与原 LDS 坐标，直接读取的 B 在 fragment 置换。预取后清零，在 prologue 末尾执行一次 depctr_va_vdst(0)，放在首次尾跳判断之前，避免 96 条清零等长 VALU 序列令 WAR 证明跨回边失效。检查稳态部分等待能否通过 CFG 和二进制证明。禁止硬编码历史排程。

默认 N16 全 B128 写回在 Design 与 coreloop 一起设计。S1 比较合法容量下的串行对照和单槽、双槽流水，多片段冻结 writeback.pipeline.events。fragments_per_pass 是物理容量，逻辑批量为容量除以槽数。S2 和 S3 按同一事件表实现首填、稳态、短尾和排空，禁止推迟到 ISA 优化。释放输入后每 wave 独占暂存区。每拍开始等待上一拍 LDS 完成，双槽连续发射 W(t)、R(t−1)，再写出 S(t−2)，独立 W/R 之间禁止排空。单槽先 R 再等待并覆盖。核查同槽读后覆盖、回读后写出及 VS 地址复用。下文串行规则仅适用于无流水的归档或单片段。模型预测须与实测区分。

1. 末轮排空 VM、LGKM 和 VALU 依赖后执行 TG 屏障，所有 wave 释放输入 LDS 才能开始重排。以 `wave * wave_stride_B` 为专属起点，按行优先片段号分组，每组至多 `fragments_per_pass` 个 16×16 片段。可以逐片、分批或整个 wave 一次完成，尾组只处理有效片段。输入 LDS 与输出暂存取较大值。
2. 片段在组内的槽起点为 `slot * fragment_stride_B`。未置换时每个 lane 将第 e 个累加分量散写到逻辑元素 `32*e + lane`。整组散写并等待 LGKM 清零后，在逻辑元素 `J*(lane + 32*band)` 连读 J 个 FP32。每带覆盖 2J 行，共 8/J 带。写和读使用相同的坐标变换。compact 行距 64 字节，padded 行距 80 字节，xor 行距 64 字节且奇数行列号异或 8。
3. 整组 LDS 读完成后按逆置换后的片段坐标用匹配的 `global_store_b32/b64/b128` 写回，复用地址前排空 VS。核对[全 lane 地址回放](test/test_wide_writeback.py)，覆盖实际 LDS 字节地址、短尾、非零 TG 原点、C padding、奇偶 wave 配对和不同 wave 数。旧单片段契约保留原始宏边界供归档回放。

若 S1 给出 `inst_prefetch_distance`，无论该距离由自动策略还是显式参数确定，均须在 Mode 2 设置后发出唯一的 `s_set_inst_prefetch_distance`，并核验结构化和 Flat 的最终 CO 入口编码及函数外保护填充。未指定距离时不得自行补设。

## 多路径生成

双侧 LDS 使用原整组 DAG 调度。单侧 LDS 与直读通过 [fragment.py](fragment.py) 读取冻结片段分配，由 [fragment_isa.py](fragment_isa.py) 根据槽位和操作数依赖发出函数组。每个 K16 的预取目标为 t+d−1，轮转周期按所有 d/gcd(d,2)、非零 LDS 与 copy 槽数取最小公倍数。核对实际 VMEM 请求顺序、消费前等待、混合深度的前段与延后 WMMA 覆盖。禁止给零 LDS 路径套用双侧发布或屏障。

## 真机生成与交接

- 一键任务由 `python3 -B workflow.py online fresh --gpu` 或 `python3 -B workflow.py offline fresh --gpu` 自动完成。分步时从 GEMM 根执行 `S3_asm/run.sh --gpu "$plan"`，先验证 HIP，随后生成并分别验证两份 ASM。将打印的 Offline 整包路径传给 `S5_isaOpt/run.sh --offline "$asm_dir"`。独立生成的 .s 不能替代含计划、模型和静态证明的整包。
- 核对每个候选的 `hip/<kernel_symbol>.hip` 与 `asm/kernels/<kernel_symbol>.s`、`asm/kernels/<kernel_symbol>.flat.s`。上级目录是批次内的 `candidates/<symbol>/`。分步包的 kernels/ 汇集两种源码，不生成推荐和回退文件。静态证明、模拟值保存在 kernels/ 外。核对 verification/ 下三份 JSON 和三个 CO。必须全量通过，抽样只作诊断。
- [lower.py](lower.py) 按 [组调度设计](doc/DesignDoc.md) 读取冻结的 Design 依赖和时间窗口，补充物理约束，在合法窗口内优先发出独立读组。共享 step 必须在每次展开时都满足同一排列。保持读组、WMMA 组、等待、屏障、尾部和 K 累加顺序。先验证结构化程序，再逐条核对展开结果。遇到无法证明的变换应报错。

## 写回和整核区间核验

完成 `verify_products.py` 全量正确性校验后，可独立诊断冻结的 `assessment.epilogue_interval` 与 `assessment.kernel_interval`。仅适用计时 worker 支持的完整 FP16 RCR Product（48 TG、无 padding）。在 GEMM 根执行下列命令，批次目录以命令实际输出为准。

```bash
python3 -B S3_asm/verify_intervals.py S3_asm/out/products-XXXX --gpu
python3 -B S3_asm/verify_intervals.py S3_asm/out/products-XXXX/intervals-YYYY --replay
```

默认使用全部已核验候选、三组固定输入、每组 21 次派发。可在真机运行前通过重复 `--symbol ID` 预先限定候选，通过 `--reps N` 指定每组派发数。只用 gfx1100 AUTO 短预热。核对原始与计时 CO 的区间机器指令字节，预留 s38 到 s47 和日志所需的线程编号。插桩改变 PC，不把该结果当作未插桩性能。

- 写回从所有末轮路径汇合且 VM、LGKM、VA 依赖排空后开始，含输出重排前的屏障。整核从 Mode 2 与取指设置后的参数读取开始。两个独立窗口均覆盖最终的 VS 排空，写日志在计时窗外。
- 写回以 TG 内最慢波的耗时中位数对照模型，整核以每次派发最慢波耗时的中位数估计，不跨 wave 做时间戳相减。比较不同工作量时，分别按 MN 和 2MNK 归一化。区间覆盖、排名和误剪风险只用于诊断，缺少证明或工作点不可比不得据此删候选。
- 保留源 products 目录、原始设计计划及全部 intervals 文件。复验不启动 GPU，从逐波 CSV 重算时钟、派发覆盖、工作点、指标和排序，核对摘要与报告。任何窗口不完整时停止，不剔除异常样本后继续发布。

## 真机基准

正式 Online 按 HIP → 结构化 ASM → Flat ASM 依次验证。传统手工流程在 hip_impl 后自动执行 generate。生成物在 verify 之前只算草稿。verify 分别运行两种 ASM，保留 verified.co、verify.json、flat.co 和 flat.json。已有同计划 HIP、结构化 ASM 真机证据时可用 `python3 -B S3_asm/validate.py "$plan" --stage flat` 补验展开版。bench 和 ATT 仅解释差异。

## 每个候选独立实施

1. 使用[项目入口](../AGENTS.md)本次冻结的 gfx1100 wave32 plan v3。对 `validation_order` 中每项检查 `macro-bound-v2`、ID、入口、plan 与语义 SHA-256、对应流水、该行 `problem` 和同 ID HIP 全量校验记录。以通过校验的 HIP 为语义参考，不能按相似几何替换。无合格依据的候选列为未完成。
2. 文件名 `asm/kernels/<kernel_symbol>.s`、全局入口、`.amdhsa_kernel` 和 metadata 的 `.name` 严格一致，`.symbol` 为 `<kernel_symbol>.kd`。保留其余候选。复用 [run.sh](run.sh)、[bench.py](bench.py)、[bench.cpp](bench.cpp) 和[离线差异分析](gap.py)。不得特化 host、覆盖入口或编辑 plan 规避启动检查。
3. 按参考程序落实九参 ABI、地址、精度、各侧路径、预取距离、缓冲寿命、逐输出 K 顺序和同步。核对真实 ISA 的等待对象与发布范围。先建立可验证基线，禁止指令级优化、插入点搜索或基于 ATT 改写当前基线。
4. `launch_contract.shape=full_tiles` 要求按参数支持所有合规整块。M/N/K 各为 BM/BN/BK 的正整数倍。考虑 K=BK、奇偶块、预取未满、多 TG、错位回绕和合法 LD padding，缺失的引用必须裁剪。整块预取可按下节规则安全重读。按元素 LD 和实际访问宽度计算字节地址，防止中间运算溢出。`native_only` 只实现带掩码的原生问题。工具拒绝超出契约的输入。更窄的实现不能按已验收交付。
5. 正式流程由[根入口](../AGENTS.md)串联验证，中断使用相同模式的 resume。以下独立命令仅用于手工任务和诊断，禁止重复调用。单独验证时优先使用 `S3_asm/validate.py` 的 hip、verify、bench、ttrace、report 阶段，见[工作入口](../AGENTS.md)。汇总只使用原生全量验证和同一份 CO。回归单独命名。单项独立运行可参考下文。

## 整块流水的尾轮控制

对这里的 full_tiles 流水，令 T = K / BK，q 为从 0 开始的逻辑块号，left = T − q。主循环只做 T − 1 次推进。最后一块移到 epilogue，T = 1 从装填直接进入末块。禁止把 T 写死成原生问题的块数。

1. **预取到末块后把增量选为零。** 若本步要预取 q + P，当前位置已指向 min(q + P − 1, T − 1) 对应的物理块，则比较 left > P，用 s_cselect_b32 在正常步长和 0 之间选择，再相加并按 T 回绕。按块编号寻址时步长为 1，转换成字节后同时用于 A 和 B。装填阶段第 d 个前瞻用 left > d。stagger 下物理位置为 (start + min(q + P, T − 1)) % T，不能直接钳到物理块 T − 1。
2. **每个逻辑步只做一次循环判断和跳转。** coreloop 内包含全部 T − 1 次推进，包括倒数第二块。每步照常发 VMEM、发布和消费，不再为跳过预取或 LDS 分支。静态展开只保留一份轮转周期，禁止独立 remainder、复制 step 或将余步移入 epilogue。入口检查 left == 1，直接去末块 0 号入口。每个 step 末尾递减 left，在调用后显式比较，不能用 s_sub_u32 的无借位 SCC 判断非零。周期内各步在 left == 1 时直接跳到对应末块入口，最后一步在 left > 1 时回跳，否则顺序落入 0 号入口。保留独立的 wave 分工与越界保护。
   - **从退出位置确定槽位。** 有 LDS 时最后消费的槽为 (T − 1) % lds_slots。逐片深度 d 来自 fragment_depths[操作数][片号]，旧等深结构使用 fragment_sets。末轮第 h 个 K16 读取 ((T − 1) × (BK / 16) + h) % d，禁止使用最大深度代替 d。全直读不计算 LDS 槽。第 i 个静态 step（从 0 起）执行后退出时，用 i + 1 代替 T − 1 计算上述余数。展开周期必须同时覆盖 LDS、copy 和 fragment 轮转。stagger 只改变全局读顺序。BK=32 按槽选择补读入口，共享 WMMA 和写回。BK=16 直接选择已读好的片段组，避免运行时除法。
3. **末块只消费一次。** 在 epilogue 计算前备齐末块片段并等待就绪。BK=32 若仅已读前半块，仍须从正确槽读取后半块。随后只计算有效 sub-K，禁止推进到下一块。额外重读只能使用空闲 copy 槽，额外发布只能使用已释放的 LDS 槽，均不得成为多余的累加。保留跨 wave 屏障，按实际发射数核算等待，写回前排空冗余访问。带掩码、部分块或存在副作用的访问必须单独证明安全。
4. **验证生成物。** 同步修改模板并重新生成 .s。检查反汇编中的稳态分支、末块和等待。真机逐元素检查原生问题及 T 从 1 到覆盖预取距离、全部余数和多次回绕的用例，含多 TG、错位起点与 LD padding。冗余访存和代码体积可能影响性能，功能通过不能证明提速。

## 汇编编码规范

1. **先画寄存器表，再写指令。** 在文件头用 `.set` 定义 ABI、SGPR、VGPR、成组操作数的首寄存器和布局常量。标明寄存器范围、用途与生命周期。函数体用符号寻址。例如 `.set s_batch_a, 22` 给 A 的 64 位批次指针分配 s22–s23，访存指令用 `s[s_batch_a:s_batch_a+1]` 引用该指针对。
2. **下标集中计算。** 在 `get_indices` 中取得并分解 thread、lane、wave、TG 的下标，算出搬运分工与 wave 输出原点。其余函数使用这些具名结果。注明 grid、block、wave 的坐标顺序和单位。
3. **按操作数和方向拆分地址函数。** A、B、C 的全局访问和 LDS 中 A、B 的读、写各有独立的地址函数。记录参数、结果、字节或元素单位，以及由指令立即数编码的静态位移。地址函数只计算地址。
4. **矩阵数据的访存函数定义在“数据读写”段。** 全局读 A/B、LDS 写 A/B、LDS 读 A/B 和全局写 C 各有独立入口，批量搬运也在同段封装。计算地址、发射访问、等待结果三个职责应可分别定位。
5. **在主函数完成入口初始化，再调用流水阶段。** 入口设置 Mode 2 后，主函数直接调用辅助函数 `load_kernargs`，执行 `s_waitcnt lgkmcnt(0)` 等待参数就绪，然后直接调用 `get_indices`。接下来依次调用 `prologue`、`coreloop`、`epilogue`。为 WMMA 发射保留单独函数。在阶段代码中标出预取、发布、消费以及槽位复用的跨轮依赖，解释等待计数和工作组屏障保护哪一批数据。

这里的函数可以写成 LLVM 汇编内联函数（`.macro` / `.endm`），通过宏参数传递操作数，静态展开固定几何的重复指令。接口旁说明输入、输出及复用的临时寄存器。若使用运行时子程序，应声明返回地址寄存器和被调方破坏的寄存器。

修改布局、流水或寄存器分配时，同步更新 kernel descriptor、HSA metadata 和实现报告。

## 汇编源码分段

文件头放 ABI、寄存器分配表与布局常量。随后按下表顺序写五个子函数段和一个独立的主函数入口。每段开头用整行注释标出段名和职责，使读者能按名称找到函数定义。kernel descriptor 和 HSA metadata 跟在入口之后。

| 段名 | 函数归属 |
| --- | --- |
| 辅助函数 | `load_kernargs` 从 kernarg 段读取 ABI 参数到 SGPR，`get_indices` 集中取得 thread、lane、wave 和 TG 下标，`divmod_u32` 等通用运算放在同段。 |
| 地址计算函数 | 计算全局 A/B/C 地址、K 批次偏移、LDS 读写位置和指令立即数位移。共用的地址公式与各操作数专用入口放在一起。 |
| 数据读写 | 全局 A/B 读取、LDS A/B 写入与读取、全局 C 写回分别有独立入口。批量函数 `prefetch`、`publish`、`read_k16`、`store_c_tile` 在同段组合这些操作。 |
| 计算函数 | `compute_k16` 执行 WMMA 累加，`consume` 调用数据读写段的 `read_k16`，按候选的 fragment_sets 轮转片段寄存器。 |
| 循环控制函数 | `prologue` 装填首批，`coreloop` 推进批次并切换槽组，`epilogue` 完成末块并写回结果。`step` 决定何时调用 `prefetch` 和 `publish`。 |
| 主函数 | 导出 kernel 符号，直接调用 `load_kernargs`、等待 SMEM、调用 `get_indices`，随后执行三个流水阶段并以 `s_endpgm` 结束。 |

以上六段适用于所有结构化生成路径。使用上下两行 `// ===` 分隔栏，按职责归类宏，调用顺序由流水决定。相同操作优先使用共享参数化宏，避免每个物理相位为同一条指令另建包装宏。Product 在调用点用 `// @event` 绑定冻结计划的操作，标记必须随调用保留，不能依赖固定行号。

修改分段、寄存器别名或调用层次后，运行 [分段与事件测试](test/test_sections.py)，检查生成文件中的六段和主入口。纯可读性修改需对照修改前的 Flat ASM、展开后的机器指令及事件归属，并分别校验 HIP、结构化 ASM 和 Flat ASM 的数值。

## 传统手工入口的三个独立 host 步骤

在 `gfx1100/kernel_gen/gemm` 目录运行 [run.sh](run.sh)，将尖括号中的内容替换为冻结方案的实际值，设置 `$plan` 为当前冻结计划，`$dir` 为新建的 `S3_asm/out/` 下的诊断工作目录。环境需要 gfx1100 wave32、ROCm 的 `clang`、`ld.lld`、`llvm-objdump`、`hipcc`、`rocprofv3`、AMD COMGR、ATT 解码库及 Python 3，可用 `ROCM_PATH` 覆盖默认路径 `/opt/rocm`。通用 C++ host（[bench.cpp](bench.cpp)）首次编译后缓存在 `S3_asm/out/.build/`，源码、编译器版本或编译选项变化时自动重建。单项命令省略 ID 时取首选；手工默认源码在 `S3_asm/kernels/`。批量工作显式指定 ID，通过 `--source FILE.s` 或 `--code-object FILE.co` 指定输入，并可用 `--mnk M N K`、`--padding PA PB PC` 按候选的 `block_mnk` 和 `layout` 在启动契约允许的范围内回归。

### 步骤 1，功能验证（`verify`）

汇编 `.s` 生成 `.co` 与 `.isa`，通过 `amd_comgr` 核对目标架构、wave32、九参数 GEMM ABI、launch 几何和静态 LDS 字节数，执行一次 kernel 后逐元素校验全部 C 输出和 C padding 哨兵。

```bash
S3_asm/run.sh verify "$plan" \
  --kernel <symbol> \
  --source S3_asm/out/<batch>/<symbol>/kernels/<kernel_symbol>.s \
  --json "$dir"/<symbol>.verify.json
```

验证冻结 plan 的原始问题后，在实现支持的范围内用 `--mnk` 与 `--padding` 补充回归用例，覆盖首批、换槽、复用、末批、不同 TG 以及带 padding 的 C 写回。超大矩阵需抽查时可传 `--check-points N`（默认 `0` 表示逐元素全量校验）。

### 步骤 2，多轮性能测试（`bench`）

独立执行多轮 HIP event 计时（不混入 CPU 校验），输出每轮耗时、中位数、范围、实测算力、逻辑有效带宽、理论峰值占比、HIP 驻留上限以及与冻结模型 `model_us` 的比值。

```bash
S3_asm/run.sh bench "$plan" \
  --kernel <symbol> \
  --code-object S3_asm/out/.build/<kernel_symbol>.co \
  --rounds 51 \
  --json "$dir"/<symbol>.bench.json
```

可用 `--rounds N`（或环境变量 `ROUNDS`）设置轮数，用 `--repeats R` 固定每轮连续发射次数（默认自动按预热耗时选取 1..128），加 `--cache-check` 额外执行 192 MiB 清缓存对照。

### 步骤 3，Dump ttrace（`ttrace`）

独立调用 `rocprofv3 --att` 采集并解码目标 kernel 的 ttrace（ATT）数据，仅执行预热发射与目标采集迭代，不混入 CPU 校验或计时循环。解码完成后输出完整 wave 数、平均 wave 周期、按指令聚合的停顿统计并保存原始 trace、解码 JSON 与 `summary.json`。

```bash
S3_asm/run.sh ttrace "$plan" \
  --kernel <symbol> \
  --code-object S3_asm/out/.build/<kernel_symbol>.co \
  --out-dir "$dir"/ttrace/<symbol> \
  --json "$dir"/<symbol>.ttrace.json
```

可选参数包括 `--target-cu CU`（默认 `1`）、`--simd-select SIMD`（默认 `0`）、`--se-mask MASK`（默认 `0x3f`）、`--warmup N`（默认 `2`）、`--iters I`（默认 `1`）以及环境变量 `AMDGPU_ATT_DECODER_DIR` 覆盖解码库目录。

## 传统手工实现的 Design 与 ASM 差异报告

完整 Online 统一在 Web 报告核对，无需另跑手工阶段。传统入口已执行 report 时直接核对产物。单独生成报告才在 GEMM 目录运行 `python3 -B S3_asm/validate.py "$plan" --stage report`。单候选的等效命令如下，输入为前三步的原生 JSON。

```bash
S3_asm/run.sh report "$plan" --kernel "$id" \
  --verify "$dir/verify.json" --bench "$dir/bench.json" \
  --ttrace "$dir/ttrace.json" --output "$dir/gap"
```

1. 每个候选交付自动生成的 `gap.md`、`gap.json` 和同目录人工核对的 `impl.md`。批量目录默认为 `S3_asm/report/<plan_sha256>/<symbol>/`，整批交付上级的 `comparison.md`。报告拒绝摘要、入口、问题、launch、设备、CO 或 metadata 不一致，以及抽样、覆盖尺寸或不完整 ATT。失败时保留原始证据，报告缺口，不用估算填补实测。
2. 在 `impl.md` 给出源码、ISA、HIP 对照、复现命令、编译器、设备、问题、时钟和缓存假设。确认输出、padding、边界回归和实际循环次数。用 HIP event 的多轮中位数与整核 `model_us` 做差，报告时间比、整核吞吐达成率、范围、轮数、重复数、逻辑带宽和缓存对照。稳态周期和吞吐单列。禁止用单轮吞吐给整核达成率作分母，禁止跨 MNK、布局、LD、类型或设备排名。
3. 对照模型的分工、VGPR 预算、LDS、预计驻留和实际 VGPR、SGPR、LDS、private、spill、HIP active blocks/MP。在 `gap.json` 检查 `reference.lds_residency_control`。仅在 wave 数、静态 LDS、实际 VGPR 三者匹配时引用冻结快照内独立探针的过量 grid 结果，区分 HIP API 估计与每 WGP 观测峰值。核对 MP/WGP 口径、分配粒度和 grid 实际分派，不能仅凭驻留上限差异推断性能损失。若硬件信息不足，明确列出需 hw_prob 核查的参数、单位、工作点及影响。
4. 附 ATT 原始目录、rocprof.log、解码目录、完整 wave 数和采样范围。按 `att.wait_sites` 的目录、位置和相邻 ISA 回查等待，分别说明 kernarg、预取、LDS 发布、片段就绪、槽复用与尾部。相同 opcode 不代表相同依赖。跨 wave 的采样停顿和整核事件时间不可直接相减。缺乏证据的归因标为假设。
5. 区分可证实的实现差异、模型假设和待补测问题。实测超出上界时优先复核数据配对、算量、频率、缓存和模型边。对同分代表解释测量离散度、差异是否可分辨以及待验证项。仅验收参考实现时停在 impl。完整 ASM 任务继续至 asm 检查点，核对同一基准的两份汇编。

## 跨轮发布与输出覆盖

按依赖图确认旧槽的最后消费者、写入完成和发布点。若下一轮片段已可读，且与本轮剩余计算没有寄存器冲突，可在同一基本块比较提前读取与原序。逐条重放正常、尾部和回绕路径，按布局推导输出集合，验证每个 sub-K 对每个输出恰好更新一次。不得依靠后续调度跨越控制流入口或屏障来修复原始基准。

## 性能测试的输入轮换

bench 主样本使用互不重叠的 A/B/C 地址，轮转至少一圈后测量，跨次复用之前至少读过 192 MiB 其他 A/B。核对 measured.rotation。--cache-check 另列同址与清缓存对照，不得用热缓存列替代主样本。verify 和 ATT 用于正确性与诊断，不能当作性能排名。

## 手写 Mode 2 草稿检查

在 GEMM 根目录运行以下命令。脚本复用 asm_opt 的 CFG 证明，拒绝覆盖文件。草稿已有入口设置时去掉 `--entry`。对生成器的修改仍须在生成器中完成，禁止只补丁修改生成结果。

```bash
PYTHONPATH=.:S1_design:../.. python3 -B -m S3_asm.mode2 draft.s --entry kernel_symbol --protect checked.s
PYTHONPATH=.:S1_design:../.. python3 -B -m S3_asm.mode2 checked.s
```

检查仅覆盖当前 ISA 子集的 VA_VDST。还需验证访存计数、barrier、ABI、反汇编和真机数值。

## 合成代表的独立真机验证

用户要求验证合成流水时，从 GEMM 根运行以下命令。将 PLAN 指向 Design 合成计划。多个计划可依次列出，按代表 ID 和 IR 摘要核对去重。只取 validation_order 中带 rings 的条目，空字典也表示合成直读。普通条目沿用原流程。

```bash
python3 -B S3_asm/verify_products.py --gpu "$PLAN"
# RUN 为上一命令打印的 S3_asm/out/products-* 绝对路径
python3 -B S3_asm/measure_products.py --gpu "$RUN"
```

- 可重复传入 `--symbol ID`。验证中断后用相同的计划、选择和 `--resume "$RUN"` 复核已完成的回执。源码、二进制、选择或计划变化时使用新目录。核对 index.md、summary.json、各目录的 layout.json、verification/、hip/、S3_asm/kernels/。失败项保留原因，不能替换几何或跳过校验。
- 第二条仅用于用户要求的 coreloop 诊断。要求无 padding、48 TG、每 TG 1 至 16 个 wave、至少两个 TileK。重复诊断生成新目录。核对 measurements*/index.md、有效组数、输入轮转和原始时钟，超窗不计分。按候选的实际 wave 数重建每个 TG 的最大耗时，检查同一派发中 TG、wave 的顺序与双时钟覆盖。禁止根据该诊断晋升 ISA 结果。
- [合成流水实现](doc/DesignDoc.md#合成流水实现)使用独立物理映射。独立验证目录不构成 workflow 包。完整流程默认通过 --materialize-seeds 交接。仅在显式的合成专项实验中使用 --products-only。每次 emit 同时生成 .semantic.json，按 [语义契约](../asm_opt_plugin/doc/DesignDoc.md) 核验。

带 `fragment_pools` 的合成 IR 按侧共享物理槽。令 u 为从第一个 K16 起连续编号的子切片，按消费顺序表 order 中的零基位置 rank 计算槽号 `(u * len(order) + rank) % size`。共享侧只分配 size 组片段寄存器。其 TileK 周期为 `size / gcd(size, (BK / 16) * len(order))`，合并到整个静态轮转周期。序言、常规路径和排空共用同一映射。核查每次覆盖之前的末次读取、发布前的 LDS 读取以及 Mode 2 等待，在语义文件中传递完整池记录。独占侧仍按各自深度轮转。

Product 有 `operand_layout.store_period` 时，按 [整行平移复用 LDS 写地址](../S1_design/doc/DesignDoc.md#整行平移复用-lds-写地址) 实现。仅复用同侧的 LDS 写基址。逐包核对行差为 8 的倍数、立即数范围、槽边界和尾包掩码，保留全部 VMEM 地址及语义绑定。缺该字段时遵守原分配。

当 Design 声明 [全局读取整行平移](../S1_design/doc/DesignDoc.md#全局读取按整行平移) 时，从冻结的 global_periods 读取每侧基址数。验证整包、行差、LD 与 32 位面板偏移契约。初始化阶段用独立 SGPR 计算各侧行跨度。每次平移保留低位加及高位进位，重新进入加载组时恢复动态 K 地址，不继承上一个面板末包的基址。核对同一侧 LDS 写地址的独立周期、SGPR 依赖、Mode 2 和末轮截断。真机仍须做完整正确性验证。

## 合成 Product 的跨步 VMcnt 证明

按 [跨步普通读取等待](doc/DesignDoc.md#跨步普通读取等待) 保留已证明的年轻 GLOBAL 请求。消费前按完整物理周期和真实序言计算阈值，包含在当前物理步被合并的等待所依赖的旧事件。禁止直接把物理步起点当作队列已空，也不能假定之前的 K 步已经稳定运行。VMcnt 的 63 是不等待，要求完成时阈值最多 62。

只对全掩码的同类普通输入读取启用跨步保留。原始输入只读，输出写在最终排空之后。LDS 发布仍需自身完整等待，禁止把 barrier 当作 VM 排空。部分 wave 路径保持保守等待，不能用可能被屏蔽的请求凑后缀长度。在 [product_queue.py](product_queue.py) 中验证 Mode 2 最终程序的完整 CFG、所有短 K 出口和回边，核查返回寄存器、VGPR 地址及跨队列冲突。静态证明不代替结构化和 Flat 两版真机全量验证。
