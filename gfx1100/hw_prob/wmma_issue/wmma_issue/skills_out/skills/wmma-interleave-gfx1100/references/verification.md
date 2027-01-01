# 理论推导与实测核对（gfx1100）

理论知识由 Agent 阅读先验资料（手册、设计方图表、经验）推导，不经真机；每条结论的核对方式：none = 方法 / 定义，无需验证（derived）；assembler = 用汇编器确认；hw = 用真机实测确认。状态：confirmed 一致，contradicted 与实测不符（**以实测为准**，排布时不要用该结论），unverified 尚无实测（作为参考使用，必要时上机确认）。

共 46 条：derived 20，confirmed 18，contradicted 1，unverified 7。

## 与实测不符的结论（务必看）

- `execution.no_sched_mode`：gfx1100 不支持 WAVE_SCHED_MODE 寄存器 —— 实测：cases=['execution.sched_mode_encoding'], note=保留原结论。原 asm.reject 只验证 LLVM 不识别 HW_REG_WAVE_SCHED_MODE 名称，不能证明硬件没有 SCHED_MODE。新手册明确列出编号 26；本机数字编码可汇编。此处是原理论解释被手册/编码证据纠正，不是重测旧 hazard。旧 entry_mode=0xffffffff 是占位值。

## bank（详见 theory/register-banking.md）

| id | 结论 | 来源 | 核对 | 状态 | 实测 / 待测 |
|---|---|---|---|---|---|
| `bank.gpr_mapping` | VGPR 为编号 modulo 4 的四 bank；SGPR 为八 bank，每两个连续 SGPR 同 bank。 | GFX11_Shader_Programming.pdf §1.4.1 p.32 | none | derived | - |
| `bank.source_cache` | VALU source cache、forwarding 与跨指令 operand gathering 会改变 bank 冲突的实际代价，不能仅从寄存器编号推出固定 stall。 | GFX11_Shader_Programming.pdf §5.4.2 p.217 | none | derived | - |
| `bank.exec_invalidation` | SALU 改 EXEC 会使该 wave 的 VALU source cache 失效。 | GFX11_Shader_Programming.pdf §5.4.2 p.218 | none | derived | - |

## dep（详见 theory/wmma-hazards.md）

