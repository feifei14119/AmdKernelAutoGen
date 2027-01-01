# gfx1100 HIP 实现与验证

**Peek Perf 全宽路径**　先读 [转置 WMMA 与交替 TileN](../knowledge/epilogue.md#转置-wmma-与交替-tilen-的-b128-写回) 和 [预取期间清零](../knowledge/prefetch.md#用结果清零覆盖首轮预取)。所有 global_load/store 和 ds_read/write（含 ds_load/store）必须为 B128。优先零交换，确无可行映射才允许有说明的极少量 v_permlane 系列 swap，禁止 ds_permute 和 ds_bpermute。按冻结映射检查每个 lane 和全 K 归约，使用 16 字节向量语义并对照原始输入验证。区分 HIP 源码与编译器实际降宽，不能据源码推断机器码。

冻结 `writeback.n_permutation=16` 时，按 b_permute_at 只置换一次。global_copy 在 B 全局搬入时置换，保留原 LDS 写读地址。fragment 和旧版在 B 消费端置换，WMMA 交换输入。compact 输出片段内每 lane 用两次 B128 发布，FP32 起点为 `16*(lane%16)+8*(lane//16)+4*e`，e 取 0、1，回读起点为 `4*(lane+32*band)`。

**第一准则**　按冻结的数学定义和流水语义建立 HIP 数值基准，使用编译器默认模式并全量上机校验。不得用某次编译的指令排列限定公共 ISA 搜索。

先读 [gfx1100 GEMM 优化指南](../knowledge/README.md)。逐坐标核对物理布局、向量边界、协作搬运及写回。预排布要由原始未打包输入独立验证。各项策略的启用和证据要求见[根入口](../AGENTS.md#使用知识库重新实现-peek-perf)。

**知识应用检查**　从冻结策略生成实际坐标和读写路径，检查 wave、lane、槽版本和尾部。不得仅在注释宣称使用。纯 ISA 策略保持编译器默认。

**[真机时钟策略](../../../AGENTS.md)**　真机性能对照遵守根流程的时钟策略。保留正确性校验与性能验收的独立结论。

**输出**　HIP 编译缓存使用 `S2_hip/out/.build/`。正式 Online 的 HIP 工作区在 `S2_hip/out/<batch>/<symbol>/`，含 HIP 源码和 `verification/`。从本批冻结计划核对身份和回执，不在源码根目录留副本。下文 `candidates/<symbol>/` 表示基线包内的相对路径。正式交付按[报告与中间产物](../AGENTS.md#报告与中间产物)统一发布，不能把单次编译输出当作正式结果。

按[根入口](../AGENTS.md)默认执行全流程。当前候选 HIP 校验通过后才能生成 ASM。

## 功能基准的源码规范

- 在生成的 HIP 文件中用分隔注释栏区分几何与类型、下标和地址、数据搬运、计算、流水控制、写回和入口。按实际设计注明线程与输出坐标、K 遍历次序、槽位复用和同步保护的数据。
- 用具名设备内联函数封装重复操作。地址计算标明元素或字节单位，说明预排布对索引的影响。主入口保留参数检查、坐标映射、存储分配和阶段调用。避免将所有动作拼入入口或用长串局部 lambda 隐藏调用关系。
- 每条语句独占一行，使用一致的缩进、运算符间距和可追踪的变量名。每个分支都要能直接从生成文件读懂，不能依赖 Python 生成器解释数字或宏含义。
- 修改生成器后检查生成文件并编译不同数据路径。按冻结计划上机校验，保留 ABI、布局和数值检查。编译器生成的 HIP 指令顺序不作为 ASM 的模板。

## 真机数值校验

执行 `online fresh --gpu`、`offline fresh --gpu` 或 `S3_asm/run.sh --gpu "$plan"` 时，按冻结计划生成 `candidates/<symbol>/hip/<kernel_symbol>.hip`。用 [run.sh](run.sh) 加载已编译的 hip.co，在设备上执行，逐元素比较 CPU 参考结果，核对 padding、ABI 和 launch。核对 verification/hip.json 中的设备、验证数量、源码与 CO 摘要。失败即阻断当前候选。

按[项目入口](../AGENTS.md)逐个处理本次 plan v3 的 `validation_order`，只使用 `macro-bound-v2`。HIP 是给 ASM 参照的可执行实现。每个候选单独写包内的 `candidates/<symbol>/hip/<kernel_symbol>.hip`，Online 导出到 `S2_hip/out/<batch>/<symbol>/`，仅手工入口默认查找 `S2_hip/<kernel_symbol>.hip`，同名 `extern "C"` 入口，保留所有其他候选。复用 [run.sh](run.sh) 和 [verify.cpp](verify.cpp)，不要复制或按问题特化 host。

从候选行读取问题与模型。核对对应流水的 `plan_sha256`、`symbol`、`semantic_sha256`、`kernel_symbol`。首选使用主流水，其他入队候选使用文件名带各自 ID 的流水。只在改变结构并重新搜索时更换候选。实现按照参考顺序组织，核查编译器重排后仍满足所有依赖。

## plan 中必须落实的字段

| 字段 | kernel 中的对应内容 |
| --- | --- |
| `problem` | dtype、layout、M/N/K 和 padding 形成的 leading dimension |
| `abi` | 指针与维度参数的顺序、类型和单位 |
| `kernel_symbol` | `.hip` 文件名和导出的入口函数名 |
| `tile` | wave 排列、每 wave 的 WMMA 重复次数、BK、LDS、预取和 K 起点错开 |
| `model.block_mnk`、`wave_mn`、`waves`、`threads`、`grid` | launch 形状、TG tile 和每 lane 的输出数量 |
| `implementation` | 全局搬运、LDS 布局、prologue、主循环和尾批的阶段顺序 |
| 流水的 `indexing`、`phases` | 逻辑 TileK、实际 K、槽位、每步的操作数和跨轮依赖 |
| `lane_mapping` | 有该字段时，用它核对 lane 与 WMMA 输入、输出元素的对应关系 |
| `launch_contract` | 原生边界策略、LD 对齐、允许的回归形状、地址位数 |

## kernel 写法

- 一个 `.hip` 只服务一个 plan 候选，不为 dtype、layout、tile、缓冲深度或尾块策略写通用模板、策略类和多层宏。
- 在文件开头定义 `TileM`、`TileN`、`TileK`、`WaveM`、`WaveN`、`WaveCnt` 和 `BuffCnt`。`TileM`、`TileN` 是每个 TG 的输出边长，`TileK` 是每个 LDS panel 的 K，`WaveM`、`WaveN` 是 TG 沿 M、N 的 wave 数，`WaveCnt = WaveM × WaveN`，`BuffCnt` 是 LDS 槽数。每个 wave 的输出边长由 `TileM / WaveM`、`TileN / WaveN` 导出。K 批次、线程数、pack 数、slot 分组和对应循环上界都由这些宏导出，kernel 正文不再写这些量或其直接乘积的字面量。
- 重复的固定几何可以写成文件内的 `__device__` 函数或 lambda，函数名直接使用 `prefetch`、`publish`、`read_k16`、`compute` 等阶段名。
- 全局 A 读取、全局 B 读取、全局 C 写入、LDS A 写入、LDS B 写入、LDS A 读取、LDS B 读取按实际使用的路径各有一个独立的地址函数。load 和 store 只使用这些函数返回的地址，不在访存表达式中直接拼接下标。
- 入口先检查 plan 要求的整除、leading dimension 和 launch 形状。plan 声明全部为整块时，不在 kernel 内补做任意边界。
- 参数顺序保持 `A`、`B`、`C`、`M`、`N`、`K`、`lda`、`ldb`、`ldc`。布局按 plan 的三位 `layout` 解释，`r` 为行主序，`c` 为列主序。行主序元素 `(row, col)` 的地址是 `row * ld + col`；列主序元素 `(row, col)` 的地址是 `col * ld + row`。按候选的 `implementation.copy`、各步的 `access` 和物理连续方向确定包宽、分工与对齐。只有 K 连续且计划要求 16 B 包时才沿 K 进行 16 B 向量读取。
- 逻辑上的预取槽、片段套数和生命周期遵循流水。编译器实际分配的 VGPR、SGPR 可以超预算，允许 spill、驻留下降和运行变慢。保留可读的阶段和地址函数，不根据编译资源改动分工或缓冲深度。

## 逐项核对流水

- **地址**。从 `grid_mn`、`m_fast`、wave 排列和 lane 映射推导 A/B 的读取与 C 的写回。按 `indexing` 从轮次和步骤偏移求逻辑 TileK，先按逻辑编号选槽，再按 `stagger` 和回绕求物理 K。核对 sub-K、LD、元素与字节单位、尾块掩码和补零。列出代表性 TG、wave、lane 的坐标与地址推导，供 ASM 逐项复核。
- **LDS**。核对 A/B 各区的基址、每槽字节数、槽数、pack、padding、XOR 映射和读写两侧的对应关系。静态声明旁标明总字节数，与 `model.lds_bytes` 对照。核对同一槽从发布、读取到允许覆盖的完整生命周期。直接读 global 的方案不得增加 LDS 中转。
- **同步**。逐项对应 `phases.prologue`、`phases.coreloop`、`phases.epilogue` 内的步骤 ID、`after`、源和目标。按流水规定的逻辑边界、作用范围和依赖分别落实 `wait_vmem`、`wait_lds` 和 TG barrier。按实际 ISA 请求数解释 `max_outstanding`，0 表示排空相应计数器。不得用编译器调度屏障替代硬件同步，也不得用全量同步替代局部等待。时间点按逻辑步骤和依赖判断，无需复现模型预测的 sclk。
- **边界与证据**。逐轮检查首次装填、稳态、槽切换和复用、尾轮排空及写回。按 `indexing` 省略越界的事件与引用。对依赖编译器生成的等待或屏障，结合生成的 ISA 核对位置和语义。若原流水存在竞态或遗漏，给出触发条件及具体步骤，保留冻结 plan，并把设计问题与实现问题分开报告。

## 正确性验证与报告

Online 由根入口自动验证，中断后执行 `python3 -B workflow.py online resume --gpu`。仅传统手工流程使用不带 online 的 resume，完成 HIP 说明后继续。单独验证时在 GEMM 目录运行 `python3 -B S3_asm/validate.py "$plan" --stage hip`。使用原生形状，逐元素验证 C 和 padding。单独验证及回归可用以下命令。独立回归将 `$dir` 指向新建的 `S2_hip/out/<batch>/`。运行环境需要 Python 3、jq、ROCm hipcc、AMD COMGR 和 gfx1100 设备。

```bash
S2_hip/run.sh "$plan" --kernel "$id" --json "$dir/hip.json"
S2_hip/run.sh "$plan" --kernel "$id" --mnk "$m" "$n" "$k" --padding "$pa" "$pb" "$pc" --json "$dir/hip-regression.json"
```

`full_tiles` 入口按参数动态处理任意合规整块，覆盖 K 只有一块、奇偶块、预取深度以外的尾轮、非零 stagger 回绕、多 TG 及对齐的带 padding 问题。先按逻辑 TileK 判定事件有效，再求物理 K 和地址。LD 单位为元素。不得假定循环总是 20 轮。`native_only` 只接受原生问题并按流水逐项掩码。禁止改 plan 构造回归。使用独立文件保存回归数据。

仅传统手工流程在 `S2_hip/report/<plan_sha256>/<symbol>/impl.md` 记录命令、源文件、CO 摘要、地址与同步推导、编译资源、反汇编证据、逐项核对结果和全量校验。未通过的候选单独记录，禁止推进到 ASM。无需计时或指令级调优。

## 多路径交接

新片段路径使用 [fragment.py](fragment.py) 与 ASM 的物理映射。按 frozen_ir.staged 分配实际需要的 LDS，全直读 BuffCnt=0。片段按各自深度循环，分别验证预装、末轮边界与延迟消费的累加。全量真机验证要求与 AB 相同。

## 合成代表

用户要求验证带 rings 的 Design 合成代表时，按 [独立真机验证](../S3_asm/AGENTS.md#合成代表的独立真机验证) 执行。由 [product.py](product.py) 消费逐相位的实际计算分区、提前量、片段槽和每侧 LDS 环。保留 HIP 默认调度。先逐元素核验 HIP 和 padding，成功后才允许生成同一 IR 的 ASM。即使两侧都直读也不能套用旧模板。仅做 Design 时不触发真机运行。

若 Design 冻结了 `fragment_pools`，按侧声明实际容量的共享数组，所有生产与消费使用 [ASM 共享槽映射](../S3_asm/AGENTS.md) 中的连续 K16 序号和片段顺序。即使逻辑深度都为一，也须保留跨不同片段的覆盖关系。不得将数组展开为每个逻辑片段独占一份。

## Product 写回基准

只生成一份可读的功能参考。默认按 lane 原始坐标和 WMMA 累加器顺序写回，逐元素核验输出与 padding。A 或 B 的 wave 配对在写回时分别还原行或列。输入预排布不改变 C 的地址单位。保留编译器默认等待，不把地址穿插或计时择优引入 S2。

当流水冻结 `writeback.kind` 为 `lds_store_b32`、`lds_store_b64` 或 `lds_store_b128` 时，按 [LDS 输出重排](../knowledge/epilogue.md#经-lds-改变写出分工) 和 [HIP 重排模板](templates/write_lds.hip.inc) 生成写回。按 `writeback.width_B`（4、8、16 B）确定每包 FP32 列数 `J = width_B / 4`。C 指针须按包宽对齐，ldc 是 J 的倍数。每个 wave 独占 `fragments_per_pass` 个 16×16 FP32 暂存槽。按 `i * kRepeatN + j` 顺序分批，支持单片段、跨行片段组和完整 wave。每批只发布、回读有效片段，短尾不能访问未填槽位。A/B 配对的逆交换只作用于最终 C 坐标。布局 `compact` 使用紧凑行，`padded` 按 `row_stride_B` 包含行尾空洞，`xor` 在奇数行交换前后 8 列。LDS 两侧必须使用相同列映射，不能把行尾空洞写入 C。复用输入空间时，静态 LDS 容量取输入和输出需求的最大值。全直读输入仍需按计划分配输出 LDS。每次发布前同步，保护输入最后一次读取或上一片段的回读。发布后同步，再由 lane 在 8/J 轮中每轮回读一包行内连续的 J 列。核查对应宽度的 global store、C 及 padding。禁止自行改变包宽。经 LDS 的 b32 仍须执行发布与回读，不能替换成默认直接写回。

缺少 `layout` 的历史 LDS 方案仅使用[原单片段模板](templates/write_lds_legacy.hip.inc)重放。带独立行地址记录的旧冻结方案仅在回放原始证据时加载[历史 HIP 模板](templates/write_rows.hip.inc)。新计划不得请求此模板。

C 转存的 LDS 容量独立搜索。按每 TG 和每 WGP 的硬件上限及分配粒度枚举到整个 wave 的结果都能容纳。禁止以 A/B 用量、剩余空间、固定 KiB 或保留原驻留数截断。输入释放后复用同一地址区，最终分配按 max(A/B 同时用量, C 暂存用量) 向上对齐。驻留变化只参与资源核算和性能评估。

默认 N16 全 B128 写回在 Design 与 coreloop 一起设计。S1 比较合法容量下的串行对照和单槽、双槽流水，多片段冻结 writeback.pipeline.events。fragments_per_pass 是物理容量，逻辑批量为容量除以槽数。S2 和 S3 按同一事件表实现首填、稳态、短尾和排空，禁止推迟到 ISA 优化。释放输入后每 wave 独占暂存区。每拍开始等待上一拍 LDS 完成，双槽连续发射 W(t)、R(t−1)，再写出 S(t−2)，独立 W/R 之间禁止排空。单槽先 R 再等待并覆盖。核查同槽读后覆盖、回读后写出及 VS 地址复用。下文串行规则仅适用于无流水的归档或单片段。模型预测须与实测区分。