| id | 结论 | 来源 | 核对 | 状态 | 实测 / 待测 |
|---|---|---|---|---|---|
| `dep.wmma_da` | WMMA D→A：插入 1 条 V_NOP 或无关 VALU 足以满足手册软件间隔。 | GFX11_Shader_Programming.pdf §4.6.9.1 p.122 | hw | confirmed | note=只适用于当前 wave32、寄存器布局及已存储两端 DWORD；ref/stale 敏感且 ref 稳定。D→B 实测 0 不推翻手册的保守上限 1。旧 launch 模式没有真实读回，不能将旧数据写成 mode2。, wmma_bf16_16x16x16_bf16=1, wmma_bf16_16x16x16_bf16__c0=1, wmma_f16_16x16x16_f16=1 …（共 13 项） |
| `dep.wmma_db` | WMMA D→B：插入 1 条 V_NOP 或无关 VALU 足以满足手册软件间隔。 | GFX11_Shader_Programming.pdf §4.6.9.1 p.122 | hw | confirmed | note=只适用于当前 wave32、寄存器布局及已存储两端 DWORD；ref/stale 敏感且 ref 稳定。D→B 实测 0 不推翻手册的保守上限 1。旧 launch 模式没有真实读回，不能将旧数据写成 mode2。, wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0 …（共 13 项） |
| `dep.wmma_dc` | WMMA D→C：正常模式由硬件处理依赖，不要求额外软件间隔；可能有停顿。 | GFX11_Shader_Programming.pdf §4.6.9.1 p.122 | hw | confirmed | note=只适用于当前 wave32、寄存器布局及已存储两端 DWORD；ref/stale 敏感且 ref 稳定。D→B 实测 0 不推翻手册的保守上限 1。旧 launch 模式没有真实读回，不能将旧数据写成 mode2。, wmma_bf16_16x16x16_bf16=0, wmma_f16_16x16x16_f16=0, wmma_f32_16x16x16_bf16=0 …（共 7 项） |
| `dep.wmma_d_valu0` | WMMA D→VALU 首 DWORD：正常模式由硬件处理依赖，不要求额外软件间隔；可能有停顿。 | GFX11_Shader_Programming.pdf §4.6.9.1 p.122 | hw | confirmed | note=只适用于当前 wave32、寄存器布局及已存储两端 DWORD；ref/stale 敏感且 ref 稳定。D→B 实测 0 不推翻手册的保守上限 1。旧 launch 模式没有真实读回，不能将旧数据写成 mode2。, wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0 …（共 13 项） |
| `dep.wmma_d_valun` | WMMA D→VALU 末 DWORD：正常模式由硬件处理依赖，不要求额外软件间隔；可能有停顿。 | GFX11_Shader_Programming.pdf §4.6.9.1 p.122 | hw | confirmed | note=只适用于当前 wave32、寄存器布局及已存储两端 DWORD；ref/stale 敏感且 ref 稳定。D→B 实测 0 不推翻手册的保守上限 1。旧 launch 模式没有真实读回，不能将旧数据写成 mode2。, wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0 …（共 13 项） |
| `dep.wmma_va` | WMMA VALU→A：正常模式由硬件处理依赖，不要求额外软件间隔；可能有停顿。 | GFX11_Shader_Programming.pdf §4.6.9.1 p.122 | hw | confirmed | note=只适用于当前 wave32、寄存器布局及已存储两端 DWORD；ref/stale 敏感且 ref 稳定。D→B 实测 0 不推翻手册的保守上限 1。旧 launch 模式没有真实读回，不能将旧数据写成 mode2。, wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0 …（共 13 项） |
| `dep.wmma_vb` | WMMA VALU→B：正常模式由硬件处理依赖，不要求额外软件间隔；可能有停顿。 | GFX11_Shader_Programming.pdf §4.6.9.1 p.122 | hw | confirmed | note=只适用于当前 wave32、寄存器布局及已存储两端 DWORD；ref/stale 敏感且 ref 稳定。D→B 实测 0 不推翻手册的保守上限 1。旧 launch 模式没有真实读回，不能将旧数据写成 mode2。, wmma_bf16_16x16x16_bf16=0, wmma_bf16_16x16x16_bf16__c0=0, wmma_f16_16x16x16_f16=0 …（共 13 项） |
| `dep.wmma_vc` | WMMA VALU→C：正常模式由硬件处理依赖，不要求额外软件间隔；可能有停顿。 | GFX11_Shader_Programming.pdf §4.6.9.1 p.122 | hw | confirmed | note=只适用于当前 wave32、寄存器布局及已存储两端 DWORD；ref/stale 敏感且 ref 稳定。D→B 实测 0 不推翻手册的保守上限 1。旧 launch 模式没有真实读回，不能将旧数据写成 mode2。, wmma_bf16_16x16x16_bf16=0, wmma_f16_16x16x16_f16=0, wmma_f32_16x16x16_bf16=0 …（共 7 项） |
| `dep.memory_counters` | gfx1100 的 LDS/SMEM 共用 LGKMcnt；VMcnt 跟踪向量 load，VScnt 跟踪 store，EXPcnt 另用于 export/GDS/部分 LDS load。 | GFX11_Shader_Programming.pdf §4.3.6 p.83 | none | derived | - |
| `dep.smem_zero_wait` | SMEM 返回可乱序，读取其目的 SGPR 前使用 lgkmcnt(0)。 | GFX11_Shader_Programming.pdf §5.3.1.2 p.212 | none | derived | - |
| `dep.va_vdst` | VA_VDST 跟踪已发射、尚未完成的 VALU；写回后可供 VMEM 等其他类型读取。 | GFX11_Shader_Programming.pdf §4.3.6 p.83 | none | derived | - |
| `dep.vm_vsrc` | VM_VSRC 跟踪尚未读取源 VGPR 的 VMEM/LDS 指令，用于 WAR 保护。 | GFX11_Shader_Programming.pdf §5.3.1.1 p.212 | none | derived | - |
| `dep.conservative_cross_pipe` | 正常模式下 VMEM/FLAT 与 LDS indexed 在发射前检查 VA_VDST；跨管线检查通常不比较具体 GPR 编号。 | GFX11_Shader_Programming.pdf §5.4.1.3 p.217 | none | derived | - |
| `dep.delay_alu_optional` | S_DELAY_ALU 是正常模式下可选的性能调度提示，不替代 WMMA 的专门软件间隔。 | GFX11_Shader_Programming.pdf §4.3.7 p.84 | none | derived | - |
| `dep.delay_alu_coissue` | S_DELAY_ALU 可与前一指令并发而无额外周期，但例外范围尚待核对。 | GFX11_Shader_Programming.pdf §4.3.7 p.85 | hw | unverified | note=手册内部要求硬件团队补充共发射例外。现有实验未包含 S_DELAY_ALU 的成对对照；需要同时覆盖前后指令类型、依赖与 clause 限制，不能由一个空载样本判定所有情况。 |
| `dep.smem_count_dwords` | SMEM 的 LGKMcnt 按读取 DWORD 数递增。 | GFX11_Shader_Programming.pdf §5.3.1.1 p.211 | hw | unverified | note=两处手册冲突。现有 latency/control 探针等待 lgkmcnt(0)，不能区分宽 SMEM 加 DWORD 数还是加 2；需要非零阈值或内部计数器观测。 |
| `dep.smem_count_capped` | SMEM 单 DWORD 使 LGKMcnt 加 1，更宽指令加 2。 | GFX11_Shader_Programming.pdf §5.3.1.2 p.212 | hw | unverified | note=两处手册冲突。现有 latency/control 探针等待 lgkmcnt(0)，不能区分宽 SMEM 加 DWORD 数还是加 2；需要非零阈值或内部计数器观测。 |

## execution（详见 theory/execution.md）

| id | 结论 | 来源 | 核对 | 状态 | 实测 / 待测 |
|---|---|---|---|---|---|
| `execution.native_waits` | gfx1100 接受原生 vmcnt/lgkmcnt/vscnt/depctr 等待 | rdna3-sources.md | assembler | confirmed | - |
| `execution.no_sched_mode` | gfx1100 不支持 WAVE_SCHED_MODE 寄存器 | rdna3-sources.md; GFX11_Shader_Programming.pdf §3.4 p.48; GFX11_Shader_Programming.pdf §3.4.8 p.53 | hw | contradicted | cases=['execution.sched_mode_encoding'], note=保留原结论。原 asm.reject 只验证 LLVM 不识别 HW_REG_WAVE_SCHED_MODE 名称，不能证明硬件没有 SCHED_MODE。新手册明确列出编号 26；本机数字编码可汇编。此处是原理论解释被手册/编码证据纠正，不是重测旧 hazard。旧 entry_mode=0xffffffff 是占位值。 |
| `execution.att_issue` | ATT time + stall 表示 successful issue time，duration 不能直接当作发射时间 | rdna3-sources.md | none | derived | - |
| `execution.sched_mode_encoding` | 本机 LLVM 接受 SCHED_MODE 的数字 hwreg(26,0,2) 编码；是否改变检查行为需上机另测。 | GFX11_Shader_Programming.pdf §3.4 p.48 | assembler | confirmed | - |
| `execution.sched_mode_definition` | SCHED_MODE.DEP_MODE[1:0]：0 正常检查，1 expert，2 仅禁用 VA_VDST，3 保留。 | GFX11_Shader_Programming.pdf §3.4.8 p.53 | none | derived | - |
| `execution.issue_gather_execute` | SQ 发射后先进入 GPR 读取 FIFO/operand gathering；收齐源后才执行，同类指令按序执行。 | GFX11_Shader_Programming.pdf §1.4.1 p.31 | none | derived | - |
| `execution.wmma_valu_resource` | WMMA 使用 VALU 的 DOT 数学资源；手册不允许它与 TRANS32 等 VALU 运算共执行。 | GFX11_Shader_Programming.pdf §4.6.9 p.120 | none | derived | - |
| `execution.issue_arbitration` | VALU、SALU/SMEM、VMEM（含 LDS）等指令类型分别仲裁，峰值发射能力受资源冲突限制。 | GFX11_Shader_Programming.pdf §5.1.1–5.1.2 p.206 | none | derived | - |
| `execution.internal_instructions` | S_NOP、S_WAITCNT 等为 wave 内部指令，不能按普通 SALU 的发射资源处理。 | GFX11_Shader_Programming.pdf §5.1.1 p.206 | none | derived | - |
| `execution.wmma_f16_iu8_cycles` | 手册列 WMMA F16/IU8 为 32 issue cycles（wave32/wave64）。 | GFX11_Shader_Programming.pdf §4.6.10 p.124 | hw | unverified | cases=['raw/wmma_steady.json.gz', 'raw/wmma_convergence_v2.json.gz'], note=现有 wmma_steady 的使用 VGPR C 的裸间隔为 F16/BF16/IU8 17、IU4 18 ATT cycles，C=0 变体分别为 16、17。手册 issue cycles 与 SQ 缓冲后的 ATT 发射间隔、时钟及芯片修订尚未对齐，且没有成功的单 wave 隔离对照，不能直接判定矛盾或换算倍频。保留数字但不写入模型参数。 |
| `execution.wmma_iu4_cycles` | 手册列 WMMA IU4 为 16 issue cycles（wave32/wave64）。 | GFX11_Shader_Programming.pdf §4.6.10 p.124 | hw | unverified | cases=['raw/wmma_steady.json.gz', 'raw/wmma_convergence_v2.json.gz'], note=现有 wmma_steady 的使用 VGPR C 的裸间隔为 F16/BF16/IU8 17、IU4 18 ATT cycles，C=0 变体分别为 16、17。手册 issue cycles 与 SQ 缓冲后的 ATT 发射间隔、时钟及芯片修订尚未对齐，且没有成功的单 wave 隔离对照，不能直接判定矛盾或换算倍频。保留数字但不写入模型参数。 |
| `execution.f64_cycles_32` | 手册该节将 wave32 F64 运算描述为 32 cycles。 | GFX11_Shader_Programming.pdf §4.6.10 p.123 | hw | unverified | cases=['raw/calibration_v2.json.gz'], note=两处手册分别写 32 与 16，另有 §4.6.10.3 fuse 降速。当前只有 ATT 发射/等待观测，未读 fuse、未完成执行时钟映射，不把其中一项认定为本机固有执行占用。 |
| `execution.f64_cycles_16` | 手册该节将 wave32 F64 运算描述为 16 cycles。 | GFX11_Shader_Programming.pdf §5.1.2 p.207 | hw | unverified | cases=['raw/calibration_v2.json.gz'], note=两处手册分别写 32 与 16，另有 §4.6.10.3 fuse 降速。当前只有 ATT 发射/等待观测，未读 fuse、未完成执行时钟映射，不把其中一项认定为本机固有执行占用。 |
| `execution.launch_mode_zero` | 当前本机 launch 默认 SCHED_MODE.DEP_MODE 读回为 0。 | GFX11_Shader_Programming.pdf §3.4.8 p.53 | hw | confirmed | note=手册定义 mode 0；launch 初值为待测的本机假说，不是手册保证。新测试显式读编号 26，并与常量 0/3 对照；结果不能回填旧 entry_mode=0xffffffff。, test=read_mode.v_nop@k=0 == "ok"：ok vs ok ✓; read_mode.v_nop@k=1 == "ok"：ok vs ok ✓ |

## operands（详见 theory/operands.md）

| id | 结论 | 来源 | 核对 | 状态 | 实测 / 待测 |
|---|---|---|---|---|---|
| `operands.lane_replication` | wave32 的 A/B 在 lane 0–15 与 16–31 之间复制 | rdna3-sources.md; GFX11_Shader_Programming.pdf §4.6.9 p.120 | none | derived | - |
| `operands.fp16_width` | FP16 的 A/B/C/D 在 wave32 中各占 8 VGPR | rdna3-sources.md | assembler | confirmed | - |
| `operands.iu8_width` | IU8 的 A/B 各占 4 VGPR | rdna3-sources.md | assembler | confirmed | - |
| `operands.iu4_width` | IU4 的 A/B 各占 2 VGPR | rdna3-sources.md | assembler | confirmed | - |
| `operands.no_paging` | gfx1100 没有 VGPR MSB 分页 | rdna3-sources.md | assembler | confirmed | - |
| `operands.shape` | gfx1100 不支持 gfx1250 的 16x16x32 F16 WMMA | rdna3-sources.md | assembler | confirmed | - |
| `operands.base_forms` | 六种基础 WMMA 均为 16×16×16，使用 VOP3P；__c0 是工程的 C 常量变体。 | GFX11_Shader_Programming.pdf §4.6.9 p.120 | none | derived | - |
| `operands.inline_c` | WMMA 的 A/B 使用 VGPR，只有 C 支持 inline constant；16 位 C 常量复制到两个半字。 | GFX11_Shader_Programming.pdf §4.6.9 p.120 | assembler | confirmed | - |
| `operands.opsel` | 16 位输出 WMMA 的 OPSEL[2] 选择 C 读取及 D 写入的同一半字；OPSEL[0:1] 不用于该选择。 | GFX11_Shader_Programming.pdf §4.6.5 p.112 | none | derived | - |
| `operands.integer_sign` | IU8/IU4 的 NEG[0:1] 指示 A/B 输入有符号或无符号，结果为 I32。 | GFX11_Shader_Programming.pdf §4.6.9 p.120 | none | derived | - |
| `operands.rounding` | 浮点 WMMA 只支持 round-to-nearest-even，且不产生 ALU exception。 | GFX11_Shader_Programming.pdf §4.6.9 p.120 | none | derived | - |
| `operands.exec_forced` | WMMA 不因 EXEC 为零而跳过，内部对全部 lane 计算；零/半 EXEC 的测试结果应与全 EXEC 相同。 | GFX11_Shader_Programming.pdf §4.6.9 p.120 | hw | confirmed | note=默认 F32/F16 WMMA、三个初始化数据集、wave32，比较首/末 DWORD 的所有 lane；不声称覆盖全部 opcode 或全部输出元素。, test=zero.v_nop@k=0 == "ok"：ok vs ok ✓; zero.v_nop@k=1 == "ok"：ok vs ok ✓; half.v_nop@k=0 == "ok"：ok vs ok ✓; half.v_nop@k=1 == "ok"：ok vs ok ✓ |

